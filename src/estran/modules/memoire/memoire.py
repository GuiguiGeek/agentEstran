"""Mémoire d'un agent sur SQLite : implémentation par défaut du contrat ``Memoire`` (EF-MEM).

Les souvenirs vivent dans la table ``souvenir`` de l'``agent.db`` de l'agent : une mémoire
n'est donc lisible que par son agent (EF-MEM-08). Recherche en deux voies :

- **plein texte flou**, toujours disponible (termes normalisés, inclusion, distance
  d'édition) ;
- **sens**, si un ``Embedder`` est branché : le vecteur float32 de chaque souvenir est
  gardé avec l'identifiant du modèle qui l'a produit dans ``memoire_index.db``, à côté
  d'``agent.db`` : c'est un index reconstructible, hors des sauvegardes Git ; la similarité
  cosinus est calculée avec numpy sur les candidats filtrés. Un changement de modèle ou une
  restauration se rattrapent avec :meth:`MemoireSQLite.revectoriser`.

Les deux scores se combinent (moyenne pondérée) ; sans embedder, seul le texte compte.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.rag import Embedder
from estran.interfaces.types import (
    EtageMemoire,
    NatureSouvenir,
    Souvenir,
    SouvenirTrouve,
    StatutSouvenir,
)
from estran.modules.memoire._base import MagasinSQL, pertinence_texte
from estran.persistance.schema.agent import Souvenir as Ligne
from estran.persistance.schema.socle import maintenant

__all__ = ["MemoireSQLite"]

#: Candidats examinés au plus par recherche (les plus récents d'abord).
CANDIDATS_MAX = 5000
#: Poids du sens quand un embedder est branché.
POIDS_SENS = 0.6
#: Score minimal d'un résultat.
SCORE_MIN = 0.15

CHAMPS_MODIFIABLES = frozenset(
    {"contenu", "confiance", "statut", "remplace_par", "sources", "nature"}
)


def _modele(ligne: Ligne) -> Souvenir:
    return Souvenir(
        id=ligne.id,
        etage=EtageMemoire(ligne.etage),
        nature=NatureSouvenir(ligne.nature or NatureSouvenir.FAIT.value),
        projet=ligne.projet,
        contenu=ligne.contenu,
        sources=list(ligne.sources),
        confiance=ligne.confiance,
        usages=ligne.usages,
        dernier_usage=ligne.dernier_usage,
        statut=StatutSouvenir(ligne.statut),
        remplace_par=ligne.remplace_par,
        cree_le=ligne.cree_le,
        modifie_le=ligne.modifie_le,
    )


def _octets(vecteur: Sequence[float]) -> bytes:
    return np.asarray(vecteur, dtype=np.float32).tobytes()


class IndexVecteurs:
    """Vecteurs des souvenirs, par modèle, dans un petit fichier SQLite reconstructible."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        with closing(self._connexion()) as c, c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS vecteur (souvenir TEXT PRIMARY KEY, "
                "modele TEXT NOT NULL, vecteur BLOB NOT NULL)"
            )

    def _connexion(self) -> sqlite3.Connection:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.chemin, timeout=30)

    def poser(self, paires: Iterable[tuple[str, bytes]], modele: str) -> None:
        with closing(self._connexion()) as c, c:
            c.executemany(
                "INSERT OR REPLACE INTO vecteur (souvenir, modele, vecteur) VALUES (?, ?, ?)",
                [(i, modele, v) for i, v in paires],
            )

    def lire(self, ids: Sequence[str], modele: str) -> dict[str, bytes]:
        trouves: dict[str, bytes] = {}
        with closing(self._connexion()) as c:
            for debut in range(0, len(ids), 500):
                lot = list(ids[debut : debut + 500])
                marques = ",".join("?" * len(lot))
                for i, v in c.execute(
                    f"SELECT souvenir, vecteur FROM vecteur WHERE modele = ? "
                    f"AND souvenir IN ({marques})",
                    [modele, *lot],
                ):
                    trouves[i] = v
        return trouves

    def supprimer(self, ids: Sequence[str]) -> None:
        with closing(self._connexion()) as c, c:
            c.executemany("DELETE FROM vecteur WHERE souvenir = ?", [(i,) for i in ids])


class MemoireSQLite(MagasinSQL):
    """Mémoire d'un agent, dans son ``agent.db`` ; ``embedder`` facultatif."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Memoire": "0.3.0"}

    def __init__(
        self,
        chemin: Path,
        *,
        embedder: Embedder | None = None,
        index: Path | None = None,
        horloge: Callable[[], datetime] = maintenant,
    ) -> None:
        super().__init__(chemin, horloge=horloge)
        self._embedder = embedder
        self._index = IndexVecteurs(index or chemin.with_name("memoire_index.db"))

    # --- API du contrat -------------------------------------------------------------------

    async def ecrire(self, souvenir: Souvenir) -> Souvenir:
        if souvenir.etage is EtageMemoire.TRANSPROJET:
            souvenir = souvenir.model_copy(update={"projet": None})
        elif not souvenir.projet:
            raise ErreurPermanente(f"Un souvenir de l'étage {souvenir.etage} exige un projet.")
        vecteur = await self._vecteur(souvenir.contenu)
        cree = await self._executer(self._ecrire, souvenir)
        await self._poser(cree.id, vecteur)
        return cree

    async def lire(self, id_souvenir: str) -> Souvenir | None:
        return await self._executer(self._lire, id_souvenir)

    async def lister(
        self,
        etage: EtageMemoire | None = None,
        projet: str | None = None,
        statuts: Sequence[StatutSouvenir] | None = (StatutSouvenir.ACTIF,),
        limite: int = 1000,
        *,
        nature: NatureSouvenir | None = None,
    ) -> list[Souvenir]:
        return await self._executer(self._lister, etage, projet, statuts, limite, nature)

    async def chercher(
        self,
        requete: str,
        etages: Sequence[EtageMemoire] | None = None,
        projet: str | None = None,
        k: int = 10,
        statuts: Sequence[StatutSouvenir] = (StatutSouvenir.ACTIF,),
    ) -> list[SouvenirTrouve]:
        vecteur = await self._vecteur(requete, requete=True)
        lignes = await self._executer(self._candidats, etages, projet, statuts)
        if not lignes:
            return []
        vecteurs: dict[str, bytes] = {}
        if vecteur is not None and self._embedder is not None:
            vecteurs = await asyncio.to_thread(
                self._index.lire, [s.id for s in lignes], self._embedder.identifiant_modele
            )
        return _classer(requete, lignes, k, vecteur, vecteurs)

    async def modifier(self, id_souvenir: str, changements: dict[str, Any]) -> Souvenir:
        inconnus = set(changements) - CHAMPS_MODIFIABLES
        if inconnus:
            raise ErreurPermanente(f"Champs non modifiables : {', '.join(sorted(inconnus))}")
        modifie = await self._executer(self._modifier, id_souvenir, changements)
        if "contenu" in changements:
            await self._poser(id_souvenir, await self._vecteur(modifie.contenu))
        return modifie

    async def supprimer(self, id_souvenir: str) -> None:
        await self._executer(self._supprimer, id_souvenir)
        await asyncio.to_thread(self._index.supprimer, [id_souvenir])

    async def fusionner(self, ids: Sequence[str], contenu: str | None = None) -> Souvenir:
        if len(set(ids)) < 2:
            raise ErreurPermanente("Une fusion porte sur au moins deux souvenirs.")
        anciens = [await self.lire(i) for i in ids]
        manquants = [i for i, s in zip(ids, anciens, strict=True) if s is None]
        if manquants:
            raise ErreurPermanente(f"Souvenirs introuvables : {', '.join(manquants)}")
        presents = [s for s in anciens if s is not None]
        texte = contenu or max(presents, key=lambda s: (s.confiance, len(s.contenu))).contenu
        vecteur = await self._vecteur(texte)
        fusion = await self._executer(self._fusionner, presents, texte)
        await self._poser(fusion.id, vecteur)
        return fusion

    async def marquer_conflit(self, id_souvenir: str, motif: str) -> None:
        await self._executer(
            self._modifier, id_souvenir, {"statut": StatutSouvenir.A_VALIDER.value}
        )

    async def noter_usage(self, ids: Sequence[str]) -> None:
        if ids:
            await self._executer(self._noter_usage, list(ids))

    async def exporter(self) -> list[Souvenir]:
        return await self.lister(statuts=None, limite=1_000_000)

    async def revectoriser(self, lot: int = 64) -> int:
        """Calcule le vecteur des souvenirs qui n'en ont pas pour le modèle actuel."""
        if self._embedder is None:
            return 0
        modele = self._embedder.identifiant_modele
        tous = await self._executer(self._tous_les_contenus)
        connus = await asyncio.to_thread(self._index.lire, [i for i, _ in tous], modele)
        a_faire = [(i, t) for i, t in tous if i not in connus]
        for debut in range(0, len(a_faire), lot):
            morceau = a_faire[debut : debut + lot]
            vecteurs = await self._embedder.vectoriser([t for _, t in morceau])
            paires = [(i, _octets(v)) for (i, _), v in zip(morceau, vecteurs, strict=True)]
            await asyncio.to_thread(self._index.poser, paires, modele)
        return len(a_faire)

    # --- Outils internes ------------------------------------------------------------------

    async def _vecteur(self, texte: str, requete: bool = False) -> bytes | None:
        if self._embedder is None:
            return None
        (v,) = await self._embedder.vectoriser([texte], requete=requete)
        return _octets(v)

    async def _poser(self, id_souvenir: str, vecteur: bytes | None) -> None:
        if vecteur is not None and self._embedder is not None:
            modele = self._embedder.identifiant_modele
            await asyncio.to_thread(self._index.poser, [(id_souvenir, vecteur)], modele)

    @staticmethod
    def _ligne(session: Session, id_souvenir: str) -> Ligne:
        ligne = session.get(Ligne, id_souvenir)
        if ligne is None:
            raise ErreurPermanente(f"Souvenir introuvable : {id_souvenir}")
        return ligne

    # --- Opérations -----------------------------------------------------------------------

    def _ecrire(self, session: Session, s: Souvenir) -> Souvenir:
        ligne = Ligne(
            etage=s.etage.value,
            nature=s.nature.value,
            projet=s.projet,
            contenu=s.contenu,
            sources=list(s.sources),
            confiance=s.confiance,
            usages=s.usages,
            dernier_usage=s.dernier_usage,
            statut=s.statut.value,
            remplace_par=s.remplace_par,
        )
        session.add(ligne)
        session.flush()
        return _modele(ligne)

    def _lire(self, session: Session, id_souvenir: str) -> Souvenir | None:
        ligne = session.get(Ligne, id_souvenir)
        return None if ligne is None else _modele(ligne)

    @staticmethod
    def _filtre(
        etages: Sequence[EtageMemoire] | None,
        projet: str | None,
        statuts: Sequence[StatutSouvenir] | None,
    ) -> Any:
        requete = select(Ligne)
        if etages is not None:
            requete = requete.where(Ligne.etage.in_([e.value for e in etages]))
        if projet is not None:
            # L'étage transprojet n'a pas de projet : il reste visible de tous les projets.
            requete = requete.where(or_(Ligne.projet == projet, Ligne.projet.is_(None)))
        if statuts is not None:
            requete = requete.where(Ligne.statut.in_([s.value for s in statuts]))
        return requete

    def _lister(
        self,
        session: Session,
        etage: EtageMemoire | None,
        projet: str | None,
        statuts: Sequence[StatutSouvenir] | None,
        limite: int,
        nature: NatureSouvenir | None,
    ) -> list[Souvenir]:
        requete = self._filtre(None if etage is None else [etage], None, statuts)
        if projet is not None:
            requete = requete.where(Ligne.projet == projet)
        if nature is not None:
            requete = requete.where(Ligne.nature == nature.value)
        requete = requete.order_by(Ligne.id).limit(limite)
        return [_modele(ligne) for ligne in session.scalars(requete)]

    def _candidats(
        self,
        session: Session,
        etages: Sequence[EtageMemoire] | None,
        projet: str | None,
        statuts: Sequence[StatutSouvenir],
    ) -> list[Souvenir]:
        requete = self._filtre(etages, projet, statuts)
        requete = requete.order_by(Ligne.id.desc()).limit(CANDIDATS_MAX)
        return [_modele(ligne) for ligne in session.scalars(requete)]

    def _modifier(
        self, session: Session, id_souvenir: str, changements: dict[str, Any]
    ) -> Souvenir:
        ligne = self._ligne(session, id_souvenir)
        for champ, valeur in changements.items():
            if champ == "statut":
                valeur = StatutSouvenir(valeur).value
            elif champ == "nature":
                valeur = NatureSouvenir(valeur).value
            elif champ == "confiance" and not 0.0 <= float(valeur) <= 1.0:
                raise ErreurPermanente("La confiance va de 0 à 1.")
            setattr(ligne, champ, valeur)
        session.flush()
        return _modele(ligne)

    def _supprimer(self, session: Session, id_souvenir: str) -> None:
        session.delete(self._ligne(session, id_souvenir))

    def _fusionner(self, session: Session, anciens: list[Souvenir], texte: str) -> Souvenir:
        premier = anciens[0]
        sources: list[dict[str, Any]] = []
        for s in anciens:
            sources.extend(x for x in s.sources if x not in sources)
        # Une leçon fusionnée avec un fait reste une leçon : la correction ne se perd pas.
        lecon = any(s.nature is NatureSouvenir.LECON for s in anciens)
        fusion = Ligne(
            etage=premier.etage.value,
            nature=(NatureSouvenir.LECON if lecon else NatureSouvenir.FAIT).value,
            projet=premier.projet,
            contenu=texte,
            sources=sources,
            confiance=max(s.confiance for s in anciens),
            usages=sum(s.usages for s in anciens),
            dernier_usage=max((s.dernier_usage for s in anciens if s.dernier_usage), default=None),
            statut=StatutSouvenir.ACTIF.value,
        )
        session.add(fusion)
        session.flush()
        for s in anciens:
            ligne = self._ligne(session, s.id)
            ligne.statut, ligne.remplace_par = StatutSouvenir.FUSIONNE.value, fusion.id
        session.flush()
        return _modele(fusion)

    def _noter_usage(self, session: Session, ids: list[str]) -> None:
        quand = self._horloge()
        for ligne in session.scalars(select(Ligne).where(Ligne.id.in_(ids))):
            ligne.usages += 1
            ligne.dernier_usage = quand

    @staticmethod
    def _tous_les_contenus(session: Session) -> list[tuple[str, str]]:
        return [(i, c) for i, c in session.execute(select(Ligne.id, Ligne.contenu))]


def _classer(
    texte: str,
    souvenirs: list[Souvenir],
    k: int,
    vecteur: bytes | None,
    vecteurs: dict[str, bytes],
) -> list[SouvenirTrouve]:
    scores = np.array([pertinence_texte(texte, s.contenu) for s in souvenirs])
    if vecteur is not None:
        q = np.frombuffer(vecteur, dtype=np.float32)
        sens = np.zeros(len(souvenirs), dtype=np.float32)
        for i, s in enumerate(souvenirs):
            brut = vecteurs.get(s.id)
            if brut is not None:
                v = np.frombuffer(brut, dtype=np.float32)
                norme = float(np.linalg.norm(q) * np.linalg.norm(v)) or 1.0
                sens[i] = max(0.0, float(np.dot(q, v)) / norme)
        scores = (1 - POIDS_SENS) * scores + POIDS_SENS * sens
    ordre = np.argsort(-scores, kind="stable")
    return [
        SouvenirTrouve(souvenir=souvenirs[i], score=float(scores[i]))
        for i in ordre[:k]
        if scores[i] >= SCORE_MIN
    ]

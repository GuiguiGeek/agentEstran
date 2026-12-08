"""Mémoire d'un agent sur SQLite : implémentation par défaut du contrat ``Memoire`` (EF-MEM).

Les souvenirs vivent dans la table ``souvenir`` de l'``agent.db`` de l'agent : une mémoire
n'est donc lisible que par son agent (EF-MEM-08). Recherche en deux voies :

- **plein texte flou**, toujours disponible (termes normalisés, inclusion, distance
  d'édition) ;
- **sens**, si un ``Embedder`` est branché : le vecteur float32 de chaque souvenir est
  gardé avec l'identifiant du modèle qui l'a produit ; la similarité cosinus est calculée
  avec numpy sur les candidats filtrés. Un changement de modèle se rattrape avec
  :meth:`MemoireSQLite.revectoriser`.

Les deux scores se combinent (moyenne pondérée) ; sans embedder, seul le texte compte.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.rag import Embedder
from estran.interfaces.types import EtageMemoire, Souvenir, SouvenirTrouve, StatutSouvenir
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

CHAMPS_MODIFIABLES = frozenset({"contenu", "confiance", "statut", "remplace_par", "sources"})


def _modele(ligne: Ligne) -> Souvenir:
    return Souvenir(
        id=ligne.id,
        etage=EtageMemoire(ligne.etage),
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


class MemoireSQLite(MagasinSQL):
    """Mémoire d'un agent, dans son ``agent.db`` ; ``embedder`` facultatif."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Memoire": "0.2.0"}

    def __init__(
        self,
        chemin: Path,
        *,
        embedder: Embedder | None = None,
        horloge: Callable[[], datetime] = maintenant,
    ) -> None:
        super().__init__(chemin, horloge=horloge)
        self._embedder = embedder

    # --- API du contrat -------------------------------------------------------------------

    async def ecrire(self, souvenir: Souvenir) -> Souvenir:
        if souvenir.etage is EtageMemoire.TRANSPROJET:
            souvenir = souvenir.model_copy(update={"projet": None})
        elif not souvenir.projet:
            raise ErreurPermanente(f"Un souvenir de l'étage {souvenir.etage} exige un projet.")
        vecteur = await self._vecteur(souvenir.contenu)
        return await self._executer(self._ecrire, souvenir, vecteur)

    async def lire(self, id_souvenir: str) -> Souvenir | None:
        return await self._executer(self._lire, id_souvenir)

    async def lister(
        self,
        etage: EtageMemoire | None = None,
        projet: str | None = None,
        statuts: Sequence[StatutSouvenir] | None = (StatutSouvenir.ACTIF,),
        limite: int = 1000,
    ) -> list[Souvenir]:
        return await self._executer(self._lister, etage, projet, statuts, limite)

    async def chercher(
        self,
        requete: str,
        etages: Sequence[EtageMemoire] | None = None,
        projet: str | None = None,
        k: int = 10,
        statuts: Sequence[StatutSouvenir] = (StatutSouvenir.ACTIF,),
    ) -> list[SouvenirTrouve]:
        vecteur = await self._vecteur(requete, requete=True)
        return await self._executer(self._chercher, requete, etages, projet, k, statuts, vecteur)

    async def modifier(self, id_souvenir: str, changements: dict[str, Any]) -> Souvenir:
        inconnus = set(changements) - CHAMPS_MODIFIABLES
        if inconnus:
            raise ErreurPermanente(f"Champs non modifiables : {', '.join(sorted(inconnus))}")
        vecteur = None
        if "contenu" in changements:
            vecteur = await self._vecteur(str(changements["contenu"]))
        return await self._executer(self._modifier, id_souvenir, changements, vecteur)

    async def supprimer(self, id_souvenir: str) -> None:
        await self._executer(self._supprimer, id_souvenir)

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
        return await self._executer(self._fusionner, presents, texte, vecteur)

    async def marquer_conflit(self, id_souvenir: str, motif: str) -> None:
        await self._executer(
            self._modifier, id_souvenir, {"statut": StatutSouvenir.A_VALIDER.value}, None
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
        total = 0
        while True:
            a_faire = await self._executer(self._sans_vecteur, modele, lot)
            if not a_faire:
                return total
            vecteurs = await self._embedder.vectoriser([t for _, t in a_faire])
            paires = [(i, _octets(v)) for (i, _), v in zip(a_faire, vecteurs, strict=True)]
            await self._executer(self._poser_vecteurs, paires, modele)
            total += len(paires)

    # --- Outils internes ------------------------------------------------------------------

    async def _vecteur(self, texte: str, requete: bool = False) -> bytes | None:
        if self._embedder is None:
            return None
        (v,) = await self._embedder.vectoriser([texte], requete=requete)
        return _octets(v)

    @property
    def _modele_vecteur(self) -> str | None:
        return None if self._embedder is None else self._embedder.identifiant_modele

    @staticmethod
    def _ligne(session: Session, id_souvenir: str) -> Ligne:
        ligne = session.get(Ligne, id_souvenir)
        if ligne is None:
            raise ErreurPermanente(f"Souvenir introuvable : {id_souvenir}")
        return ligne

    # --- Opérations -----------------------------------------------------------------------

    def _ecrire(self, session: Session, s: Souvenir, vecteur: bytes | None) -> Souvenir:
        ligne = Ligne(
            etage=s.etage.value,
            projet=s.projet,
            contenu=s.contenu,
            sources=list(s.sources),
            confiance=s.confiance,
            usages=s.usages,
            dernier_usage=s.dernier_usage,
            statut=s.statut.value,
            remplace_par=s.remplace_par,
            vecteur=vecteur,
            modele_vecteur=self._modele_vecteur if vecteur is not None else None,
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
    ) -> list[Souvenir]:
        requete = self._filtre(None if etage is None else [etage], None, statuts)
        if projet is not None:
            requete = requete.where(Ligne.projet == projet)
        requete = requete.order_by(Ligne.id).limit(limite)
        return [_modele(ligne) for ligne in session.scalars(requete)]

    def _chercher(
        self,
        session: Session,
        texte: str,
        etages: Sequence[EtageMemoire] | None,
        projet: str | None,
        k: int,
        statuts: Sequence[StatutSouvenir],
        vecteur: bytes | None,
    ) -> list[SouvenirTrouve]:
        requete = self._filtre(etages, projet, statuts)
        lignes = list(session.scalars(requete.order_by(Ligne.id.desc()).limit(CANDIDATS_MAX)))
        if not lignes:
            return []
        scores = np.array([pertinence_texte(texte, ligne.contenu) for ligne in lignes])
        if vecteur is not None:
            q = np.frombuffer(vecteur, dtype=np.float32)
            sens = np.zeros(len(lignes), dtype=np.float32)
            for i, ligne in enumerate(lignes):
                if ligne.vecteur is not None and ligne.modele_vecteur == self._modele_vecteur:
                    v = np.frombuffer(ligne.vecteur, dtype=np.float32)
                    norme = float(np.linalg.norm(q) * np.linalg.norm(v)) or 1.0
                    sens[i] = max(0.0, float(np.dot(q, v)) / norme)
            scores = (1 - POIDS_SENS) * scores + POIDS_SENS * sens
        ordre = np.argsort(-scores, kind="stable")
        return [
            SouvenirTrouve(souvenir=_modele(lignes[i]), score=float(scores[i]))
            for i in ordre[:k]
            if scores[i] >= SCORE_MIN
        ]

    def _modifier(
        self, session: Session, id_souvenir: str, changements: dict[str, Any], vecteur: bytes | None
    ) -> Souvenir:
        ligne = self._ligne(session, id_souvenir)
        for champ, valeur in changements.items():
            if champ == "statut":
                valeur = StatutSouvenir(valeur).value
            elif champ == "confiance" and not 0.0 <= float(valeur) <= 1.0:
                raise ErreurPermanente("La confiance va de 0 à 1.")
            setattr(ligne, champ, valeur)
        if vecteur is not None:
            ligne.vecteur, ligne.modele_vecteur = vecteur, self._modele_vecteur
        session.flush()
        return _modele(ligne)

    def _supprimer(self, session: Session, id_souvenir: str) -> None:
        session.delete(self._ligne(session, id_souvenir))

    def _fusionner(
        self, session: Session, anciens: list[Souvenir], texte: str, vecteur: bytes | None
    ) -> Souvenir:
        premier = anciens[0]
        sources: list[dict[str, Any]] = []
        for s in anciens:
            sources.extend(x for x in s.sources if x not in sources)
        fusion = Ligne(
            etage=premier.etage.value,
            projet=premier.projet,
            contenu=texte,
            sources=sources,
            confiance=max(s.confiance for s in anciens),
            usages=sum(s.usages for s in anciens),
            dernier_usage=max((s.dernier_usage for s in anciens if s.dernier_usage), default=None),
            statut=StatutSouvenir.ACTIF.value,
            vecteur=vecteur,
            modele_vecteur=self._modele_vecteur if vecteur is not None else None,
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
    def _sans_vecteur(session: Session, modele: str, lot: int) -> list[tuple[str, str]]:
        requete = (
            select(Ligne.id, Ligne.contenu)
            .where(or_(Ligne.modele_vecteur.is_(None), Ligne.modele_vecteur != modele))
            .order_by(Ligne.id)
            .limit(lot)
        )
        return [(i, c) for i, c in session.execute(requete)]

    @staticmethod
    def _poser_vecteurs(session: Session, paires: list[tuple[str, bytes]], modele: str) -> None:
        for id_souvenir, octets in paires:
            ligne = session.get(Ligne, id_souvenir)
            if ligne is not None:
                ligne.vecteur, ligne.modele_vecteur = octets, modele

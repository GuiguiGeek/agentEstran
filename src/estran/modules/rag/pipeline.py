"""Pipeline RAG : indexation incrémentale et recherche à trois niveaux (spécifications 7.1, 7.2).

Indexation d'une source (:meth:`MoteurRag.indexer`) :

1. le connecteur signale les documents créés, modifiés ou supprimés depuis le dernier passage
   (son état est conservé dans ``rag.db``, table ``rag_source``) ;
2. chaque document est décodé, découpé par structure ; une portion dont l'empreinte n'a pas
   changé n'est pas retraitée, une empreinte déjà connue ailleurs est marquée doublon ;
3. les portions nouvelles ou modifiées sont étiquetées et vectorisées par lots ;
4. écriture dans une transaction unique : table ``rag_portion`` et trois index ; les portions
   disparues sont supprimées partout.

Recherche (:meth:`MoteurRag.rechercher`) : analyse de la requête, trois recherches en
parallèle (vectorielle, hashtags, plein texte flou ; 30 candidats chacune), fusion RRF
pondérée, puis lecture des portions. :meth:`MoteurRag.contexte` met le résultat en forme
balisée pour un modèle, dans un budget de tokens.

Changement de modèle d'embedding (EF-RAG-13, ET-RAG-01) : le nouvel index se construit à
côté de l'ancien (:meth:`MoteurRag.revectoriser`, en tâche de fond), qui reste actif jusqu'à
la bascule. Pendant la reconstruction, le niveau vectoriel interroge l'ancien index si le
modèle précédent est encore fourni (``embedder_precedent``), sinon il se tait et les niveaux
hashtags et plein texte, indépendants du modèle, continuent de servir.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from estran.core.evenements import span
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.rag import Connecteur, Embedder, Etiqueteur
from estran.interfaces.types import Portion, ResultatRecherche
from estran.modules.rag.connecteurs import SUPPRIME
from estran.modules.rag.decoupage import DecoupeurStructure, type_document_pour
from estran.modules.rag.etiquetage import EtiqueteurRegles, IndexHashtags, normaliser_hashtag
from estran.modules.rag.extraction import extraire
from estran.modules.rag.fusion import HASHTAGS, TEXTE, VECTORIEL, FusionRRF, mettre_en_forme
from estran.modules.rag.requete import analyser_requete
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.texte import IndexTexteSQLite
from estran.modules.rag.vectoriel import CONSTRUCTION, IndexVectorielSQLite, modele_actif
from estran.modules.rag.voisins import VoisinsHashtags

CANDIDATS = 30
LOT_INDEXATION = 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rag_portion (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    chemin TEXT NOT NULL,
    position INTEGER NOT NULL,
    texte TEXT NOT NULL,
    titres TEXT NOT NULL,
    hashtags TEXT NOT NULL,
    empreinte TEXT NOT NULL,
    doublon_de TEXT,
    modele TEXT NOT NULL,
    indexe_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rag_portion_document ON rag_portion (source, chemin);
CREATE INDEX IF NOT EXISTS rag_portion_empreinte ON rag_portion (empreinte);
CREATE TABLE IF NOT EXISTS rag_source (
    nom TEXT PRIMARY KEY,
    etat TEXT NOT NULL,
    mis_a_jour_le TEXT NOT NULL
);
"""


@dataclass
class BilanIndexation:
    documents: int = 0
    portions_nouvelles: int = 0
    portions_inchangees: int = 0
    portions_supprimees: int = 0
    doublons: int = 0
    ignores: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResultatRag:
    portion: Portion
    score: float
    niveaux: tuple[str, ...]


def _etat_connecteur(connecteur: Connecteur) -> dict[str, Any]:
    """État à conserver entre deux passages : empreintes (dossier) ou dernier commit (Git)."""
    etat: dict[str, Any] = {}
    empreintes = getattr(connecteur, "etat", None)
    if isinstance(empreintes, dict):
        etat["etat"] = empreintes
    if hasattr(connecteur, "dernier_commit"):
        etat["dernier_commit"] = connecteur.dernier_commit
    return etat


def _restaurer_connecteur(connecteur: Connecteur, etat: Mapping[str, Any]) -> None:
    empreintes = getattr(connecteur, "etat", None)
    if "etat" in etat and isinstance(empreintes, dict):
        empreintes.clear()
        empreintes.update(etat["etat"])
    if "dernier_commit" in etat and hasattr(connecteur, "dernier_commit"):
        setattr(connecteur, "dernier_commit", etat["dernier_commit"])  # noqa: B010


def _type_document(connecteur: Connecteur, chemin: str) -> str | None:
    """Type annoncé par le connecteur (en-tête HTTP d'une page web), sinon par l'extension."""
    annonce = getattr(connecteur, "type_document", None)
    if callable(annonce):
        type_document = annonce(chemin)
        if isinstance(type_document, str):
            return type_document
    return type_document_pour(chemin)


def _ligne_vers_portion(ligne: sqlite3.Row | tuple[Any, ...]) -> Portion:
    pid, source, chemin, position, texte, titres, hashtags, empreinte = ligne[:8]
    return Portion(
        id=pid, source=source, chemin=chemin, position=position, texte=texte,
        titres=json.loads(titres), hashtags=json.loads(hashtags), empreinte=empreinte,
    )  # fmt: skip


class MoteurRag:
    """Indexation et recherche d'un agent, sur un fichier ``rag.db``."""

    def __init__(
        self,
        base: BaseRag | Path | str,
        embedder: Embedder,
        etiqueteur: Etiqueteur | None = None,
        decoupeur: DecoupeurStructure | None = None,
        fusion: FusionRRF | None = None,
        synonymes: Mapping[str, str] | None = None,
        embedder_precedent: Embedder | None = None,
    ) -> None:
        self.base = base if isinstance(base, BaseRag) else BaseRag(base)
        self.embedder = embedder
        self.embedder_precedent = embedder_precedent
        self.etiqueteur: Etiqueteur = etiqueteur or EtiqueteurRegles(dict(synonymes or {}))
        self.decoupeur = decoupeur or DecoupeurStructure()
        self.fusion = fusion or FusionRRF()
        self.synonymes = dict(synonymes or {})
        self.base.script(_SCHEMA)
        self.texte = IndexTexteSQLite(self.base)
        self.hashtags = IndexHashtags(self.base, self.synonymes)
        self.vectoriel = IndexVectorielSQLite(
            self.base, embedder.identifiant_modele, embedder.dimension
        )
        self.voisins = VoisinsHashtags(self.base, embedder)
        self._precedent: IndexVectorielSQLite | None = None

    # Changement de modèle d'embedding (EF-RAG-13)

    @property
    def reconstruction_requise(self) -> bool:
        """Vrai tant que l'index du modèle courant n'est pas actif (ancien index en service)."""
        return self.vectoriel.etat == CONSTRUCTION

    def _index_precedent(self) -> IndexVectorielSQLite | None:
        precedent = self.embedder_precedent
        if precedent is None or modele_actif(self.base) != precedent.identifiant_modele:
            return None
        if self._precedent is None:
            self._precedent = IndexVectorielSQLite(
                self.base, precedent.identifiant_modele, precedent.dimension
            )
        return self._precedent

    async def revectoriser(self, taille_lot: int = 64) -> int:
        """Remplit l'index du modèle courant, puis bascule (EF-RAG-13) ; rend le nombre traité.

        Reprenable : une portion déjà dans le nouvel index n'est pas refaite. L'ancien index
        sert les recherches jusqu'à :meth:`IndexVectorielSQLite.activer`.
        """
        if not self.reconstruction_requise:
            return 0
        table = self.vectoriel.table
        traitees = 0
        with span("rag.revectoriser", modele=self.embedder.identifiant_modele) as suivi:
            while True:
                lignes = self.base.lire(
                    lambda c: c.execute(
                        "SELECT id, source, texte, titres FROM rag_portion WHERE id NOT IN "
                        f"(SELECT portion_id FROM {table}) ORDER BY id LIMIT ?",
                        (taille_lot,),
                    ).fetchall()
                )
                if not lignes:
                    break
                textes = []
                for _, _, texte, titres in lignes:
                    chemin_titres = json.loads(titres)
                    textes.append(
                        " > ".join(chemin_titres) + "\n" + texte if chemin_titres else texte
                    )
                vecteurs = await self.embedder.vectoriser(textes)
                elements = [(str(pid), v, str(src)) for (pid, src, _, _), v in
                            zip(lignes, vecteurs, strict=True)]  # fmt: skip
                await self.base.en_fond(partial(self.vectoriel.inserer_lot_sync, elements))
                traitees += len(lignes)

            modele = self.embedder.identifiant_modele

            def basculer() -> None:
                self.vectoriel.activer()
                with self.base.transaction() as c:
                    c.execute("UPDATE rag_portion SET modele = ?", (modele,))

            await self.base.en_fond(basculer)
            self._precedent = None
            suivi.definir(portions=traitees)
        return traitees

    # Indexation

    def _portions_du_document(self, source: str, chemin: str) -> dict[str, str]:
        lignes = self.base.lire(
            lambda c: c.execute(
                "SELECT id, empreinte FROM rag_portion WHERE source = ? AND chemin = ?",
                (source, chemin),
            ).fetchall()
        )
        return {pid: emp for pid, emp in lignes}

    def _doublon_de(self, portion: Portion) -> str | None:
        ligne = self.base.lire(
            lambda c: c.execute(
                "SELECT id FROM rag_portion WHERE empreinte = ? AND id != ? LIMIT 1",
                (portion.empreinte, portion.id),
            ).fetchone()
        )
        return None if ligne is None else str(ligne[0])

    def _supprimer(self, c: sqlite3.Connection, identifiants: Sequence[str]) -> None:
        for pid in identifiants:
            c.execute("DELETE FROM rag_portion WHERE id = ?", (pid,))
            c.execute("DELETE FROM texte_fts WHERE portion_id = ?", (pid,))
            c.execute("DELETE FROM texte_terme WHERE portion_id = ?", (pid,))
            c.execute("DELETE FROM hashtag_portion WHERE portion_id = ?", (pid,))
            c.execute(f"DELETE FROM {self.vectoriel.table} WHERE portion_id = ?", (pid,))

    async def _ecrire(
        self, portions: Sequence[Portion], doublons: Mapping[str, str | None]
    ) -> None:
        """Étiquette, vectorise puis écrit un lot dans une seule transaction."""
        if not portions:
            return
        etiquettes = await self.etiqueteur.etiqueter(portions)
        textes = [" > ".join(p.titres) + "\n" + p.texte if p.titres else p.texte
                  for p in portions]  # fmt: skip
        vecteurs = await self.embedder.vectoriser(textes)
        maintenant = datetime.now(UTC).isoformat()

        def ecrire() -> None:
            with self.base.transaction() as c:
                self._supprimer(c, [p.id for p in portions])
                for portion, hashtags in zip(portions, etiquettes, strict=True):
                    c.execute(
                        "INSERT INTO rag_portion (id, source, chemin, position, texte, titres, "
                        "hashtags, empreinte, doublon_de, modele, indexe_le) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (portion.id, portion.source, portion.chemin, portion.position,
                         portion.texte, json.dumps(portion.titres, ensure_ascii=False),
                         json.dumps(hashtags, ensure_ascii=False), portion.empreinte,
                         doublons.get(portion.id), self.embedder.identifiant_modele,
                         maintenant),
                    )  # fmt: skip
                    # Les index se joignent à la transaction ouverte : tout ou rien.
                    self.texte.inserer_sync(portion.id, portion.texte)
                    self.hashtags.inserer_sync(portion.id, hashtags)
                self.vectoriel.inserer_lot_sync(
                    [(p.id, v, p.source) for p, v in zip(portions, vecteurs, strict=True)]
                )

        await self.base.en_fond(ecrire)
        normaux = {normaliser_hashtag(h, self.synonymes) for liste in etiquettes for h in liste}
        await self.voisins.mettre_a_jour(sorted(h for h in normaux if h))

    def _charger_etat(self, nom: str) -> dict[str, Any]:
        ligne = self.base.lire(
            lambda c: c.execute("SELECT etat FROM rag_source WHERE nom = ?", (nom,)).fetchone()
        )
        return {} if ligne is None else dict(json.loads(ligne[0]))

    def _sauver_etat(self, nom: str, etat: Mapping[str, Any]) -> None:
        with self.base.transaction() as c:
            c.execute(
                "INSERT INTO rag_source (nom, etat, mis_a_jour_le) VALUES (?, ?, ?) "
                "ON CONFLICT (nom) DO UPDATE SET etat = excluded.etat, "
                "mis_a_jour_le = excluded.mis_a_jour_le",
                (nom, json.dumps(etat, ensure_ascii=False), datetime.now(UTC).isoformat()),
            )

    async def indexer(self, nom: str, connecteur: Connecteur) -> BilanIndexation:
        """Indexe les changements d'une source depuis le dernier passage."""
        bilan = BilanIndexation()
        with span("rag.indexer", source=nom) as suivi:
            etat_initial = await self.base.en_fond(partial(self._charger_etat, nom))
            _restaurer_connecteur(connecteur, etat_initial)
            en_attente: list[Portion] = []
            doublons: dict[str, str | None] = {}
            async for chemin, nature in connecteur.detecter_changements():
                bilan.documents += 1
                anciennes = await self.base.en_fond(
                    partial(self._portions_du_document, nom, chemin)
                )
                if nature == SUPPRIME:
                    await self._supprimer_en_fond(list(anciennes))
                    bilan.portions_supprimees += len(anciennes)
                    continue
                type_document = _type_document(connecteur, chemin)
                extrait = None
                if type_document is not None:
                    try:
                        extrait = extraire(await connecteur.lire(chemin), type_document)
                    except (ErreurPermanente, OSError):
                        extrait = None
                if extrait is None:
                    bilan.ignores.append(chemin)
                    if anciennes:
                        await self._supprimer_en_fond(list(anciennes))
                        bilan.portions_supprimees += len(anciennes)
                    continue
                texte, type_decoupe = extrait
                portions = self.decoupeur.decouper(texte, type_decoupe, nom, chemin)
                gardees = {p.id for p in portions}
                disparues = [pid for pid in anciennes if pid not in gardees]
                if disparues:
                    await self._supprimer_en_fond(disparues)
                    bilan.portions_supprimees += len(disparues)
                for portion in portions:
                    if anciennes.get(portion.id) == portion.empreinte:
                        bilan.portions_inchangees += 1
                        continue
                    doublons[portion.id] = await self.base.en_fond(
                        partial(self._doublon_de, portion)
                    )
                    bilan.doublons += doublons[portion.id] is not None
                    en_attente.append(portion)
                    if len(en_attente) >= LOT_INDEXATION:
                        await self._ecrire(en_attente, doublons)
                        bilan.portions_nouvelles += len(en_attente)
                        en_attente = []
            await self._ecrire(en_attente, doublons)
            bilan.portions_nouvelles += len(en_attente)
            if bilan.portions_supprimees or bilan.portions_nouvelles:
                await self.base.en_fond(self.voisins.oublier_absents)
            await self.base.en_fond(
                partial(self._sauver_etat, nom, _etat_connecteur(connecteur))
            )
            suivi.definir(
                documents=bilan.documents, nouvelles=bilan.portions_nouvelles,
                supprimees=bilan.portions_supprimees,
            )  # fmt: skip
        return bilan

    async def retirer_source(self, nom: str) -> int:
        """Retire toutes les portions d'une source et son état (EF-RAG-10) ; rend leur nombre."""
        with span("rag.retirer", source=nom) as suivi:
            identifiants = [
                str(ligne[0])
                for ligne in self.base.lire(
                    lambda c: c.execute(
                        "SELECT id FROM rag_portion WHERE source = ?", (nom,)
                    ).fetchall()
                )
            ]
            await self._supprimer_en_fond(identifiants)

            def oublier() -> None:
                with self.base.transaction() as c:
                    c.execute("DELETE FROM rag_source WHERE nom = ?", (nom,))

            await self.base.en_fond(oublier)
            if identifiants:
                await self.base.en_fond(self.voisins.oublier_absents)
            suivi.definir(supprimees=len(identifiants))
        return len(identifiants)

    def sources(self) -> dict[str, dict[str, Any]]:
        """Sources indexées : portions, documents et date du dernier passage."""

        def lire(c: sqlite3.Connection) -> dict[str, dict[str, Any]]:
            resultat: dict[str, dict[str, Any]] = {}
            for nom, portions, documents in c.execute(
                "SELECT source, count(*), count(DISTINCT chemin) FROM rag_portion GROUP BY 1"
            ):
                resultat[nom] = {"portions": portions, "documents": documents, "passage": None}
            for nom, passage in c.execute("SELECT nom, mis_a_jour_le FROM rag_source"):
                resultat.setdefault(nom, {"portions": 0, "documents": 0})["passage"] = passage
            return resultat

        return self.base.lire(lire)

    async def _supprimer_en_fond(self, identifiants: list[str]) -> None:
        await self.base.en_fond(lambda: self._tx_supprimer(identifiants))

    def _tx_supprimer(self, identifiants: Sequence[str]) -> None:
        with self.base.transaction() as c:
            self._supprimer(c, identifiants)
        self.texte._vocabulaire = None
        self.hashtags._vocabulaire = None

    # Recherche

    def portions(self, identifiants: Sequence[str]) -> dict[str, Portion]:
        if not identifiants:
            return {}
        marques = ",".join("?" * len(identifiants))
        lignes = self.base.lire(
            lambda c: c.execute(
                "SELECT id, source, chemin, position, texte, titres, hashtags, empreinte "
                f"FROM rag_portion WHERE id IN ({marques})",
                list(identifiants),
            ).fetchall()
        )
        return {ligne[0]: _ligne_vers_portion(ligne) for ligne in lignes}

    def dates(self, identifiants: Sequence[str]) -> dict[str, datetime]:
        marques = ",".join("?" * len(identifiants))
        lignes = self.base.lire(
            lambda c: c.execute(
                f"SELECT id, indexe_le FROM rag_portion WHERE id IN ({marques})",
                list(identifiants),
            ).fetchall()
        )
        return {pid: datetime.fromisoformat(d) for pid, d in lignes}

    async def rechercher(
        self,
        requete: str,
        k: int = 10,
        poids: Mapping[str, float] | None = None,
        source: str | None = None,
    ) -> list[ResultatRag]:
        with span("rag.rechercher", k=k) as suivi:
            analyse = analyser_requete(requete, self.synonymes)
            filtres = {"source": source} if source else None

            async def semantique() -> tuple[list[ResultatRecherche], list[ResultatRecherche]]:
                # Un seul appel au modèle : la requête et ses hashtags candidats ensemble.
                textes = [requete, *(h.replace("-", " ") for h in analyse.hashtags)]
                vecteurs = await self.embedder.vectoriser(textes, requete=True)
                voisins = await self.base.en_fond(
                    partial(self.voisins.voisins_de_vecteurs, analyse.hashtags, vecteurs[1:])
                )
                return await asyncio.gather(
                    self._chercher_vectoriel(requete, vecteurs[0], filtres),
                    self.hashtags.chercher(analyse.hashtags, CANDIDATS, voisins, source=source),
                )

            (vectoriels, par_hashtags), plein_texte = await asyncio.gather(
                semantique(), self.texte.chercher(requete, CANDIDATS, source=source)
            )
            listes = {VECTORIEL: vectoriels, HASHTAGS: par_hashtags, TEXTE: plein_texte}
            fusion = self.fusion.fusionner(listes, dict(poids or {}))
            taille_lot = max(k * 3, 1)
            resultats: list[ResultatRag] = []
            for debut in range(0, len(fusion), taille_lot):
                lot = fusion[debut : debut + taille_lot]
                trouvees = await self.base.en_fond(
                    partial(self.portions, [r.portion_id for r in lot])
                )
                for r in lot:
                    portion = trouvees.get(r.portion_id)
                    if portion is None or (source and portion.source != source):
                        continue
                    niveaux = tuple(
                        n for n, liste in listes.items()
                        if any(x.portion_id == r.portion_id for x in liste)
                    )  # fmt: skip
                    resultats.append(ResultatRag(portion, r.score, niveaux))
                    if len(resultats) >= k:
                        break
                if len(resultats) >= k:
                    break
            suivi.definir(**{f"candidats_{n}": len(v) for n, v in listes.items()})
            return resultats

    async def _chercher_vectoriel(
        self, requete: str, vecteur: Sequence[float], filtres: dict[str, Any] | None
    ) -> list[ResultatRecherche]:
        if not self.reconstruction_requise:
            return await self.vectoriel.chercher(vecteur, CANDIDATS, filtres)
        precedent = self._index_precedent()
        if precedent is None or self.embedder_precedent is None:
            return []  # hashtags et plein texte servent seuls pendant la reconstruction
        (ancien,) = await self.embedder_precedent.vectoriser([requete], requete=True)
        return await precedent.chercher(ancien, CANDIDATS, filtres)

    async def contexte(self, requete: str, budget_tokens: int = 2000, k: int = 10) -> str:
        """Portions pertinentes balisées comme données, prêtes pour un modèle."""
        resultats = await self.rechercher(requete, k)
        portions = [r.portion for r in resultats]
        dates = await self.base.en_fond(partial(self.dates, [p.id for p in portions]))
        return mettre_en_forme(portions, budget_tokens, dates)

    def statistiques(self) -> dict[str, int]:
        def compter(c: sqlite3.Connection) -> dict[str, int]:
            portions, documents, sources = c.execute(
                "SELECT count(*), count(DISTINCT source || '/' || chemin), count(DISTINCT source) "
                "FROM rag_portion"
            ).fetchone()
            return {"portions": portions, "documents": documents, "sources": sources}

        return self.base.lire(compter)

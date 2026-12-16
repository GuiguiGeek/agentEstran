"""Index vectoriel sqlite-vec (étape 3.2, EF-RAG-05, ET-RAG-01).

Un index par modèle d'embedding : la table virtuelle ``vec0`` porte un nom dérivé de
l'identifiant du modèle (nom et version), et le registre ``vec_index`` dit lequel est actif.
Changer de modèle crée un nouvel index « en construction », rempli en tâche de fond pendant
que l'ancien sert les recherches, puis :meth:`IndexVectorielSQLite.activer` bascule les deux
d'un coup, dans une transaction (ET-RAG-01).

Distance cosinus ; le score rendu est la similarité (1 − distance). La colonne de métadonnées
``source`` permet de filtrer la recherche par source sans post-filtrage.

sqlite-vec est encore en 0.1.x (risque R-02) : il reste isolé derrière ce module et le
contrat ``IndexVectoriel``.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import sqlite_vec

from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.interfaces.types import ResultatRecherche
from estran.modules.rag.stockage import BaseRag

ACTIF = "actif"
CONSTRUCTION = "construction"
ANCIEN = "ancien"

_REGISTRE = """
CREATE TABLE IF NOT EXISTS vec_index (
    table_nom TEXT PRIMARY KEY,
    modele TEXT NOT NULL UNIQUE,
    dimension INTEGER NOT NULL,
    etat TEXT NOT NULL,
    cree_le TEXT NOT NULL,
    active_le TEXT
);
"""


def charger_extension(connexion: sqlite3.Connection) -> None:
    """Charge sqlite-vec dans la connexion ; message clair si Python l'interdit."""
    if not hasattr(connexion, "enable_load_extension"):
        raise ErreurConfiguration(
            "Ce Python ne permet pas de charger des extensions SQLite (sqlite-vec) : "
            "installez Estran avec uv, dont les Python le permettent."
        )
    connexion.enable_load_extension(True)
    try:
        sqlite_vec.load(connexion)
    finally:
        connexion.enable_load_extension(False)


def nom_table(modele: str) -> str:
    """Nom de table sûr et stable pour un identifiant de modèle quelconque."""
    lisible = re.sub(r"[^a-z0-9]+", "_", modele.lower()).strip("_")[:40]
    return f"vec_{lisible}_{hashlib.sha256(modele.encode()).hexdigest()[:8]}"


def modele_actif(base: BaseRag) -> str | None:
    """Identifiant du modèle de l'index actif, ou ``None`` s'il n'y en a pas encore."""
    base.script(_REGISTRE)
    ligne = base.lire(
        lambda c: c.execute("SELECT modele FROM vec_index WHERE etat = ?", (ACTIF,)).fetchone()
    )
    return None if ligne is None else str(ligne[0])


class IndexVectorielSQLite:
    """Implémentation par défaut du contrat ``IndexVectoriel``, pour un modèle donné."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"IndexVectoriel": "0.1.0"}

    def __init__(self, base: BaseRag | Path | str, modele: str, dimension: int) -> None:
        if dimension <= 0:
            raise ValueError("La dimension doit être positive.")
        self.base = base if isinstance(base, BaseRag) else BaseRag(base)
        self.modele = modele
        self.dimension = dimension
        self.table = nom_table(modele)
        self.base.etendre(charger_extension)
        self.base.script(_REGISTRE)
        with self.base.transaction() as c:
            ligne = c.execute(
                "SELECT dimension FROM vec_index WHERE modele = ?", (modele,)
            ).fetchone()
            if ligne is not None and ligne[0] != dimension:
                raise ErreurPermanente(
                    f"L'index du modèle {modele} a la dimension {ligne[0]}, pas {dimension}."
                )
            if ligne is None:
                actif = c.execute("SELECT 1 FROM vec_index WHERE etat = ?", (ACTIF,)).fetchone()
                c.execute(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS {self.table} USING vec0("
                    "portion_id TEXT PRIMARY KEY, "
                    f"vecteur FLOAT[{dimension}] distance_metric=cosine, "
                    "source TEXT)"
                )
                maintenant = datetime.now(UTC).isoformat()
                # Le premier index est actif d'emblée ; les suivants se construisent à côté.
                c.execute(
                    "INSERT INTO vec_index (table_nom, modele, dimension, etat, cree_le, "
                    "active_le) VALUES (?, ?, ?, ?, ?, ?)",
                    (self.table, modele, dimension, CONSTRUCTION if actif else ACTIF,
                     maintenant, None if actif else maintenant),
                )  # fmt: skip

    @property
    def etat(self) -> str:
        ligne = self.base.lire(
            lambda c: c.execute(
                "SELECT etat FROM vec_index WHERE modele = ?", (self.modele,)
            ).fetchone()
        )
        return str(ligne[0])

    def activer(self, supprimer_ancien: bool = True) -> None:
        """Bascule atomique : cet index devient actif, l'ancien est retiré (ET-RAG-01)."""
        with self.base.transaction() as c:
            anciens = c.execute(
                "SELECT table_nom FROM vec_index WHERE etat = ? AND modele != ?",
                (ACTIF, self.modele),
            ).fetchall()
            c.execute(
                "UPDATE vec_index SET etat = ? WHERE etat = ? AND modele != ?",
                (ANCIEN, ACTIF, self.modele),
            )
            c.execute(
                "UPDATE vec_index SET etat = ?, active_le = ? WHERE modele = ?",
                (ACTIF, datetime.now(UTC).isoformat(), self.modele),
            )
            if supprimer_ancien:
                for (table,) in anciens:
                    c.execute(f"DROP TABLE IF EXISTS {table}")
                    c.execute("DELETE FROM vec_index WHERE table_nom = ?", (table,))

    def _verifier(self, vecteur: Sequence[float]) -> bytes:
        if len(vecteur) != self.dimension:
            raise ErreurPermanente(
                f"Vecteur de dimension {len(vecteur)}, {self.dimension} attendue."
            )
        octets: bytes = sqlite_vec.serialize_float32(list(vecteur))
        return octets

    def inserer_lot_sync(self, elements: Sequence[tuple[str, Sequence[float], str]]) -> None:
        """Insère ou remplace des (portion_id, vecteur, source) en une transaction."""
        lignes = [(p, self._verifier(v), s) for p, v, s in elements]
        with self.base.transaction() as c:
            c.executemany(
                f"DELETE FROM {self.table} WHERE portion_id = ?", [(p,) for p, *_ in lignes]
            )
            c.executemany(
                f"INSERT INTO {self.table} (portion_id, vecteur, source) VALUES (?, ?, ?)", lignes
            )

    def supprimer_sync(self, portion_id: str) -> None:
        with self.base.transaction() as c:
            c.execute(f"DELETE FROM {self.table} WHERE portion_id = ?", (portion_id,))

    async def inserer(self, portion_id: str, vecteur: Sequence[float], source: str = "") -> None:
        await self.base.en_fond(lambda: self.inserer_lot_sync([(portion_id, vecteur, source)]))

    async def supprimer(self, portion_id: str) -> None:
        await self.base.en_fond(lambda: self.supprimer_sync(portion_id))

    def chercher_sync(
        self, vecteur: Sequence[float], k: int, filtres: dict[str, Any] | None = None
    ) -> list[ResultatRecherche]:
        if k <= 0:
            return []
        inconnus = set(filtres or {}) - {"source"}
        if inconnus:
            raise ErreurPermanente(f"Filtres non pris en charge : {sorted(inconnus)}")
        requete = f"SELECT portion_id, distance FROM {self.table} WHERE vecteur MATCH ? AND k = ?"
        parametres: list[Any] = [self._verifier(vecteur), k]
        if filtres and "source" in filtres:
            requete += " AND source = ?"
            parametres.append(filtres["source"])
        lignes = self.base.lire(
            lambda c: c.execute(requete + " ORDER BY distance", parametres).fetchall()
        )
        # Distance indéfinie (vecteur nul) : aucun sens sémantique, la ligne est écartée.
        return [
            ResultatRecherche(portion_id=p, score=round(1 - d, 6))
            for p, d in lignes
            if d is not None
        ]

    async def chercher(
        self, vecteur: Sequence[float], k: int, filtres: dict[str, Any] | None = None
    ) -> list[ResultatRecherche]:
        return await self.base.en_fond(lambda: self.chercher_sync(vecteur, k, filtres))

    def nombre(self) -> int:
        return int(
            self.base.lire(lambda c: c.execute(f"SELECT count(*) FROM {self.table}").fetchone()[0])
        )

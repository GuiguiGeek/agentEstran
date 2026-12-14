"""Index plein texte flou : FTS5 en trigrammes et RapidFuzz (étape 3.3, EF-RAG-07).

Deux passes, pensées pour les noms propres et les identifiants que l'embedding rate :

1. **Trigrammes** (FTS5, tokenizer ``trigram``) : retrouve un terme ou un fragment de terme
   n'importe où dans une portion (« ordonnanc » trouve « Ordonnanceur ») ; ``bm25`` classe.
2. **Distance d'édition** (RapidFuzz) sur le vocabulaire de l'index : retrouve un terme mal
   orthographié jusqu'à ``tolerance`` modifications (2 par défaut, 1 pour un terme de moins de
   6 lettres, pour éviter le bruit sur les mots courts).

Le texte est indexé normalisé (minuscules, sans accents) : la recherche ignore donc casse et
accents sur toutes les versions de SQLite, l'option ``remove_diacritics`` du tokenizer
trigram n'existant qu'à partir de SQLite 3.45.

Score d'une portion : pour chaque terme de la requête, la meilleure qualité de
correspondance trouvée (1 pour un terme exact, moins pour un terme approché), plus un
départage par ``bm25``. Seul l'ordre compte : la fusion (RRF) n'utilise que les rangs.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import ClassVar

from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

from estran.interfaces.types import ResultatRecherche
from estran.modules.rag.normalisation import normaliser_texte, termes
from estran.modules.rag.stockage import BaseRag

CANDIDATS_FTS = 300
VOISINS_PAR_TERME = 20

_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS texte_fts USING fts5(
    portion_id UNINDEXED, texte, tokenize = 'trigram'
);
CREATE TABLE IF NOT EXISTS texte_terme (
    terme TEXT NOT NULL,
    portion_id TEXT NOT NULL,
    PRIMARY KEY (terme, portion_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS texte_terme_portion ON texte_terme (portion_id);
"""


def _expression_fts(liste: list[str]) -> str:
    """Expression MATCH : chaque terme entre guillemets (aucune syntaxe FTS5 injectée)."""
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in liste)


class IndexTexteSQLite:
    """Implémentation par défaut du contrat ``IndexTexte``."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"IndexTexte": "0.1.0"}

    def __init__(self, base: BaseRag | Path | str) -> None:
        self.base = base if isinstance(base, BaseRag) else BaseRag(base)
        self.base.script(_SCHEMA)
        self._vocabulaire: list[str] | None = None

    # Écriture

    def _supprimer(self, c: sqlite3.Connection, portion_id: str) -> None:
        c.execute("DELETE FROM texte_fts WHERE portion_id = ?", (portion_id,))
        c.execute("DELETE FROM texte_terme WHERE portion_id = ?", (portion_id,))

    def inserer_sync(self, portion_id: str, texte: str) -> None:
        with self.base.transaction() as c:
            self._supprimer(c, portion_id)
            c.execute(
                "INSERT INTO texte_fts (portion_id, texte) VALUES (?, ?)",
                (portion_id, normaliser_texte(texte)),
            )
            c.executemany(
                "INSERT OR IGNORE INTO texte_terme (terme, portion_id) VALUES (?, ?)",
                [(t, portion_id) for t in set(termes(texte))],
            )
        self._vocabulaire = None

    def supprimer_sync(self, portion_id: str) -> None:
        with self.base.transaction() as c:
            self._supprimer(c, portion_id)
        self._vocabulaire = None

    async def inserer(self, portion_id: str, texte: str) -> None:
        await self.base.en_fond(lambda: self.inserer_sync(portion_id, texte))

    async def supprimer(self, portion_id: str) -> None:
        await self.base.en_fond(lambda: self.supprimer_sync(portion_id))

    # Recherche

    def vocabulaire(self) -> list[str]:
        if self._vocabulaire is None:
            lignes = self.base.lire(
                lambda c: c.execute("SELECT DISTINCT terme FROM texte_terme").fetchall()
            )
            self._vocabulaire = [ligne[0] for ligne in lignes]
        return self._vocabulaire

    def _portions_des_termes(
        self, marques: list[str], source: str | None = None
    ) -> list[tuple[str, str]]:
        def requete(c: sqlite3.Connection) -> list[tuple[str, str]]:
            place = ",".join("?" * len(marques))
            if source is not None:
                return c.execute(
                    "SELECT t.terme, t.portion_id FROM texte_terme t "
                    f"JOIN rag_portion p ON p.id = t.portion_id "
                    f"WHERE t.terme IN ({place}) AND p.source = ?",
                    [*marques, source],
                ).fetchall()
            return c.execute(
                f"SELECT terme, portion_id FROM texte_terme WHERE terme IN ({place})",
                marques,
            ).fetchall()

        return self.base.lire(requete)

    def chercher_sync(
        self,
        requete: str,
        k: int,
        tolerance: int = 2,
        *,
        source: str | None = None,
    ) -> list[ResultatRecherche]:
        liste = list(dict.fromkeys(termes(requete)))
        if not liste or k <= 0:
            return []
        scores: dict[str, float] = {}

        # Passe 1 : trigrammes, classés par bm25 ; sert aussi de départage.
        expr = _expression_fts(liste)
        if source is not None:
            lignes = self.base.lire(
                lambda c: c.execute(
                    "SELECT f.portion_id FROM texte_fts f "
                    "JOIN rag_portion p ON p.id = f.portion_id "
                    "WHERE texte_fts MATCH ? AND p.source = ? "
                    "ORDER BY bm25(texte_fts) LIMIT ?",
                    (expr, source, CANDIDATS_FTS),
                ).fetchall()
            )
        else:
            lignes = self.base.lire(
                lambda c: c.execute(
                    "SELECT portion_id FROM texte_fts WHERE texte_fts MATCH ? "
                    "ORDER BY bm25(texte_fts) LIMIT ?",
                    (expr, CANDIDATS_FTS),
                ).fetchall()
            )
        for rang, (portion_id,) in enumerate(lignes):
            scores[portion_id] = 0.5 * (1 - rang / CANDIDATS_FTS)

        # Passe 2 : qualité de correspondance par terme, exacte ou approchée.
        meilleures: dict[str, dict[str, float]] = {}
        vocabulaire = self.vocabulaire() if tolerance > 0 else []
        for terme in liste:
            approches: dict[str, float] = {terme: 1.0}
            permis = min(tolerance, 1 if len(terme) < 6 else tolerance)
            if permis > 0 and vocabulaire:
                for voisin, distance, _ in process.extract(
                    terme,
                    vocabulaire,
                    scorer=Levenshtein.distance,
                    score_cutoff=permis,
                    limit=VOISINS_PAR_TERME,
                ):
                    qualite = 1.0 - distance / (permis + 1)
                    approches[voisin] = max(approches.get(voisin, 0.0), qualite)
            trouves = self._portions_des_termes(list(approches), source=source)
            par_portion = meilleures.setdefault(terme, {})
            for voisin, portion_id in trouves:
                par_portion[portion_id] = max(par_portion.get(portion_id, 0.0), approches[voisin])
        for par_portion in meilleures.values():
            for portion_id, qualite in par_portion.items():
                scores[portion_id] = scores.get(portion_id, 0.0) + qualite

        classes = sorted(scores.items(), key=lambda e: (-e[1], e[0]))[:k]
        return [ResultatRecherche(portion_id=p, score=round(s, 6)) for p, s in classes]

    async def chercher(
        self,
        requete: str,
        k: int,
        tolerance: int = 2,
        *,
        source: str | None = None,
    ) -> list[ResultatRecherche]:
        return await self.base.en_fond(
            lambda: self.chercher_sync(requete, k, tolerance, source=source)
        )

    def nombre_portions(self) -> int:
        return int(
            self.base.lire(lambda c: c.execute("SELECT count(*) FROM texte_fts").fetchone()[0])
        )

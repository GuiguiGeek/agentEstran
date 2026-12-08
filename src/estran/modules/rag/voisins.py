"""Voisins sémantiques des hashtags (EF-RAG-06, spécifications techniques 7.2).

La recherche par hashtags procède par correspondance exacte, puis par voisins sémantiques :
« #maree » doit retrouver une portion étiquetée « #coefficient » ou « #ocean ». Chaque hashtag
du vocabulaire est vectorisé une fois (table ``hashtag_vecteur``, une ligne par hashtag et par
modèle) ; à la recherche, les hashtags candidats de la requête sont vectorisés et comparés à
tout le vocabulaire par produit scalaire (vecteurs normés : cosinus).

Le vocabulaire des hashtags reste petit (quelques milliers à dizaines de milliers de termes) :
une matrice en mémoire et un produit matriciel numpy suffisent, sans index dédié. La matrice
est rechargée quand le vocabulaire change.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from estran.interfaces.rag import Embedder
from estran.modules.rag.stockage import BaseRag

#: Similarité minimale d'un voisin (cosinus) ; au-dessous, le rapprochement est du bruit.
SEUIL = 0.85
VOISINS_PAR_HASHTAG = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hashtag_vecteur (
    hashtag TEXT NOT NULL,
    modele TEXT NOT NULL,
    vecteur BLOB NOT NULL,
    PRIMARY KEY (hashtag, modele)
) WITHOUT ROWID;
"""


def _texte(hashtag: str) -> str:
    """Forme lisible donnée au modèle : « agent-autonome » → « agent autonome »."""
    return hashtag.replace("-", " ")


class VoisinsHashtags:
    """Vecteurs des hashtags et recherche de leurs voisins sémantiques."""

    def __init__(self, base: BaseRag | Path | str, embedder: Embedder) -> None:
        self.base = base if isinstance(base, BaseRag) else BaseRag(base)
        self.embedder = embedder
        self.base.script(_SCHEMA)
        self._matrice: np.ndarray | None = None
        self._noms: list[str] = []

    @property
    def modele(self) -> str:
        return self.embedder.identifiant_modele

    def connus(self) -> set[str]:
        lignes = self.base.lire(
            lambda c: c.execute(
                "SELECT hashtag FROM hashtag_vecteur WHERE modele = ?", (self.modele,)
            ).fetchall()
        )
        return {ligne[0] for ligne in lignes}

    async def mettre_a_jour(self, hashtags: Sequence[str]) -> int:
        """Vectorise les hashtags encore inconnus ; rend leur nombre."""
        nouveaux = sorted(set(hashtags) - self.connus())
        if not nouveaux:
            return 0
        vecteurs = await self.embedder.vectoriser([_texte(h) for h in nouveaux], requete=True)
        lignes = [
            (h, self.modele, np.asarray(v, dtype=np.float32).tobytes())
            for h, v in zip(nouveaux, vecteurs, strict=True)
        ]

        def ecrire() -> None:
            with self.base.transaction() as c:
                c.executemany(
                    "INSERT OR REPLACE INTO hashtag_vecteur (hashtag, modele, vecteur) "
                    "VALUES (?, ?, ?)",
                    lignes,
                )

        await self.base.en_fond(ecrire)
        self._matrice = None
        return len(nouveaux)

    def oublier_absents(self) -> None:
        """Retire les hashtags qui ne sont plus portés par aucune portion."""
        with self.base.transaction() as c:
            c.execute(
                "DELETE FROM hashtag_vecteur WHERE hashtag NOT IN "
                "(SELECT DISTINCT hashtag FROM hashtag_portion)"
            )
        self._matrice = None

    def _charger(self) -> tuple[np.ndarray, list[str]]:
        if self._matrice is None:
            lignes = self.base.lire(
                lambda c: c.execute(
                    "SELECT hashtag, vecteur FROM hashtag_vecteur WHERE modele = ? "
                    "ORDER BY hashtag",
                    (self.modele,),
                ).fetchall()
            )
            self._noms = [h for h, _ in lignes]
            self._matrice = (
                np.stack([np.frombuffer(v, dtype=np.float32) for _, v in lignes])
                if lignes
                else np.zeros((0, self.embedder.dimension), dtype=np.float32)
            )
        return self._matrice, self._noms

    def voisins_de_vecteurs(
        self,
        hashtags: Sequence[str],
        vecteurs: Sequence[Sequence[float]],
        seuil: float = SEUIL,
        nombre: int = VOISINS_PAR_HASHTAG,
    ) -> dict[str, float]:
        """Voisins (et similarité) des hashtags donnés avec leurs vecteurs ; exclut ceux-ci."""
        matrice, noms = self._charger()
        if not len(noms) or not vecteurs:
            return {}
        requetes = np.asarray(vecteurs, dtype=np.float32)
        similarites = requetes @ matrice.T
        voisins: dict[str, float] = {}
        exclus = set(hashtags)
        for ligne in similarites:
            meilleurs = np.argsort(-ligne)[: nombre + len(exclus)]
            retenus = 0
            for indice in meilleurs:
                nom, valeur = noms[int(indice)], float(ligne[int(indice)])
                if valeur < seuil or retenus >= nombre:
                    break
                if nom in exclus:
                    continue
                voisins[nom] = max(voisins.get(nom, 0.0), round(valeur, 6))
                retenus += 1
        return voisins

    async def voisins(
        self, hashtags: Sequence[str], seuil: float = SEUIL, nombre: int = VOISINS_PAR_HASHTAG
    ) -> dict[str, float]:
        if not hashtags:
            return {}
        vecteurs = await self.embedder.vectoriser([_texte(h) for h in hashtags], requete=True)
        return self.voisins_de_vecteurs(hashtags, vecteurs, seuil, nombre)


def fusionner_cibles(
    exactes: Sequence[str], voisins: Mapping[str, float], poids_voisin: float = 0.8
) -> dict[str, float]:
    """Poids de chaque hashtag cherché : 1 pour un hashtag de la requête, moins pour un voisin."""
    cibles = {h: 1.0 for h in exactes}
    for nom, similarite in voisins.items():
        cibles[nom] = max(cibles.get(nom, 0.0), poids_voisin * similarite)
    return cibles

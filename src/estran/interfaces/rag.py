"""Contrats du pipeline RAG à trois niveaux (EF-RAG)."""

from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import Portion, ResultatRecherche


@runtime_checkable
@contrat("Decoupeur", "0.2.0")
class Decoupeur(Protocol):
    """Découper un document selon sa structure (EF-RAG-04).

    0.2.0 : ``source`` et ``chemin`` (facultatifs) servent à calculer des identifiants de
    portion stables ; chaque portion porte l'empreinte SHA-256 de son texte.
    """

    def decouper(
        self, document: str, type_document: str, source: str = "", chemin: str = ""
    ) -> list[Portion]: ...


@runtime_checkable
@contrat("Embedder", "0.2.0")
class Embedder(Protocol):
    """Vectoriser des textes, sur CPU par défaut (EF-RAG-05).

    0.2.0 : ``requete`` distingue une requête d'un document, car certains modèles (e5)
    attendent un préfixe différent pour chacun.
    """

    async def vectoriser(
        self, textes: Sequence[str], requete: bool = False
    ) -> list[list[float]]: ...

    @property
    def dimension(self) -> int: ...

    @property
    def identifiant_modele(self) -> str: ...


@runtime_checkable
@contrat("IndexVectoriel", "0.1.0")
class IndexVectoriel(Protocol):
    """Recherche sémantique (EF-RAG-05). Isole sqlite-vec, encore en 0.1.x (risque R-02)."""

    async def inserer(self, portion_id: str, vecteur: Sequence[float]) -> None: ...

    async def supprimer(self, portion_id: str) -> None: ...

    async def chercher(
        self, vecteur: Sequence[float], k: int, filtres: dict[str, Any] | None = None
    ) -> list[ResultatRecherche]: ...


@runtime_checkable
@contrat("IndexTexte", "0.1.0")
class IndexTexte(Protocol):
    """Recherche plein texte floue, utile pour les noms propres (EF-RAG-07)."""

    async def inserer(self, portion_id: str, texte: str) -> None: ...

    async def supprimer(self, portion_id: str) -> None: ...

    async def chercher(
        self, requete: str, k: int, tolerance: int = 2
    ) -> list[ResultatRecherche]: ...


@runtime_checkable
@contrat("Etiqueteur", "0.1.0")
class Etiqueteur(Protocol):
    """Attribuer des hashtags à chaque portion (EF-RAG-06)."""

    async def etiqueter(self, portions: Sequence[Portion]) -> list[list[str]]: ...

    def normaliser(self, hashtag: str) -> str: ...


@runtime_checkable
@contrat("Fusion", "0.1.0")
class Fusion(Protocol):
    """Combiner les listes classées des trois niveaux (EF-RAG-08)."""

    def fusionner(
        self, listes: dict[str, Sequence[ResultatRecherche]], poids: dict[str, float]
    ) -> list[ResultatRecherche]: ...


@runtime_checkable
@contrat("Connecteur", "0.1.0")
class Connecteur(Protocol):
    """Lire une source RAG : dossier, dépôt Git, site web, e-mail (EF-RAG-01 à 03)."""

    def lister(self) -> AsyncIterator[str]: ...

    async def lire(self, chemin: str) -> bytes: ...

    def detecter_changements(self) -> AsyncIterator[tuple[str, str]]:
        """Produit des couples (chemin, nature) : cree, modifie ou supprime."""
        ...

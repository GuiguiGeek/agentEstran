"""Contrats liés aux modèles de langage : appel, routage, validation, compaction, curation."""

from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import (
    Carte,
    DecisionRoutage,
    ElementCuration,
    MessageModele,
    ReponseModele,
    Verdict,
)


@runtime_checkable
@contrat("FournisseurModele", "0.1.0")
class FournisseurModele(Protocol):
    """Appeler un LLM (EF-ROUT-04, EF-BUD-02, EF-MOD-03)."""

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele: ...

    def generer_en_flux(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]: ...

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int: ...

    def capacites(self) -> set[str]: ...

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float: ...


@runtime_checkable
@contrat("Routeur", "0.1.0")
class Routeur(Protocol):
    """Choisir le niveau et le modèle d'une carte (EF-ROUT)."""

    async def classer(self, carte: Carte) -> DecisionRoutage: ...

    async def escalader(self, carte: Carte, resume_echec: str) -> DecisionRoutage | None: ...


@runtime_checkable
@contrat("Validateur", "0.1.0")
class Validateur(Protocol):
    """Juger si une carte est terminée, avec un modèle distinct de l'exécutant (EF-KAN-06)."""

    async def valider(self, carte: Carte, resultat: str) -> Verdict: ...


@runtime_checkable
@contrat("Compacteur", "0.1.0")
class Compacteur(Protocol):
    """Réduire le contexte quand il dépasse le seuil (EF-CMP)."""

    async def micro_compacter(self, contexte: Sequence[MessageModele]) -> list[MessageModele]: ...

    async def compacter(
        self, contexte: Sequence[MessageModele], regles: dict[str, Any]
    ) -> tuple[list[MessageModele], list[str]]:
        """Renvoie le nouveau contexte et les références des éléments archivés."""
        ...


@runtime_checkable
@contrat("Curateur", "0.2.0")
class Curateur(Protocol):
    """Ranger le delta d'une boucle en fin de cycle (EF-CUR, ADR 0016).

    0.2.0 : reçoit les entrées existantes les plus proches (``voisins`` : ``id``, ``type``,
    ``contenu``) pour signaler doublons et contradictions, et rend des éléments typés.
    """

    async def proposer(
        self, delta: dict[str, Any], voisins: Sequence[dict[str, Any]] = ()
    ) -> list[ElementCuration]:
        """Propose des écritures : destination, contenu, confiance, justification."""
        ...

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
    ResultatCompaction,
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
@contrat("Routeur", "0.2.0")
class Routeur(Protocol):
    """Choisir le niveau et le modèle d'une carte (EF-ROUT).

    0.2.0 : appelé pour toute carte, même déjà classée (le niveau de la carte prime alors,
    mais un modèle forcé s'applique) ; ``DecisionRoutage`` porte ``decideur`` et ``cout``.
    """

    async def classer(self, carte: Carte) -> DecisionRoutage: ...

    async def escalader(self, carte: Carte, resume_echec: str) -> DecisionRoutage | None: ...


@runtime_checkable
@contrat("Validateur", "0.1.0")
class Validateur(Protocol):
    """Juger si une carte est terminée, avec un modèle distinct de l'exécutant (EF-KAN-06)."""

    async def valider(self, carte: Carte, resultat: str) -> Verdict: ...


@runtime_checkable
@contrat("Compacteur", "0.2.0")
class Compacteur(Protocol):
    """Réduire la partie variable du contexte quand il dépasse le seuil (EF-CMP, ADR 0017).

    Le compacteur ne reçoit jamais le préfixe stable (consignes, outils, bloc projet, bloc
    carte) : il le garde intact pour le cache de prompt (EF-CMP-07). ``regles`` porte les
    paramètres de conservation (``tours_recents``, ``thinkings_conserves``…) et le contexte
    d'archivage (``projet``, ``carte``, ``boucle``).

    0.2.0 : les deux opérations rendent un :class:`ResultatCompaction` (messages, références
    d'archive, modèle utilisé) ; ``micro_compacter`` reçoit aussi les règles.
    """

    async def micro_compacter(
        self, contexte: Sequence[MessageModele], regles: dict[str, Any]
    ) -> ResultatCompaction:
        """Sans modèle : résultats d'outils anciens et volumineux remplacés (EF-CMP-03)."""
        ...

    async def compacter(
        self, contexte: Sequence[MessageModele], regles: dict[str, Any]
    ) -> ResultatCompaction:
        """Par le modèle du rôle « compaction » (EF-CMP-04 à 06)."""
        ...


@runtime_checkable
@contrat("Curateur", "0.3.0")
class Curateur(Protocol):
    """Ranger le delta d'une boucle en fin de cycle (EF-CUR, ADR 0016).

    0.2.0 : reçoit les entrées existantes les plus proches (``voisins`` : ``id``, ``type``,
    ``contenu``) pour signaler doublons et contradictions, et rend des éléments typés.
    0.3.0 (compatible) : le delta porte ``paroles_proprietaire`` ; chaque souvenir cite dans
    ``preuves`` des extraits mot pour mot de ces paroles, vérifiés par la curation (ADR 0095).
    """

    async def proposer(
        self, delta: dict[str, Any], voisins: Sequence[dict[str, Any]] = ()
    ) -> list[ElementCuration]:
        """Propose des écritures : destination, contenu, confiance, justification."""
        ...

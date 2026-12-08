"""Contrats des outils, du bac à sable et de la politique d'approbation."""

from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import Evaluation


@runtime_checkable
@contrat("Outil", "0.1.0")
class Outil(Protocol):
    """Action appelable par le modèle (EF-OUT).

    ``decrire`` rend ``nom``, ``description``, ``parametres`` (schéma JSON), ``categories``
    (catégories d'action de ses effets, EF-OUT-01) et ``plateformes``. Un outil sans
    catégorie déclarée est traité comme à risque.
    """

    def decrire(self) -> dict[str, Any]:
        """Schéma des paramètres, niveau de risque et plateformes prises en charge."""
        ...

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any: ...


@runtime_checkable
@contrat("BacASable", "0.1.0")
class BacASable(Protocol):
    """Exécuter du code isolé, avec limites (EF-OUT-05, ET-SBX)."""

    async def preparer(self, limites: dict[str, Any]) -> str: ...

    async def executer(self, id_bac: str, commande: list[str]) -> dict[str, Any]: ...

    async def recuperer(self, id_bac: str, chemin: str) -> bytes: ...

    async def detruire(self, id_bac: str) -> None: ...


@runtime_checkable
@contrat("PolitiqueApprobation", "0.2.0")
class PolitiqueApprobation(Protocol):
    """Autoriser, interdire ou soumettre une action à l'humain (EF-HUM-01 à 03).

    ``action`` : ``outil``, ``parametres``, ``categories`` (et ``risque``, ancienne forme
    d'une seule catégorie). ``contexte`` : ``agent``, ``projet``, ``carte``, ``titre``,
    ``consigne`` (la demande d'origine, pour le contrôleur indépendant).

    0.2.0 : rend une :class:`Evaluation` (décision et raison) au lieu de la seule décision.
    """

    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Evaluation: ...

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        """Outil autorisé pour cet agent et ce projet (EF-OUT-02) ; un outil non permis
        n'est pas présenté au modèle."""
        ...

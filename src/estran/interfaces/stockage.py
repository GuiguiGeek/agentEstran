"""Contrats de stockage métier : mémoire, bible et kanban."""

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import Carte, EtatCarte


@runtime_checkable
@contrat("Memoire", "0.1.0")
class Memoire(Protocol):
    """Stocker et retrouver les souvenirs (EF-MEM)."""

    async def ecrire(self, etage: str, contenu: str, meta: dict[str, Any]) -> str: ...

    async def lire(self, id_souvenir: str) -> dict[str, Any] | None: ...

    async def chercher(
        self, requete: str, etage: str | None = None, k: int = 10
    ) -> list[dict[str, Any]]: ...

    async def fusionner(self, ids: Sequence[str]) -> str: ...

    async def marquer_conflit(self, id_souvenir: str, motif: str) -> None: ...

    async def exporter(self) -> list[dict[str, Any]]: ...


@runtime_checkable
@contrat("Bible", "0.1.0")
class Bible(Protocol):
    """Registre des décisions et actions d'un projet (EF-BIB)."""

    async def ajouter(self, projet: str, decision: dict[str, Any]) -> str: ...

    async def remplacer(self, id_decision: str, nouvelle: dict[str, Any]) -> str: ...

    async def annoter(self, id_decision: str, note: str) -> None: ...

    async def chercher(self, projet: str, requete: str) -> list[dict[str, Any]]: ...

    async def exporter_markdown(self, projet: str) -> str: ...


@runtime_checkable
@contrat("Kanban", "0.1.0")
class Kanban(Protocol):
    """Cartes et états, avec machine d'états contrôlée (EF-KAN, EF-COO-01)."""

    async def creer(self, carte: Carte) -> str: ...

    async def transitionner(self, id_carte: str, vers: EtatCarte) -> Carte: ...

    async def verrouiller(self, id_carte: str, agent: str, bail_s: int) -> bool: ...

    async def lister(
        self, projet: str | None = None, etat: EtatCarte | None = None
    ) -> list[Carte]: ...

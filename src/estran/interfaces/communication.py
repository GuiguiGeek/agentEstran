"""Contrats de communication : canaux humains, bus inter-agents et télémétrie."""

from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import DemandeApprobation, Evenement, MessageEntrant


@runtime_checkable
@contrat("Canal", "0.2.0")
class Canal(Protocol):
    """Parler au propriétaire : Telegram, e-mail (EF-HUM-06, EF-ALR-03).

    0.2.0 : la demande d'approbation ne bloque plus. Elle est envoyée (avec des boutons
    quand le canal en a) et la réponse revient plus tard par :meth:`recevoir`, comme les
    commandes. L'agent passe à une autre carte en attendant (EF-HUM-05).
    """

    @property
    def nom(self) -> str: ...

    async def envoyer(self, texte: str) -> None:
        """Notification au propriétaire ; lève une erreur si le canal est injoignable."""
        ...

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        """Présente la demande (EF-HUM-04) avec les choix Approuver, Refuser, Modifier."""
        ...

    def recevoir(self) -> AsyncIterator[MessageEntrant]:
        """Messages des seuls expéditeurs autorisés (EF-HUM-10), sans fin."""
        ...


@runtime_checkable
@contrat("BusMessages", "0.1.0")
class BusMessages(Protocol):
    """Échanges entre agents : forum et canaux directs (EF-FOR, EF-DIR, ET-BUS)."""

    async def publier(self, message: dict[str, Any]) -> str: ...

    async def abonner(
        self, canaux: Sequence[str], rappel: Callable[[dict[str, Any]], Any]
    ) -> None: ...

    async def requete(self, message: dict[str, Any], delai_s: float) -> dict[str, Any]: ...

    async def accuser(self, id_message: str) -> None: ...

    def relire(self, depuis: str | None = None) -> AsyncIterator[dict[str, Any]]: ...


@runtime_checkable
@contrat("PuitsEvenements", "0.2.0")
class PuitsEvenements(Protocol):
    """Recevoir la télémétrie : SQLite local, OTLP en option (EF-MON)."""

    def recevoir(self, evenement: Evenement) -> None:
        """Ne bloque jamais : file bornée, échantillonnage si pleine (ET-OBS-02)."""
        ...

    async def vider(self) -> None:
        """Écrit tout ce qui est en file avant de rendre la main."""
        ...

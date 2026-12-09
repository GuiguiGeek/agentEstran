"""Contrats de communication : canaux humains, bus inter-agents et télémétrie."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import DemandeApprobation, Evenement, MessageBus, MessageEntrant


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
@contrat("BusMessages", "0.2.0")
class BusMessages(Protocol):
    """Échanges entre agents : forum et canaux directs (EF-FOR, EF-DIR, ET-BUS).

    Une instance parle au nom d'une seule identité (un agent ou le propriétaire), fixée à
    sa construction : l'auteur d'un message est celui de l'instance, jamais celui que le
    message déclare (spécifications techniques 8.1).

    0.2.0 : messages typés (:class:`MessageBus`) ; ``abonner`` règle les abonnements de
    l'identité (salons et mots-clés, filtrés côté bus, ET-BUS-03) au lieu d'un rappel ;
    ``recevoir`` remplace le rappel par un flux sans fin, comme :class:`Canal`.
    """

    @property
    def identite(self) -> str: ...

    async def publier(self, message: MessageBus) -> MessageBus:
        """Écrit le message avant toute distribution (ET-BUS-01) et le rend complété
        (``id``, ``fil``, ``rang``, ``auteur``, ``cree_le``).

        Lève ``ErreurQuota`` (quota horaire, taille, ping-pong : ET-BUS-04) et
        ``ErreurPermanente`` (destinataire inconnu, canal dont l'identité n'est pas membre).
        """
        ...

    async def abonner(self, salons: Sequence[str], mots_cles: Sequence[str] = ()) -> None:
        """Remplace les abonnements de l'identité (EF-FOR-03)."""
        ...

    async def requete(self, message: MessageBus, delai_s: float) -> MessageBus | None:
        """Publie une requête et attend la réponse corrélée, ``None`` après ``delai_s``
        (EF-DIR-02)."""
        ...

    async def accuser(self, id_message: str) -> None:
        """Le message et tous ceux qui le précèdent sont traités : ils ne seront plus
        redistribués (livraison « au moins une fois », ET-BUS-02)."""
        ...

    def relire(self, depuis: str | None = None) -> AsyncIterator[MessageBus]:
        """Messages destinés à l'identité après ``depuis`` (un id), ou après son dernier
        accusé ; s'arrête au dernier message présent."""
        ...

    def recevoir(self) -> AsyncIterator[MessageBus]:
        """Comme :meth:`relire`, puis attend les nouveaux messages, sans fin."""
        ...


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

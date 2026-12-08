"""Contrats de stockage métier : mémoire, bible et kanban."""

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import Acteur, Carte, EtatCarte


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
@contrat("Kanban", "0.2.0")
class Kanban(Protocol):
    """Cartes et états, avec machine d'états contrôlée (EF-KAN, EF-COO-01, ET-BUS-07).

    Toute écriture est une mise à jour conditionnelle : une carte modifiée entre-temps ou
    verrouillée par un autre agent lève ``ConflitConcurrent``. Une transition hors de la
    machine d'états lève ``TransitionInterdite``. Un agent n'agit que sur une carte dont il
    tient le verrou ; le propriétaire agit sur toute carte.
    """

    async def creer(self, carte: Carte) -> str:
        """Crée la carte « À faire » (avec ses dépendances) et renvoie son identifiant."""
        ...

    async def lire(self, id_carte: str) -> Carte: ...

    async def lister(self, projet: str | None = None, etat: EtatCarte | None = None) -> list[Carte]:
        """Cartes triées par priorité, rang puis ancienneté."""
        ...

    async def modifier(
        self,
        id_carte: str,
        champs: dict[str, Any],
        *,
        acteur: Acteur = Acteur.PROPRIETAIRE,
        agent: str | None = None,
    ) -> Carte: ...

    async def reordonner(self, ids_cartes: Sequence[str]) -> None:
        """Range les cartes dans l'ordre donné, à priorité égale (EF-KAN-05)."""
        ...

    async def ajouter_dependance(self, id_carte: str, id_requise: str) -> None:
        """``id_carte`` ne démarrera qu'après ``id_requise`` ; refuse un cycle."""
        ...

    async def retirer_dependance(self, id_carte: str, id_requise: str) -> None: ...

    async def transitionner(
        self,
        id_carte: str,
        vers: EtatCarte,
        *,
        acteur: Acteur = Acteur.PROPRIETAIRE,
        agent: str | None = None,
        motif: str | None = None,
    ) -> Carte: ...

    async def prendre_prochaine(
        self, agent: str, bail_s: int, projet: str | None = None
    ) -> Carte | None:
        """Verrouille et démarre la carte éligible la plus prioritaire, ou n'en prend aucune.

        Une carte « En cours » ou « En validation » dont le bail a expiré est reprise en
        premier (reprise après panne) ; sinon une carte « À faire » dont toutes les
        dépendances sont terminées passe « En cours ».
        """
        ...

    async def conclure_validation(
        self, id_carte: str, agent: str, valide: bool, motif: str = ""
    ) -> Carte:
        """Seule voie vers « Terminé » (EF-KAN-06). Un échec escalade au niveau supérieur,
        ou bloque la carte quand les escalades sont épuisées (EF-ROUT-05, 06)."""
        ...

    async def verrouiller(self, id_carte: str, agent: str, bail_s: int) -> bool:
        """Prend ou renouvelle le bail ; faux si un autre agent tient un bail valide."""
        ...

    async def liberer(self, id_carte: str, agent: str) -> None: ...

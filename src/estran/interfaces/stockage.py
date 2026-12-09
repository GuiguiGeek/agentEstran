"""Contrats de stockage métier : mémoire, bible et kanban."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import (
    Acteur,
    ActionJournal,
    Carte,
    Consommation,
    Declenchement,
    DemandeApprobation,
    EntreePlanification,
    EtatCarte,
    EtatDeclencheur,
    PointReprise,
    Recu,
    ReponseApprobation,
    StatutAction,
    StatutBoucle,
    StatutEntree,
)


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


@runtime_checkable
@contrat("JournalBoucle", "0.1.0")
class JournalBoucle(Protocol):
    """Boucles, tours, points de reprise et journal d'actions d'un agent (ET-BCL-01, QUA-01).

    Tout ce qu'il faut pour reprendre une boucle exactement où un crash l'a laissée, sans
    refaire une action déjà faite. Le contenu volumineux (contexte, messages, résultats) vit
    hors de la base, adressé par contenu (ET-DON-03).
    """

    async def ouvrir_boucle(self, id_carte: str, niveau: str | None) -> str:
        """Crée une boucle « en cours » pour la carte et renvoie son identifiant."""
        ...

    async def boucle_ouverte(self, id_carte: str) -> str | None:
        """La boucle encore « en cours » de cette carte (reprise après panne), s'il y en a."""
        ...

    async def ecrire_point(self, point: PointReprise) -> None:
        """Écrit un point de reprise ; le dernier écrit fait foi."""
        ...

    async def dernier_point(self, id_boucle: str) -> PointReprise | None: ...

    async def enregistrer_tour(
        self, id_boucle: str, rang: int, messages: list[dict[str, Any]],
        appels_outils: list[dict[str, Any]],
    ) -> None:  # fmt: skip
        """Archive les messages bruts d'un tour ; réécrire le même rang est sans effet."""
        ...

    async def prevoir_action(
        self, id_boucle: str, outil: str, parametres: dict[str, Any], cle: str
    ) -> ActionJournal:
        """Inscrit l'action « prévue » ; si la clé existe déjà, renvoie l'action connue."""
        ...

    async def marquer_action(
        self, id_action: str, statut: StatutAction, resultat: str | None = None
    ) -> ActionJournal:
        """Fait avancer l'action ; un statut final (faite, échouée) ne change plus."""
        ...

    async def actions(
        self, id_boucle: str, statuts: Sequence[StatutAction] | None = None
    ) -> list[ActionJournal]: ...

    async def lire_resultat(self, id_action: str) -> str | None:
        """Résultat archivé d'une action faite ou échouée."""
        ...

    async def declarer_inconnues(self, id_boucle: str) -> list[ActionJournal]:
        """Au redémarrage : les actions « en cours » deviennent « inconnues » (ET-BCL-01)."""
        ...

    async def cloturer_boucle(self, id_boucle: str, statut: StatutBoucle, recu: Recu) -> None:
        """Ferme la boucle avec son statut, ses totaux et son reçu archivé."""
        ...

    async def lire_recu(self, id_boucle: str) -> Recu | None: ...


@runtime_checkable
@contrat("RegistreApprobations", "0.1.0")
class RegistreApprobations(Protocol):
    """Demandes d'approbation de tous les agents et leur journal chaîné (EF-HUM-04, 05,
    ET-SEC-09).

    Partagé par les agents (qui créent les demandes) et le superviseur (qui reçoit les
    réponses des canaux et fait expirer les demandes). Chaque création, réponse ou
    expiration ajoute une ligne au journal, chaînée par empreinte.
    """

    async def creer(self, demande: DemandeApprobation) -> DemandeApprobation:
        """Enregistre la demande ; une demande déjà ouverte pour la même boucle et la même
        clé est rendue telle quelle (reprise après crash)."""
        ...

    async def lire(self, id_demande: str) -> DemandeApprobation | None: ...

    async def derniere(self, boucle: str, cle: str) -> DemandeApprobation | None:
        """La demande la plus récente pour cette boucle et cette clé."""
        ...

    async def repondre(
        self,
        id_demande: str,
        reponse: ReponseApprobation,
        *,
        auteur: str,
        canal: str,
        commentaire: str = "",
    ) -> DemandeApprobation:
        """Enregistre la réponse ; lève ``ConflitConcurrent`` si la demande est déjà
        tranchée (deux réponses croisées : la première gagne)."""
        ...

    async def en_attente(self, agent: str | None = None) -> list[DemandeApprobation]: ...

    async def expirer(self, maintenant: datetime) -> list[DemandeApprobation]:
        """Passe « expirée » chaque demande échue et la rend (EF-HUM-05)."""
        ...

    async def verifier_journal(self) -> list[str]:
        """Anomalies de la chaîne d'empreintes ; vide si le journal est intact."""
        ...


@runtime_checkable
@contrat("RegistreConsommation", "0.1.0")
class RegistreConsommation(Protocol):
    """Coût et tokens consommés, pour les plafonds de budget (EF-BUD-01 à 03)."""

    async def enregistrer(self, consommation: Consommation) -> None: ...

    async def totaux(
        self,
        *,
        depuis: datetime | None = None,
        agent: str | None = None,
        projet: str | None = None,
        carte: str | None = None,
    ) -> tuple[float, int]:
        """Coût et tokens (entrée + sortie) cumulés selon les filtres donnés."""
        ...

    async def cout_moyen_carte(self, agent: str, dernieres: int = 20) -> float | None:
        """Coût moyen des dernières cartes de l'agent ; ``None`` sans historique."""
        ...

    async def marquer_alerte(self, cle: str) -> bool:
        """Vrai la première fois pour cette clé : une alerte n'est envoyée qu'une fois."""
        ...


@runtime_checkable
@contrat("RegistrePlanification", "0.1.0")
class RegistrePlanification(Protocol):
    """File d'entrée, réservations et état des déclencheurs (EF-PLA-01, 02 ; ADR 0025).

    Le superviseur, seul planificateur de la machine, écrit l'état et les réservations ;
    tout processus (API locale, CLI, centre de contrôle) peut déposer une entrée.
    """

    async def deposer(self, entree: EntreePlanification) -> EntreePlanification:
        """Ajoute l'entrée à la file, à l'état « attente », et la renvoie avec son id."""
        ...

    async def entrees_en_attente(self, limite: int = 100) -> list[EntreePlanification]:
        """Entrées à traiter, des plus anciennes aux plus récentes."""
        ...

    async def clore_entree(
        self, id_entree: str, statut: StatutEntree, *, motif: str | None = None,
        carte: str | None = None,
    ) -> None: ...  # fmt: skip

    async def lire_etat(self, nom: str) -> EtatDeclencheur | None: ...

    async def ecrire_etat(self, etat: EtatDeclencheur) -> None: ...

    async def reserver(self, declencheur: str, cle: str, agent: str, source: str) -> Declenchement:
        """Réserve le déclenchement ``(declencheur, cle)`` ; renvoie la réservation existante
        si la clé a déjà servi (reprise après un crash : jamais deux cartes)."""
        ...

    async def confirmer(self, id_declenchement: str, carte: str) -> None:
        """Note la carte créée pour ce déclenchement."""
        ...

    async def declenchements(
        self, declencheur: str, *, depuis: datetime | None = None, limite: int = 100
    ) -> list[Declenchement]:
        """Déclenchements du plus récent au plus ancien."""
        ...

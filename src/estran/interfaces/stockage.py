"""Contrats de stockage métier : mémoire, bible, curation, compétences et kanban."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from estran.interfaces.base import contrat
from estran.interfaces.types import (
    Acteur,
    ActionJournal,
    Alerte,
    Carte,
    Competence,
    Consommation,
    Declenchement,
    DemandeApprobation,
    DemandeValidation,
    EcritureCuration,
    EntreeBible,
    EntreePlanification,
    Epopee,
    EtageMemoire,
    EtatCarte,
    EtatDeclencheur,
    NatureEntreeBible,
    NatureSouvenir,
    PointReprise,
    Recu,
    ReponseApprobation,
    SessionProactive,
    Souvenir,
    SouvenirTrouve,
    StatutAction,
    StatutBoucle,
    StatutCompetence,
    StatutEntree,
    StatutEntreeBible,
    StatutSessionProactive,
    StatutSouvenir,
    StatutValidation,
)


@runtime_checkable
@contrat("Memoire", "0.3.0")
class Memoire(Protocol):
    """Stocker et retrouver les souvenirs d'un agent (EF-MEM, ADR 0016).

    Une instance sert un seul agent : la mémoire d'un agent n'est pas lisible par un autre
    (EF-MEM-08). Rien n'est réécrit en place sans trace : une fusion ou un remplacement
    garde l'ancienne entrée avec son statut et un lien vers la nouvelle.
    """

    async def ecrire(self, souvenir: Souvenir) -> Souvenir:
        """Crée l'entrée (``id`` attribué) et la rend avec ses dates."""
        ...

    async def lire(self, id_souvenir: str) -> Souvenir | None: ...

    async def lister(
        self,
        etage: EtageMemoire | None = None,
        projet: str | None = None,
        statuts: Sequence[StatutSouvenir] | None = (StatutSouvenir.ACTIF,),
        limite: int = 1000,
        *,
        nature: NatureSouvenir | None = None,
    ) -> list[Souvenir]:
        """Entrées d'un étage, d'un projet, de statuts et d'une nature (0.3.0, ADR 0088)."""
        ...

    async def chercher(
        self,
        requete: str,
        etages: Sequence[EtageMemoire] | None = None,
        projet: str | None = None,
        k: int = 10,
        statuts: Sequence[StatutSouvenir] = (StatutSouvenir.ACTIF,),
    ) -> list[SouvenirTrouve]:
        """Plein texte flou et, si un embedder est branché, sens (EF-MEM-03).

        Avec ``projet``, l'étage projet est limité à ce projet ; transprojet et archive
        restent visibles.
        """
        ...

    async def modifier(self, id_souvenir: str, changements: dict[str, Any]) -> Souvenir:
        """Change ``contenu``, ``confiance``, ``statut``, ``nature`` ou ``remplace_par``.

        EF-MEM-07 ; ``nature`` depuis 0.3.0 (ADR 0088).
        """
        ...

    async def supprimer(self, id_souvenir: str) -> None: ...

    async def fusionner(self, ids: Sequence[str], contenu: str | None = None) -> Souvenir:
        """Fusionne des doublons en une entrée qui garde toutes les sources (EF-MEM-04)."""
        ...

    async def marquer_conflit(self, id_souvenir: str, motif: str) -> None:
        """Passe l'entrée « à valider » (EF-MEM-05)."""
        ...

    async def noter_usage(self, ids: Sequence[str]) -> None:
        """Compteur d'usage et date de dernier usage, qui règlent la décroissance (EF-MEM-06)."""
        ...

    async def exporter(self) -> list[Souvenir]: ...


@runtime_checkable
@contrat("Bible", "0.2.0")
class Bible(Protocol):
    """Registre des décisions et actions d'un projet (EF-BIB, ADR 0016). Rien n'est effacé."""

    async def ajouter(self, entree: EntreeBible) -> EntreeBible:
        """Ajoute une décision, une action ou une note ; une action déjà consignée (même clé
        d'idempotence) n'est pas dupliquée."""
        ...

    async def lire(self, id_entree: str) -> EntreeBible | None: ...

    async def remplacer(self, id_entree: str, nouvelle: EntreeBible) -> EntreeBible:
        """Ajoute ``nouvelle`` et marque l'ancienne « remplacée » avec un lien (EF-BIB-04)."""
        ...

    async def annoter(self, id_entree: str, note: str, auteur: str) -> EntreeBible:
        """Note du propriétaire sur une entrée ; la note est elle-même une entrée (EF-BIB-06)."""
        ...

    async def annuler(self, id_entree: str, motif: str, auteur: str) -> EntreeBible:
        """Marque l'entrée « annulée » et consigne l'annulation comme une note."""
        ...

    async def lister(
        self,
        projet: str,
        nature: NatureEntreeBible | None = None,
        statut: StatutEntreeBible | None = None,
        limite: int = 1000,
    ) -> list[EntreeBible]: ...

    async def chercher(
        self, projet: str, requete: str, actives_seulement: bool = True, k: int = 10
    ) -> list[EntreeBible]: ...

    async def exporter_markdown(self, projet: str) -> str:
        """Bible lisible par un humain (EF-BIB-05)."""
        ...


@runtime_checkable
@contrat("JournalCuration", "0.1.0")
class JournalCuration(Protocol):
    """File de validation humaine, deltas à recurer et trace des écritures (EF-CUR, ADR 0016)."""

    async def soumettre(self, demande: DemandeValidation) -> DemandeValidation: ...

    async def lire_demande(self, id_demande: str) -> DemandeValidation | None: ...

    async def demandes(
        self, statut: StatutValidation | None = StatutValidation.EN_ATTENTE, limite: int = 200
    ) -> list[DemandeValidation]: ...

    async def conclure(
        self, id_demande: str, statut: StatutValidation, reponse: str | None = None
    ) -> DemandeValidation: ...

    async def differer(self, delta: dict[str, Any], erreur: str) -> str:
        """Garde le delta d'une curation ratée pour une nouvelle tentative (EF-CUR-06)."""
        ...

    async def deltas_differes(self, limite: int = 20) -> list[tuple[str, dict[str, Any]]]: ...

    async def retirer_delta(self, id_delta: str) -> None: ...

    async def tracer(self, ecriture: EcritureCuration) -> EcritureCuration: ...

    async def ecritures(
        self, boucle: str | None = None, limite: int = 200
    ) -> list[EcritureCuration]: ...

    async def marquer_annulee(self, id_ecriture: str) -> EcritureCuration: ...


@runtime_checkable
@contrat("Competences", "0.1.0")
class Competences(Protocol):
    """Magasin des compétences d'une installation (EF-CMPT, ADR 0030).

    Partagé par les agents d'une machine : une compétence appartient à un agent (ou au
    propriétaire) et n'est visible que de lui, sauf si elle est partagée (EF-CMPT-04). Le
    magasin ne contient que des compétences approuvées : les propositions du curateur
    attendent dans la file de validation de l'agent (EF-CMPT-03). Rien n'est effacé :
    modifier crée une version, l'ancienne passe « remplacée ».
    """

    async def enregistrer(self, competence: Competence) -> Competence:
        """Nouvelle compétence, ou nouvelle version si ``nom`` existe déjà (la version
        active passe « remplacée »). Lève ``ErreurPermanente`` si un autre agent possède ce
        nom."""
        ...

    async def lire(self, nom: str, version: int | None = None) -> Competence | None:
        """Version active (ou la dernière) de ``nom``, ou la version demandée."""
        ...

    async def lister(
        self,
        agent: str | None = None,
        statuts: Sequence[StatutCompetence] | None = (StatutCompetence.ACTIVE,),
        avec_partagees: bool = True,
    ) -> list[Competence]:
        """Compétences visibles de ``agent`` (les siennes, celles du propriétaire et, si
        demandé, les partagées), triées par nom. ``agent=None`` : toutes."""
        ...

    async def historique(self, nom: str) -> list[Competence]:
        """Toutes les versions de ``nom``, de la plus ancienne à la plus récente."""
        ...

    async def modifier(self, nom: str, changements: dict[str, Any]) -> Competence:
        """Change ``statut`` (retirer, réactiver) ou ``partagee`` de la version active ou
        dernière, sans créer de version."""
        ...


@runtime_checkable
@contrat("Kanban", "0.3.0")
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

    async def eligible(self, agent: str, projet: str | None = None) -> bool:
        """Vrai si ``prendre_prochaine`` prendrait une carte, sans rien verrouiller.

        Sert au mode proactif, qui s'arrête dès qu'une carte devient éligible (EF-PRO-03).
        Ajouté en 0.3.0.
        """
        ...

    async def consigner(self, carte: Carte, agent: str) -> str:
        """Crée une carte produite par un agent hors d'une boucle, directement dans son état.

        Seuls deux états sont admis : « Terminé » (rapport d'un travail déjà fait, EF-PRO-04)
        et « Bloqué » (proposition qui attend le propriétaire : il la débloque pour
        l'accepter ou l'annule pour la refuser). ``carte.motif`` dit pourquoi. L'auteur est
        l'agent. Ajouté en 0.3.0.
        """
        ...


@runtime_checkable
@contrat("Epopees", "0.1.0")
class Epopees(Protocol):
    """Épopées d'un kanban : objectifs de plusieurs cartes, à statut calculé (ADR 0093).

    Le statut et l'avancement d'une épopée se déduisent de ses cartes ; aucune opération ne
    les fixe. Une carte dont l'épopée requiert une épopée non terminée ne démarre pas.
    """

    async def creer_epopee(self, epopee: Epopee) -> str: ...

    async def lire_epopee(self, id_epopee: str) -> Epopee: ...

    async def lister_epopees(self, projet: str | None = None) -> list[Epopee]: ...

    async def ajouter_dependance_epopee(self, id_epopee: str, id_requise: str) -> None:
        """``id_epopee`` attend ``id_requise`` ; refuse un cycle."""
        ...

    async def retirer_dependance_epopee(self, id_epopee: str, id_requise: str) -> None: ...


@runtime_checkable
@contrat("JournalBoucle", "0.2.0")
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

    async def boucles_ouvertes(self) -> list[tuple[str, str]]:
        """Toutes les boucles « en cours », en paires (boucle, carte), des plus anciennes aux
        plus récentes. Sert au démarrage à achever celles dont la carte est déjà conclue
        (panne entre la conclusion et la clôture). Depuis 0.2.0."""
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


@runtime_checkable
@contrat("SessionsProactives", "0.1.0")
class SessionsProactives(Protocol):
    """Sessions de recherche proactive d'un agent, dans son ``agent.db`` (EF-PRO, ADR 0033)."""

    async def ouvrir(self, session: SessionProactive) -> SessionProactive:
        """Enregistre une session « en cours » et la renvoie avec son id et son début."""
        ...

    async def mettre_a_jour(self, id_session: str, champs: dict[str, Any]) -> SessionProactive:
        """Change des champs (coût, tours, statut, fin, rapport…) ; renvoie la session."""
        ...

    async def lire(self, id_session: str) -> SessionProactive | None: ...

    async def lister(
        self,
        *,
        statut: StatutSessionProactive | None = None,
        depuis: datetime | None = None,
        limite: int = 50,
    ) -> list[SessionProactive]:
        """Sessions de la plus récente à la plus ancienne."""
        ...

    async def totaux(self, *, depuis: datetime, projet: str | None = None) -> tuple[float, int]:
        """Coût et tokens des sessions commencées depuis ``depuis`` (en cours comprises)."""
        ...


@runtime_checkable
@contrat("RegistreAlertes", "0.1.0")
class RegistreAlertes(Protocol):
    """Alertes du superviseur et leur historique (EF-ALR-01 à 03, ADR 0035).

    Une seule alerte non résolue par ``(regle, cle)``.
    """

    async def constater(self, alerte: Alerte, instant: datetime) -> tuple[Alerte, bool]:
        """Ouvre l'alerte, ou rafraîchit celle qui est déjà ouverte pour ``(regle, cle)``
        (titre, détail, gravité, ``vue_le``, ``occurrences``). Vrai si elle est nouvelle."""
        ...

    async def resoudre(self, id_alerte: str, instant: datetime) -> Alerte:
        """Marque l'alerte résolue (condition disparue, ou acquittement d'une alerte
        ponctuelle) ; sans effet si elle l'est déjà."""
        ...

    async def acquitter(self, id_alerte: str, instant: datetime) -> Alerte:
        """Le propriétaire l'a vue : plus de rappel. ``KeyError`` si elle n'existe pas."""
        ...

    async def marquer_notifiee(self, id_alerte: str, instant: datetime) -> None: ...

    async def actives(self) -> list[Alerte]:
        """Alertes non résolues, les plus graves puis les plus récentes d'abord."""
        ...

    async def historique(self, *, limite: int = 100) -> list[Alerte]:
        """Toutes les alertes, les plus récemment ouvertes d'abord."""
        ...

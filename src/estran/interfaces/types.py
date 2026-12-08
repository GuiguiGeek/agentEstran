"""Modèles de données échangés entre modules (ET-CTR-05).

Ce sont des modèles Pydantic sérialisables en JSON. Ils sont volontairement
minimaux : chaque lot les complétera au fil des besoins.
"""

import secrets
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Niveau(StrEnum):
    """Niveaux de modèles utilisés par le routeur."""

    LEGER = "leger"
    STANDARD = "standard"
    EXPERT = "expert"


class EtatCarte(StrEnum):
    """États du cycle de vie d'une carte du kanban (EF-KAN-02, section 3)."""

    A_FAIRE = "a_faire"
    EN_COURS = "en_cours"
    EN_ATTENTE_APPROBATION = "en_attente_approbation"
    EN_VALIDATION = "en_validation"
    TERMINE = "termine"
    BLOQUE = "bloque"
    ANNULE = "annule"


class ModeValidation(StrEnum):
    """Façon de valider une carte avant « Terminé » (EF-KAN-06)."""

    AUTO_EVALUATION = "auto_evaluation"
    TESTS = "tests"
    HUMAIN = "humain"


class Acteur(StrEnum):
    """Qui demande une transition : l'agent qui travaille ou le propriétaire."""

    AGENT = "agent"
    PROPRIETAIRE = "proprietaire"


class Carte(BaseModel):
    """Carte du kanban (EF-KAN-03).

    ``projet`` est le nom du projet. La priorité va de 1 (la plus haute) à 5. ``niveau`` est
    un nom de niveau du routeur, paramétrable (EF-ROUT-01). Les champs à partir de
    ``nb_escalades`` sont tenus par le kanban et ignorés à la création.
    """

    id: str = ""
    projet: str
    titre: str
    description: str = ""
    etat: EtatCarte = EtatCarte.A_FAIRE
    priorite: int = Field(default=3, ge=1, le=5)
    niveau: str | None = None
    budget: float | None = None
    echeance: datetime | None = None
    criteres: list[str] = Field(default_factory=list)
    mode_validation: ModeValidation | None = None
    auteur: str = "proprietaire"
    agent: str | None = None
    parent: str | None = None
    dependances: list[str] = Field(default_factory=list)
    nb_escalades: int = 0
    rang: int = 0
    motif: str | None = None
    verrou_agent: str | None = None
    verrou_echeance: datetime | None = None
    revision: int = 0


class MessageModele(BaseModel):
    """Un message de la conversation envoyée à un modèle.

    ``appels_outils`` porte les appels demandés par un message ``assistant`` (format de
    ``ReponseModele.appels_outils`` : ``id``, ``nom``, ``arguments``) ; ``id_appel`` relie un
    message ``tool`` (résultat d'outil) à l'appel qu'il satisfait.
    """

    role: str
    contenu: str | list[dict[str, Any]]
    appels_outils: list[dict[str, Any]] = Field(default_factory=list)
    id_appel: str | None = None


class ReponseModele(BaseModel):
    contenu: str
    appels_outils: list[dict[str, Any]] = Field(default_factory=list)
    tokens_entree: int = 0
    tokens_sortie: int = 0
    cout: float = 0.0


class DecisionRoutage(BaseModel):
    niveau: Niveau
    modele: str
    confiance: float
    motif: str


class Verdict(BaseModel):
    valide: bool
    score: float
    motif: str


class Portion(BaseModel):
    """Portion d'un document indexé par le RAG."""

    id: str
    source: str
    chemin: str
    position: int
    texte: str
    titres: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    #: SHA-256 du texte : une portion inchangée n'est pas retraitée (spécifications 7.1).
    empreinte: str = ""


class ResultatRecherche(BaseModel):
    portion_id: str
    score: float


class DecisionApprobation(StrEnum):
    AUTORISE = "autorise"
    INTERDIT = "interdit"
    A_APPROUVER = "a_approuver"


class CategorieAction(StrEnum):
    """Catégories d'actions soumises aux règles d'approbation (EF-HUM-01).

    Un outil déclare les catégories de ses effets (``categories`` dans ``decrire``) ; la
    règle la plus restrictive de ces catégories s'applique.
    """

    LECTURE = "lecture"
    #: Écriture de fichiers dans les dossiers de travail autorisés.
    ECRITURE = "ecriture"
    #: Modification de fichiers hors du bac à sable ou des dossiers de travail.
    MODIFICATION_FICHIERS = "modification_fichiers"
    SUPPRESSION = "suppression"
    EXECUTION = "execution"
    RESEAU = "reseau"
    ENVOI_EXTERNE = "envoi_externe"
    PUBLICATION = "publication"
    DEPENSE = "depense"
    IDENTIFIANTS = "identifiants"


class RegleAction(StrEnum):
    """Règle d'une catégorie d'action ; l'ordre va de la plus souple à la plus stricte."""

    AUTORISE = "autorise"
    APPROBATION = "approbation"
    INTERDIT = "interdit"

    @property
    def rang(self) -> int:
        return list(RegleAction).index(self)


class NatureDemande(StrEnum):
    """Ce qu'une demande d'approbation fait trancher au propriétaire."""

    ACTION = "action"
    #: Action interrompue par une panne : a-t-elle eu lieu ? (ET-BCL-01)
    ACTION_INCONNUE = "action_inconnue"
    VALIDATION_HUMAINE = "validation_humaine"
    #: Coût estimé de la carte au-dessus du seuil de confirmation (EF-BUD-04).
    CONFIRMATION_BUDGET = "confirmation_budget"


class ReponseApprobation(StrEnum):
    """Réponse du propriétaire (EF-HUM-04), ou expiration valant refus (EF-HUM-05)."""

    APPROUVEE = "approuvee"
    REFUSEE = "refusee"
    #: Refus accompagné d'une consigne : l'agent reçoit le commentaire et adapte l'action.
    MODIFIEE = "modifiee"
    EXPIREE = "expiree"


class DemandeApprobation(BaseModel):
    """Demande d'approbation (EF-HUM-04) : action, paramètres, raison, carte, coût estimé et
    conséquences. Les paramètres sont masqués (ET-SEC-02) avant d'être stockés ou envoyés.
    """

    id: str = ""
    agent: str
    projet: str = ""
    carte: str
    titre_carte: str = ""
    boucle: str
    nature: NatureDemande = NatureDemande.ACTION
    #: Clé de ce qui est attendu : clé d'idempotence de l'action, « validation »…
    cle: str
    outil: str | None = None
    parametres: dict[str, Any] = Field(default_factory=dict)
    categories: list[CategorieAction] = Field(default_factory=list)
    raison: str = ""
    cout_estime: float | None = None
    consequences: str = ""
    cree_le: datetime | None = None
    expiration: datetime | None = None
    reponse: ReponseApprobation | None = None
    auteur: str | None = None
    canal: str | None = None
    commentaire: str = ""
    repondu_le: datetime | None = None

    @property
    def en_attente(self) -> bool:
        return self.reponse is None


class MessageEntrant(BaseModel):
    """Message reçu d'un canal, d'un expéditeur déjà reconnu (EF-HUM-10).

    Une pression sur un bouton d'approbation renseigne ``demande`` et ``reponse`` ;
    sinon ``texte`` porte une commande (``/statut``) ou un message libre pour l'agent.
    """

    canal: str
    auteur: str
    texte: str = ""
    demande: str | None = None
    reponse: ReponseApprobation | None = None
    #: Identifiant du message côté canal, pour accuser réception ou répondre au bon fil.
    reference: str | None = None


class Consommation(BaseModel):
    """Un appel de modèle comptabilisé pour les budgets (EF-BUD-01, EF-BUD-02)."""

    agent: str
    projet: str | None = None
    carte: str | None = None
    boucle: str | None = None
    modele: str
    tokens_entree: int = 0
    tokens_sortie: int = 0
    cout: float = 0.0
    date: datetime | None = None


class Evaluation(BaseModel):
    """Verdict de la politique d'approbation sur une action, avec sa raison (EF-HUM-04)."""

    decision: DecisionApprobation
    motif: str = ""
    categories: list[CategorieAction] = Field(default_factory=list)
    #: Avis du contrôleur indépendant, quand il a été consulté (EF-HUM-03).
    controle: str | None = None


class StatutAction(StrEnum):
    """Cycle d'une action à effet externe dans le journal (ET-BCL-01).

    « Prévue » avant toute exécution, « en cours » juste avant l'appel, puis « faite » ou
    « échouée ». Au redémarrage, une action restée « en cours » devient « inconnue » : on ne
    sait pas si l'effet a eu lieu, elle part en vérification ou en approbation.
    """

    PREVUE = "prevue"
    EN_COURS = "en_cours"
    FAITE = "faite"
    ECHOUEE = "echouee"
    INCONNUE = "inconnue"


class StatutBoucle(StrEnum):
    """Issue d'une boucle (une tentative de traitement d'une carte)."""

    EN_COURS = "en_cours"
    #: Validée : la carte est terminée.
    TERMINEE = "terminee"
    #: Validation refusée : la carte repart au niveau supérieur ou se bloque.
    ECHOUEE = "echouee"
    #: Attend le propriétaire (approbation d'une action ou validation humaine).
    SUSPENDUE = "suspendue"
    #: Coupe-circuit, budget atteint ou erreur permanente : carte « Bloqué ».
    INTERROMPUE = "interrompue"
    #: Le bail a été perdu : une autre boucle a repris la carte.
    ABANDONNEE = "abandonnee"


class ActionJournal(BaseModel):
    """Une ligne du journal d'actions, à ajout seul (spécifications techniques 5.1)."""

    id: str
    boucle: str
    outil: str
    parametres: dict[str, Any] = Field(default_factory=dict)
    cle_idempotence: str
    statut: StatutAction = StatutAction.PREVUE
    resultat: str | None = None


class PointReprise(BaseModel):
    """Dernière étape terminée d'une boucle et l'état sérialisé qui permet d'en repartir."""

    boucle: str
    etape: str
    contexte: dict[str, Any] = Field(default_factory=dict)
    actions_en_cours: list[str] = Field(default_factory=list)
    date: datetime | None = None


class Recu(BaseModel):
    """Reçu d'une boucle (EF-KAN-08, EF-TDB-06) : ce qu'elle a coûté et produit.

    ``decisions`` et ``sources`` se rempliront avec la bible (lot 2) et le RAG (lot 3).
    """

    carte: str
    boucle: str
    statut: StatutBoucle
    motif: str = ""
    niveau: str | None = None
    modeles: list[str] = Field(default_factory=list)
    debut: datetime
    fin: datetime
    duree_s: float = 0.0
    tours: int = 0
    tokens_entree: int = 0
    tokens_sortie: int = 0
    cout: float = 0.0
    actions: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    verdict: Verdict | None = None


class EspaceMessage(StrEnum):
    """Où circule un message du bus (spécifications techniques 8.1)."""

    FORUM = "forum"
    DIRECT = "direct"


class TypeMessageBus(StrEnum):
    """Sémantique d'un message du bus (EF-FOR-02, spécifications techniques 8.1)."""

    INFO = "info"
    QUESTION = "question"
    AIDE = "aide"
    OFFRE_TACHE = "offre_tache"
    ALERTE = "alerte"
    REQUETE = "requete"
    REPONSE = "reponse"
    ACCUSE = "accuse"


#: Auteur réservé au propriétaire sur le bus.
AUTEUR_PROPRIETAIRE = "proprietaire"


class MessageBus(BaseModel):
    """Message du forum ou d'un canal direct (spécifications techniques 8.1).

    ``auteur``, ``id``, ``rang`` et ``cree_le`` sont fixés par le bus : ce qu'en dit
    l'émetteur est ignoré. ``fil`` vaut l'``id`` du premier message du fil ; vide, le
    message ouvre un fil. ``rang`` est l'ordre total de distribution, qui sert de curseur
    d'accusé de réception (ET-BUS-01). ``meta`` porte ce qui sert à la coordination
    (profondeur et chaîne de délégation, coût remonté dans une réponse…).
    """

    id: str = ""
    version: int = 1
    espace: EspaceMessage = EspaceMessage.FORUM
    canal: str
    fil: str = ""
    auteur: str = ""
    destinataires: list[str] = Field(default_factory=list)
    type: TypeMessageBus = TypeMessageBus.INFO
    correlation: str | None = None
    echeance: datetime | None = None
    priorite: int = Field(default=3, ge=1, le=5)
    contenu: str
    references: list[str] = Field(default_factory=list)
    mots_cles: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)
    rang: int = 0
    cree_le: datetime | None = None
    epingle: bool = False
    #: Motif de modération : le message reste tracé mais n'est plus distribué ni affiché.
    modere: str | None = None


class StatutEvenement(StrEnum):
    OK = "ok"
    ERREUR = "erreur"
    ANNULE = "annule"


def nouvel_id_span() -> str:
    """Identifiant de span au format OpenTelemetry : 8 octets en hexadécimal."""
    return secrets.token_hex(8)


def nouvel_id_trace() -> str:
    """Identifiant de trace au format OpenTelemetry : 16 octets en hexadécimal."""
    return secrets.token_hex(16)


class Evenement(BaseModel):
    """Span ou événement ponctuel de télémétrie (ET-OBS-01, EF-MON-01 et 02).

    Un span couvre une opération (``fin`` renseignée à sa clôture) ; un événement ponctuel a
    ``fin == debut``. Les spans d'une même trace s'imbriquent par ``id_parent`` : boucle,
    puis tour, puis appel de modèle ou d'outil. Le nom suit la règle ``<module>.<opération>``.
    """

    id_trace: str = Field(default_factory=nouvel_id_trace)
    id_span: str = Field(default_factory=nouvel_id_span)
    id_parent: str | None = None
    module: str
    nom: str
    debut: datetime
    fin: datetime | None = None
    attributs: dict[str, Any] = Field(default_factory=dict)
    statut: StatutEvenement = StatutEvenement.OK

    @property
    def duree_ms(self) -> float | None:
        if self.fin is None:
            return None
        return (self.fin - self.debut).total_seconds() * 1000

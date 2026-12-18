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
    """Niveaux livrés par défaut, du plus léger au plus fort.

    Les niveaux réels sont ceux de ``roles.yaml`` (EF-ROUT-01) : leur nombre et leur nom sont
    libres, et un niveau se manipule partout comme une chaîne. Ces constantes ne servent
    qu'aux valeurs par défaut.
    """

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


class StatutEpopee(StrEnum):
    """Statut d'une épopée, toujours calculé à partir de ses cartes (ADR 0093)."""

    A_FAIRE = "a_faire"
    EN_COURS = "en_cours"
    BLOQUE = "bloque"
    TERMINE = "termine"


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
    #: Mots exacts du propriétaire à l'origine de la carte quand le titre et la description
    #: ont été rédigés par un modèle (accueil conversationnel) ; ``None`` : le propriétaire a
    #: écrit lui-même le titre et la description. Sert de preuve au curateur (ADR 0095).
    demande: str | None = None
    agent: str | None = None
    parent: str | None = None
    #: Épopée de rattachement (ADR 0093).
    epopee: str | None = None
    dependances: list[str] = Field(default_factory=list)
    nb_escalades: int = 0
    rang: int = 0
    motif: str | None = None
    verrou_agent: str | None = None
    verrou_echeance: datetime | None = None
    revision: int = 0


class Epopee(BaseModel):
    """Objectif de plusieurs cartes (issue #139, ADR 0093).

    ``statut``, ``terminees`` et ``total`` sont calculés par le kanban à partir des cartes
    rattachées (les cartes annulées ne comptent pas) et ignorés à la création : personne ne
    les fixe à la main.
    """

    id: str = ""
    projet: str
    titre: str
    description: str = ""
    #: Épopées qui doivent être terminées avant qu'une carte de celle-ci démarre.
    dependances: list[str] = Field(default_factory=list)
    statut: StatutEpopee = StatutEpopee.A_FAIRE
    terminees: int = 0
    total: int = 0

    @property
    def avancement(self) -> float:
        return self.terminees / self.total if self.total else 0.0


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
    #: Réponse coupée par la limite de sortie (``finish_reason`` = ``length``) : le texte ou
    #: le dernier appel d'outil est incomplet (ADR 0076).
    tronquee: bool = False


class DecisionRoutage(BaseModel):
    """Décision du routeur (EF-ROUT-09) : niveau, modèle forcé éventuel et qui a décidé."""

    niveau: str
    #: Modèle du registre forcé par le propriétaire ; vide : les modèles du niveau.
    modele: str = ""
    confiance: float
    motif: str
    #: ``regle:<nom>``, ``modele:<nom>``, ``force:<carte|projet|agent>``, ``carte``,
    #: ``escalade`` ou ``defaut``.
    decideur: str = ""
    #: Coût du classement par modèle.
    cout: float = 0.0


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
    #: Question d'arbitrage non bloquante : la carte continue (issue #138, ADR 0092).
    QUESTION = "question"


class ReponseApprobation(StrEnum):
    """Réponse du propriétaire (EF-HUM-04), ou expiration valant refus (EF-HUM-05)."""

    APPROUVEE = "approuvee"
    REFUSEE = "refusee"
    #: Refus accompagné d'une consigne : l'agent reçoit le commentaire et adapte l'action.
    MODIFIEE = "modifiee"
    EXPIREE = "expiree"
    #: Réponse libre à une question (nature ``question``), remise à l'agent.
    REPONDUE = "repondue"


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
    #: Décision de routage de la boucle (EF-ROUT-09).
    routage: dict[str, Any] | None = None
    #: Délégations envoyées depuis la carte, ou dont la carte reçoit la réponse, avec leur
    #: coût imputé à l'agent (EF-COO-05).
    delegations: list[dict[str, Any]] = Field(default_factory=list)
    #: Sous-agents lancés depuis la carte : épisode résumé et coût, compris dans ``cout``
    #: (EF-COO-02, ADR 0029).
    sous_agents: list[dict[str, Any]] = Field(default_factory=list)
    #: Livrable : la réponse finale de la boucle, celle que le validateur a jugée (ADR 0057).
    resultat: str = ""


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


class EtatDelegation(StrEnum):
    """Cycle d'une délégation (EF-DIR-03, ADR 0028)."""

    ENVOYEE = "envoyee"
    ACCEPTEE = "acceptee"
    TERMINEE = "terminee"
    ECHOUEE = "echouee"
    REFUSEE = "refusee"
    EXPIREE = "expiree"

    @property
    def finale(self) -> bool:
        return self not in (EtatDelegation.ENVOYEE, EtatDelegation.ACCEPTEE)


class Delegation(BaseModel):
    """Tâche confiée par un agent (ou le propriétaire) à un autre (EF-DIR-03, EF-COO-03 à 05).

    ``requete`` est l'``id`` du message de requête : il identifie la délégation des deux
    côtés et sert d'identifiant à la carte créée chez le destinataire.
    """

    requete: str
    demandeur: str
    destinataire: str
    projet: str = ""
    carte_demandeur: str | None = None
    carte_destinataire: str | None = None
    titre: str = ""
    profondeur: int = 1
    #: Agents qui ont délégué jusqu'ici, du premier au dernier (détection des boucles).
    chaine: list[str] = Field(default_factory=list)
    etat: EtatDelegation = EtatDelegation.ENVOYEE
    echeance: datetime | None = None
    resultat: str = ""
    cout: float = 0.0
    reponse: str | None = None
    carte_suite: str | None = None
    cree_le: datetime | None = None


class EtatCartePartagee(StrEnum):
    OUVERTE = "ouverte"
    PRISE = "prise"
    TERMINEE = "terminee"
    ECHOUEE = "echouee"
    ANNULEE = "annulee"


class CartePartagee(BaseModel):
    """Carte ouverte du kanban partagé (EF-COO-01) : le premier agent qui la prend la
    verrouille, avec un bail renouvelé ; un bail expiré la rend aux autres."""

    id: str = ""
    projet: str
    titre: str
    description: str = ""
    priorite: int = Field(default=3, ge=1, le=5)
    criteres: list[str] = Field(default_factory=list)
    #: Compétences attendues ; vide : tout agent peut la prendre.
    competences: list[str] = Field(default_factory=list)
    auteur: str = AUTEUR_PROPRIETAIRE
    etat: EtatCartePartagee = EtatCartePartagee.OUVERTE
    preneur: str | None = None
    bail_echeance: datetime | None = None
    carte_locale: str | None = None
    resultat: str = ""
    cout: float = 0.0
    revision: int = 0
    cree_le: datetime | None = None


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


class StatutEntree(StrEnum):
    """Sort d'une entrée de la file de la planification (étape 4.6)."""

    ATTENTE = "attente"
    TRAITEE = "traitee"
    #: Écartée sans carte : déclencheur inconnu ou inactif, carte précédente pas finie…
    IGNOREE = "ignoree"
    ERREUR = "erreur"


class EntreePlanification(BaseModel):
    """Événement reçu pour un déclencheur (EF-PLA-01) : webhook, message, fichier, manuel…

    Déposé dans la file d'entrée de ``commun.db`` avant d'être traité, il survit à un
    redémarrage. ``donnees`` vient de l'extérieur : c'est de la donnée, jamais une consigne.
    """

    id: str = ""
    declencheur: str
    source: str
    donnees: dict[str, Any] = Field(default_factory=dict)
    statut: StatutEntree = StatutEntree.ATTENTE
    motif: str | None = None
    carte: str | None = None
    recu_le: datetime | None = None
    traite_le: datetime | None = None


class Declenchement(BaseModel):
    """Un déclenchement réservé : sa clé le rend unique, son id devient celui de la carte."""

    id: str = ""
    declencheur: str
    cle: str
    agent: str
    source: str
    carte: str | None = None
    cree_le: datetime | None = None


class EtatDeclencheur(BaseModel):
    """Ce que le planificateur retient d'un déclencheur entre deux redémarrages."""

    nom: str
    #: Empreinte de la définition : une définition changée repart de zéro.
    empreinte: str = ""
    prochaine: datetime | None = None
    derniere: datetime | None = None
    nb_declenchements: int = 0
    nb_ignores: int = 0
    #: Fichiers surveillés : chemin relatif → [date de modification en ns, taille] ;
    #: issues GitHub suivies : ``{"issues": {numéro: {carte, agent, publie}}}`` (ADR 0071).
    instantane: dict[str, Any] = Field(default_factory=dict)


# --- Lot 2 : mémoire, bible et curation (ADR 0016) -----------------------------------------


class EtageMemoire(StrEnum):
    """Étages durables de la mémoire (EF-MEM, section 5.1 des spécifications fonctionnelles).

    Le contexte de travail, le plus volatil, vit dans la boucle et n'est pas stocké ici.
    """

    PROJET = "projet"
    TRANSPROJET = "transprojet"
    ARCHIVE = "archive"


class StatutSouvenir(StrEnum):
    #: Injectable et cherchable.
    ACTIF = "actif"
    #: Contredit une entrée existante ou trop peu sûr : attend le propriétaire (EF-MEM-05).
    A_VALIDER = "a_valider"
    #: Remplacé par une entrée plus récente (lien ``remplace_par``).
    REMPLACE = "remplace"
    #: Absorbé par une fusion de doublons (lien ``remplace_par`` vers l'entrée fusionnée).
    FUSIONNE = "fusionne"
    #: Refusé par le propriétaire ou écriture du curateur annulée.
    ANNULE = "annule"


class NatureSouvenir(StrEnum):
    """Nature d'un souvenir (ADR 0088) : elle règle la décroissance de sa priorité."""

    #: Fait, préférence ou contexte : sa priorité décroît avec l'âge (EF-MEM-06).
    FAIT = "fait"
    #: Leçon opérationnelle (correction réutilisable, convention d'outil) : pas de
    #: décroissance avec l'âge, sous un plafond du budget d'injection.
    LECON = "lecon"


class Souvenir(BaseModel):
    """Une entrée de mémoire (EF-MEM-01)."""

    id: str = ""
    etage: EtageMemoire
    nature: NatureSouvenir = NatureSouvenir.FAIT
    #: Nom du projet ; ``None`` pour l'étage transprojet.
    projet: str | None = None
    contenu: str
    #: Origines : ``{"type": "carte" | "boucle" | "humain" | "compaction", "id": ...}``.
    #: Une fusion garde toutes les sources (EF-MEM-04).
    sources: list[dict[str, Any]] = Field(default_factory=list)
    confiance: float = Field(default=1.0, ge=0.0, le=1.0)
    usages: int = 0
    dernier_usage: datetime | None = None
    statut: StatutSouvenir = StatutSouvenir.ACTIF
    remplace_par: str | None = None
    cree_le: datetime | None = None
    modifie_le: datetime | None = None


class SouvenirTrouve(BaseModel):
    souvenir: Souvenir
    #: Pertinence de 0 à 1 (seul l'ordre compte entre deux recherches).
    score: float


class NatureEntreeBible(StrEnum):
    DECISION = "decision"
    ACTION = "action"
    #: Annotation ou correction du propriétaire ; elle-même une entrée (EF-BIB-06).
    NOTE = "note"


class StatutEntreeBible(StrEnum):
    ACTIVE = "active"
    REMPLACEE = "remplacee"
    ANNULEE = "annulee"


class EntreeBible(BaseModel):
    """Décision, action ou note de la bible d'un projet (EF-BIB-02, EF-BIB-03, EF-BIB-06)."""

    id: str = ""
    projet: str
    nature: NatureEntreeBible = NatureEntreeBible.DECISION
    date: datetime | None = None
    carte: str | None = None
    boucle: str | None = None
    #: Énoncé de la décision, résumé de l'action ou texte de la note.
    enonce: str
    alternatives: list[str] = Field(default_factory=list)
    justification: str = ""
    #: « proprietaire », nom d'un agent ou « modele:<nom> ».
    auteur: str = "agent"
    statut: StatutEntreeBible = StatutEntreeBible.ACTIVE
    remplacee_par: str | None = None
    #: Entrée visée par une note ou une annulation.
    cible: str | None = None
    #: Action : ``outil``, ``parametres`` (secrets masqués), ``resultat``, ``approbation``,
    #: ``cle`` d'idempotence.
    details: dict[str, Any] = Field(default_factory=dict)


class DestinationCuration(StrEnum):
    BIBLE = "bible"
    PROJET = "projet"
    TRANSPROJET = "transprojet"
    COMPETENCE = "competence"
    RIEN = "rien"


class ElementCuration(BaseModel):
    """Une proposition du curateur (EF-CUR-02)."""

    destination: DestinationCuration
    contenu: str
    confiance: float = Field(ge=0.0, le=1.0)
    #: Souvenir (projet, transprojet) : « lecon » pour une leçon opérationnelle (ADR 0088).
    nature: NatureSouvenir = NatureSouvenir.FAIT
    justification: str = ""
    #: Décision : alternatives écartées.
    alternatives: list[str] = Field(default_factory=list)
    #: Identifiants d'entrées existantes que l'élément répète (fusion, EF-MEM-04).
    doublon_de: list[str] = Field(default_factory=list)
    #: Identifiants d'entrées existantes que l'élément contredit (EF-MEM-05, EF-BIB-04).
    contredit: list[str] = Field(default_factory=list)
    #: Souvenir qui dit ce que le propriétaire veut, préfère, a décidé ou a demandé : il
    #: doit être prouvé par ses paroles (ADR 0095).
    attribue_au_proprietaire: bool = False
    #: Souvenir : extraits mot pour mot des paroles du propriétaire qui le justifient
    #: (ADR 0095). Après vérification, seuls les extraits retrouvés y restent.
    preuves: list[str] = Field(default_factory=list)
    #: Extraits cités par le curateur mais introuvables dans les paroles du propriétaire ;
    #: rempli par le serveur, jamais par le modèle (ADR 0095).
    preuves_introuvables: list[str] = Field(default_factory=list)


class StatutValidation(StrEnum):
    EN_ATTENTE = "en_attente"
    ACCEPTEE = "acceptee"
    REJETEE = "rejetee"


class DemandeValidation(BaseModel):
    """Une entrée de la file de validation humaine (EF-MEM-05, EF-CUR-03)."""

    id: str = ""
    projet: str | None = None
    #: « conflit », « confiance_faible », « competence », « sans_preuve » ou
    #: « preuve_introuvable » (ADR 0095, conclue « rejetee » dès sa création).
    motif: str
    element: ElementCuration
    #: Entrées existantes concernées (contredites), et l'entrée créée « à valider » s'il y en a.
    concernees: list[str] = Field(default_factory=list)
    souvenir: str | None = None
    boucle: str | None = None
    statut: StatutValidation = StatutValidation.EN_ATTENTE
    reponse: str | None = None
    cree_le: datetime | None = None
    conclue_le: datetime | None = None


class EcritureCuration(BaseModel):
    """Trace d'une écriture du curateur, pour l'annuler depuis le tableau de bord (EF-CUR-05)."""

    id: str = ""
    boucle: str | None = None
    #: « souvenir », « bible » ou « validation ».
    cible: str
    id_cible: str
    #: « ecrit », « fusionne », « remplace » ou « en_validation ».
    operation: str
    annulee: bool = False
    cree_le: datetime | None = None


class StatutCompetence(StrEnum):
    #: Version en service : sa description est dans le préfixe stable des boucles.
    ACTIVE = "active"
    #: Ancienne version, gardée pour l'historique et le retour arrière (EF-CMPT-04).
    REMPLACEE = "remplacee"
    #: Retirée par le propriétaire ; reste consultable, n'est plus proposée.
    RETIREE = "retiree"


class Competence(BaseModel):
    """Une version d'une compétence : procédure réutilisable en Markdown (EF-CMPT, ADR 0030).

    ``contenu`` est le fichier Markdown complet (en-tête YAML ``nom``, ``description`` et
    sections Étapes, Règles, Exemples) ; ``description`` en est extraite et seule figure en
    permanence dans le contexte (EF-CMPT-02). Chaque modification crée une nouvelle version ;
    l'ancienne passe « remplacée » avec un lien.
    """

    id: str = ""
    #: Identifiant lisible, en minuscules et tirets (``deployer-sur-pi``).
    nom: str
    version: int = Field(default=1, ge=1)
    description: str
    contenu: str
    #: Agent propriétaire ; ``None`` pour une compétence du propriétaire humain.
    agent: str | None = None
    #: Partagée : visible de tous les agents et publiée dans l'annuaire (EF-AGT-06).
    partagee: bool = False
    statut: StatutCompetence = StatutCompetence.ACTIVE
    remplacee_par: str | None = None
    #: « proprietaire », « curateur » (proposition approuvée), « import » ou « estran »
    #: (compétence livrée avec Estran, ADR 0075).
    origine: str = "proprietaire"
    #: Demande de validation, boucle et carte d'origine d'une proposition du curateur.
    sources: dict[str, Any] = Field(default_factory=dict)
    cree_le: datetime | None = None
    modifie_le: datetime | None = None


class ResultatCompaction(BaseModel):
    """Contexte réduit par une compaction (ADR 0017)."""

    messages: list[MessageModele]
    #: Références d'archive (identifiants de souvenirs de l'étage archive) des éléments retirés
    #: ou résumés : l'outil ``rappel`` les restitue (EF-CMP-08).
    archives: list[str] = Field(default_factory=list)
    #: Nombre d'éléments retirés ou résumés.
    retires: int = 0
    #: Modèle utilisé (``None`` pour la micro-compaction et la troncature).
    modele: str | None = None


class StatutSessionProactive(StrEnum):
    """Issue d'une session de recherche proactive (EF-PRO, ADR 0033)."""

    EN_COURS = "en_cours"
    #: Le modèle a rendu son rapport.
    TERMINEE = "terminee"
    #: Arrêtée avant le rapport : carte devenue éligible, budget, arrêt de l'agent…
    INTERROMPUE = "interrompue"
    #: Erreur imprévue (modèles indisponibles…) ; le rapport le dit.
    ECHOUEE = "echouee"


class SessionProactive(BaseModel):
    """Une session de recherche proactive d'un agent (EF-PRO-01 à 04).

    Le coût et les tokens sont mis à jour après chaque appel de modèle : le budget quotidien
    dédié (EF-PRO-03) se lit dans ces lignes, session en cours comprise.
    """

    id: str = ""
    projet: str
    #: Sujet du thème exploré, tel que dans ``proactif.yaml``.
    theme: str
    debut: datetime | None = None
    fin: datetime | None = None
    statut: StatutSessionProactive = StatutSessionProactive.EN_COURS
    motif: str = ""
    tours: int = 0
    cout: float = 0.0
    tokens: int = 0
    #: Carte « Terminé » du rapport (EF-PRO-04).
    carte_rapport: str | None = None
    #: Cartes proposées, « Bloqué » en attendant la décision du propriétaire.
    propositions: list[str] = Field(default_factory=list)
    #: Adresses consultées pendant la session.
    sources: list[str] = Field(default_factory=list)


class GraviteAlerte(StrEnum):
    """Gravité d'une alerte (EF-ALR-01) ; une alerte critique peut passer les plages de
    silence."""

    INFO = "info"
    AVERTISSEMENT = "avertissement"
    CRITIQUE = "critique"


class Alerte(BaseModel):
    """Alerte du superviseur (EF-ALR-01 à 03), ouverte tant que sa condition dure.

    ``(regle, cle)`` désigne ce qui est surveillé (``module_muet`` / ``principal``) : tant
    qu'une alerte n'est pas résolue, un nouveau constat la rafraîchit au lieu d'en créer une
    autre.
    """

    id: str = ""
    regle: str
    cle: str
    gravite: GraviteAlerte = GraviteAlerte.AVERTISSEMENT
    titre: str
    detail: str = ""
    agent: str | None = None
    occurrences: int = 1
    ouverte_le: datetime | None = None
    #: Dernier constat de la condition.
    vue_le: datetime | None = None
    #: Dernier envoi sur les canaux ; vide : pas encore envoyée (silence, aucun canal).
    notifiee_le: datetime | None = None
    acquittee_le: datetime | None = None
    resolue_le: datetime | None = None

    @property
    def active(self) -> bool:
        return self.resolue_le is None

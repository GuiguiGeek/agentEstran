"""Tables de ``commun.db`` : ce que partagent les agents d'une machine.

Le superviseur écrit l'annuaire et les points de sauvegarde ; depuis le lot 4, les agents y
écrivent aussi leurs demandes d'approbation et leur consommation (ADR 0019), en transactions
courtes (WAL et ``busy_timeout``). Le lot 6 y ajoute le bus de messages (forum et canaux
directs), les délégations et le kanban partagé (ADR 0027 et 0028).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from estran.persistance.schema.socle import BaseCommun


class Agent(BaseCommun):
    """Annuaire des agents de l'installation."""

    __tablename__ = "agent"

    nom: Mapped[str] = mapped_column(String(63), unique=True)
    role: Mapped[str] = mapped_column(String(64), default="generaliste")
    profil: Mapped[str] = mapped_column(String(200), default="defaut")
    etat: Mapped[str] = mapped_column(String(32), default="arrete")
    instance_machine: Mapped[str | None] = mapped_column(String(255))
    instance_depuis: Mapped[datetime | None]
    #: Annuaire (EF-AGT-06, lot 6) : de quoi savoir à qui s'adresser.
    titre: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    competences: Mapped[list[str]] = mapped_column(JSON, default=list)
    projets: Mapped[list[str]] = mapped_column(JSON, default=list)
    accepte_delegations: Mapped[bool] = mapped_column(default=True)
    #: Présent dans le profil actif (agents.yaml) ; un agent retiré reste pour l'historique.
    actif: Mapped[bool] = mapped_column(default=True)


class PointSauvegarde(BaseCommun):
    """Point de sauvegarde : un commit étiqueté du dépôt d'état (ET-SAV-01, étape 1.7)."""

    __tablename__ = "point_sauvegarde"

    nom: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(16), default="auto")
    declencheur: Mapped[str] = mapped_column(String(64))
    resume: Mapped[str] = mapped_column(Text, default="")
    #: Agent et carte à l'origine d'un point automatique (fin de carte), pour la liste
    #: des points (EF-SAV-04).
    agent: Mapped[str | None] = mapped_column(String(63))
    carte: Mapped[str | None] = mapped_column(String(26))
    #: Rempli une fois le commit fait ; vide tant que le point est en préparation.
    commit: Mapped[str | None] = mapped_column(String(64))
    etiquette: Mapped[str | None] = mapped_column(String(255), unique=True)
    #: Date de référence de l'export incrémental suivant (ET-SAV-02).
    exporte_jusqu_a: Mapped[datetime | None]


class DemandeApprobation(BaseCommun):
    """Demande d'approbation d'un agent au propriétaire (EF-HUM-04, 05 ; lot 4, ADR 0019).

    Dans ``commun.db`` et non dans ``agent.db`` : le superviseur, seul à écouter les canaux,
    retrouve ainsi une demande sans savoir de quel agent elle vient, et fait expirer celles
    de tous les agents. La table ``approbation`` d'``agent.db`` (étape 1.1) reste inutilisée.
    """

    __tablename__ = "demande_approbation"
    __table_args__ = (Index("ix_demande_approbation_boucle_cle", "boucle", "cle"),)

    agent: Mapped[str] = mapped_column(String(63), index=True)
    projet: Mapped[str] = mapped_column(String(200), default="")
    carte: Mapped[str] = mapped_column(String(26))
    titre_carte: Mapped[str] = mapped_column(Text, default="")
    boucle: Mapped[str] = mapped_column(String(26))
    nature: Mapped[str] = mapped_column(String(32))
    cle: Mapped[str] = mapped_column(String(200))
    outil: Mapped[str | None] = mapped_column(String(200))
    #: Paramètres déjà masqués (ET-SEC-02).
    parametres: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    raison: Mapped[str] = mapped_column(Text, default="")
    cout_estime: Mapped[float | None]
    consequences: Mapped[str] = mapped_column(Text, default="")
    expiration: Mapped[datetime | None] = mapped_column(index=True)
    #: approuvee, refusee, modifiee ou expiree ; vide tant que la demande attend.
    reponse: Mapped[str | None] = mapped_column(String(16), index=True)
    auteur: Mapped[str | None] = mapped_column(String(200))
    canal: Mapped[str | None] = mapped_column(String(64))
    commentaire: Mapped[str] = mapped_column(Text, default="")
    repondu_le: Mapped[datetime | None]


class JournalControle(BaseCommun):
    """Journal à ajout seul des approbations, chaîné par empreintes (ET-SEC-09).

    ``empreinte`` = SHA-256 de l'empreinte précédente et du contenu canonique de la ligne :
    modifier ou retirer une ligne casse la chaîne à partir de là.
    """

    __tablename__ = "journal_controle"

    rang: Mapped[int] = mapped_column(unique=True)
    type: Mapped[str] = mapped_column(String(32))
    demande: Mapped[str | None] = mapped_column(String(26), index=True)
    contenu: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    empreinte_precedente: Mapped[str] = mapped_column(String(64))
    empreinte: Mapped[str] = mapped_column(String(64), unique=True)


class Consommation(BaseCommun):
    """Un appel de modèle comptabilisé pour les budgets (EF-BUD-01, 02)."""

    __tablename__ = "consommation"
    __table_args__ = (
        Index("ix_consommation_agent_date", "agent", "date"),
        Index("ix_consommation_projet_date", "projet", "date"),
    )

    date: Mapped[datetime] = mapped_column(index=True)
    agent: Mapped[str] = mapped_column(String(63))
    projet: Mapped[str | None] = mapped_column(String(200))
    carte: Mapped[str | None] = mapped_column(String(26), index=True)
    boucle: Mapped[str | None] = mapped_column(String(26))
    modele: Mapped[str] = mapped_column(String(200))
    tokens_entree: Mapped[int] = mapped_column(default=0)
    tokens_sortie: Mapped[int] = mapped_column(default=0)
    cout: Mapped[float] = mapped_column(default=0.0)


class AlerteBudget(BaseCommun):
    """Alertes de budget déjà envoyées : une seule par plafond et par période (EF-BUD-03)."""

    __tablename__ = "alerte_budget"

    cle: Mapped[str] = mapped_column(String(255), unique=True)


class Alerte(BaseCommun):
    """Alerte du superviseur (EF-ALR-01 à 03) : ouverte, rafraîchie, puis résolue.

    Une seule alerte non résolue par ``(regle, cle)`` ; ``cle`` distingue les cibles d'une
    même règle (agent, fournisseur, demande d'approbation…).
    """

    __tablename__ = "alerte"
    __table_args__ = (Index(None, "regle", "cle"),)

    regle: Mapped[str] = mapped_column(String(32))
    cle: Mapped[str] = mapped_column(String(255))
    gravite: Mapped[str] = mapped_column(String(16))
    titre: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text, default="")
    agent: Mapped[str | None] = mapped_column(String(63))
    occurrences: Mapped[int] = mapped_column(default=1)
    vue_le: Mapped[datetime]
    notifiee_le: Mapped[datetime | None]
    acquittee_le: Mapped[datetime | None]
    resolue_le: Mapped[datetime | None] = mapped_column(index=True)


class Message(BaseCommun):
    """Message du bus : forum ou canal direct (spécifications techniques 8.1, ET-BUS-01).

    ``rang`` donne l'ordre total de distribution : il est attribué dans la transaction
    d'écriture (``BEGIN IMMEDIATE``), donc sans trou ni doublon entre processus.
    """

    __tablename__ = "message"
    __table_args__ = (
        Index("ix_message_canal_rang", "espace", "canal", "rang"),
        Index("ix_message_auteur_cree_le", "auteur", "cree_le"),
    )

    rang: Mapped[int] = mapped_column(unique=True)
    version: Mapped[int] = mapped_column(default=1)
    espace: Mapped[str] = mapped_column(String(16))
    canal: Mapped[str] = mapped_column(String(200))
    fil: Mapped[str] = mapped_column(String(26), index=True)
    auteur: Mapped[str] = mapped_column(String(63))
    destinataires: Mapped[list[str]] = mapped_column(JSON, default=list)
    type: Mapped[str] = mapped_column(String(16))
    correlation: Mapped[str | None] = mapped_column(String(26), index=True)
    echeance: Mapped[datetime | None]
    priorite: Mapped[int] = mapped_column(default=3)
    contenu: Mapped[str] = mapped_column(Text)
    references: Mapped[list[str]] = mapped_column(JSON, default=list)
    mots_cles: Mapped[list[str]] = mapped_column(JSON, default=list)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    epingle: Mapped[bool] = mapped_column(default=False)
    modere: Mapped[str | None] = mapped_column(Text)


class CanalDirect(BaseCommun):
    """Canal privé entre deux agents ou plus (EF-DIR-01) ; le propriétaire lit tout."""

    __tablename__ = "canal_direct"

    membres: Mapped[list[str]] = mapped_column(JSON, default=list)
    #: Membres triés et joints : un seul canal par groupe d'agents.
    cle: Mapped[str] = mapped_column(String(1000), unique=True)
    sujet: Mapped[str] = mapped_column(Text, default="")
    cree_par: Mapped[str] = mapped_column(String(63))


class Abonnement(BaseCommun):
    """Abonnements d'une identité : salons et mots-clés filtrés côté bus (ET-BUS-03)."""

    __tablename__ = "abonnement"

    identite: Mapped[str] = mapped_column(String(63), unique=True)
    salons: Mapped[list[str]] = mapped_column(JSON, default=list)
    mots_cles: Mapped[list[str]] = mapped_column(JSON, default=list)


class Curseur(BaseCommun):
    """Dernier message accusé par une identité : la relecture repart de là (ET-BUS-01)."""

    __tablename__ = "curseur"

    identite: Mapped[str] = mapped_column(String(63), unique=True)
    rang: Mapped[int] = mapped_column(default=0)


class Delegation(BaseCommun):
    """Tâche déléguée d'un agent à un autre (EF-DIR-03, EF-COO-03 à 05, ADR 0028).

    ``id`` est celui du message de requête : la recevoir deux fois ne crée qu'une carte.
    """

    __tablename__ = "delegation"
    __table_args__ = (UniqueConstraint("requete"),)

    requete: Mapped[str] = mapped_column(String(26))
    demandeur: Mapped[str] = mapped_column(String(63), index=True)
    destinataire: Mapped[str] = mapped_column(String(63), index=True)
    projet: Mapped[str] = mapped_column(String(200), default="")
    carte_demandeur: Mapped[str | None] = mapped_column(String(26), index=True)
    carte_destinataire: Mapped[str | None] = mapped_column(String(26), index=True)
    titre: Mapped[str] = mapped_column(Text, default="")
    profondeur: Mapped[int] = mapped_column(default=1)
    chaine: Mapped[list[str]] = mapped_column(JSON, default=list)
    #: envoyee, acceptee, terminee, echouee, refusee, expiree.
    etat: Mapped[str] = mapped_column(String(16), default="envoyee", index=True)
    echeance: Mapped[datetime | None]
    resultat: Mapped[str] = mapped_column(Text, default="")
    cout: Mapped[float] = mapped_column(default=0.0)
    reponse: Mapped[str | None] = mapped_column(String(26))
    #: Carte de suite créée chez le demandeur à la réponse.
    carte_suite: Mapped[str | None] = mapped_column(String(26))


class CartePartagee(BaseCommun):
    """Carte ouverte du kanban partagé (EF-COO-01, ET-BUS-07) : le premier agent qui la
    prend la verrouille par mise à jour conditionnelle, avec un bail renouvelé."""

    __tablename__ = "carte_partagee"

    projet: Mapped[str] = mapped_column(String(200))
    titre: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    priorite: Mapped[int] = mapped_column(default=3)
    criteres: Mapped[list[str]] = mapped_column(JSON, default=list)
    competences: Mapped[list[str]] = mapped_column(JSON, default=list)
    auteur: Mapped[str] = mapped_column(String(63))
    #: ouverte, prise, terminee, echouee, annulee.
    etat: Mapped[str] = mapped_column(String(16), default="ouverte", index=True)
    preneur: Mapped[str | None] = mapped_column(String(63))
    bail_echeance: Mapped[datetime | None]
    carte_locale: Mapped[str | None] = mapped_column(String(26))
    resultat: Mapped[str] = mapped_column(Text, default="")
    cout: Mapped[float] = mapped_column(default=0.0)
    revision: Mapped[int] = mapped_column(default=0)


class EntreePlanification(BaseCommun):
    """File d'entrée de la planification : événements reçus pour un déclencheur (étape 4.6,
    ADR 0025). Déposés par l'API, la CLI ou le centre de contrôle, traités par le
    superviseur."""

    __tablename__ = "entree_planification"
    __table_args__ = (Index("ix_entree_planification_statut_recu", "statut", "recu_le"),)

    declencheur: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(32))
    donnees: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    statut: Mapped[str] = mapped_column(String(16), default="attente")
    motif: Mapped[str | None] = mapped_column(Text)
    carte: Mapped[str | None] = mapped_column(String(26))
    recu_le: Mapped[datetime]
    traite_le: Mapped[datetime | None]


class Declenchement(BaseCommun):
    """Déclenchement réservé avant de créer sa carte : la clé unique empêche une carte en
    double après un crash ; l'id devient celui de la carte (ADR 0025)."""

    __tablename__ = "declenchement"
    __table_args__ = (
        UniqueConstraint("declencheur", "cle"),
        Index("ix_declenchement_declencheur_cree", "declencheur", "cree_le"),
    )

    declencheur: Mapped[str] = mapped_column(String(100))
    cle: Mapped[str] = mapped_column(String(200))
    agent: Mapped[str] = mapped_column(String(63))
    source: Mapped[str] = mapped_column(String(32))
    carte: Mapped[str | None] = mapped_column(String(26))


class EtatDeclencheur(BaseCommun):
    """État d'un déclencheur entre deux redémarrages : échéances, compteurs, fichiers vus."""

    __tablename__ = "etat_declencheur"

    nom: Mapped[str] = mapped_column(String(100), unique=True)
    empreinte: Mapped[str] = mapped_column(String(64), default="")
    prochaine: Mapped[datetime | None]
    derniere: Mapped[datetime | None]
    nb_declenchements: Mapped[int] = mapped_column(default=0)
    nb_ignores: Mapped[int] = mapped_column(default=0)
    instantane: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Competence(BaseCommun):
    """Une version d'une compétence (EF-CMPT, étape 2.6, ADR 0030).

    Dans ``commun.db`` : une compétence est partageable entre les agents de la machine
    (EF-CMPT-04) ; ``agent`` la réserve à son propriétaire tant qu'elle n'est pas partagée.
    Une ligne par version ; seule la version active d'un nom sert aux boucles.
    """

    __tablename__ = "competence"
    __table_args__ = (Index("ix_competence_nom_version", "nom", "version", unique=True),)

    nom: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(default=1)
    description: Mapped[str] = mapped_column(Text)
    #: Fichier Markdown complet (en-tête YAML et sections).
    contenu: Mapped[str] = mapped_column(Text)
    agent: Mapped[str | None] = mapped_column(String(63), index=True)
    partagee: Mapped[bool] = mapped_column(default=False)
    #: active, remplacee ou retiree.
    statut: Mapped[str] = mapped_column(String(16), default="active", index=True)
    remplacee_par: Mapped[str | None] = mapped_column(String(26))
    origine: Mapped[str] = mapped_column(String(32), default="proprietaire")
    sources: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class JetonRessource(BaseCommun):
    """Demande d'une ressource partagée de la machine (EF-AGT-04, ADR 0040).

    Un jeton attend (``attente``), est accordé (``accorde``) dans la limite de la capacité
    de la ressource, puis fini (``fini``) : il reste une heure pour compter l'usage de
    l'agent face à son quota. ``vu_le`` est renouvelé par le processus qui attend ou tient le
    jeton ; un jeton qui n'est plus renouvelé (processus mort) est écarté.
    """

    __tablename__ = "jeton_ressource"
    __table_args__ = (Index("ix_jeton_ressource_ressource_etat", "ressource", "etat"),)

    ressource: Mapped[str] = mapped_column(String(63))
    agent: Mapped[str] = mapped_column(String(63))
    priorite: Mapped[int] = mapped_column(default=3)
    #: attente, accorde ou fini.
    etat: Mapped[str] = mapped_column(String(16), default="attente")
    vu_le: Mapped[datetime]
    accorde_le: Mapped[datetime | None]
    fin_le: Mapped[datetime | None] = mapped_column(index=True)
    duree_s: Mapped[float] = mapped_column(default=0.0)


class Conversation(BaseCommun):
    """Fil d'échanges entre le propriétaire et Estran, affiché sur l'accueil (ADR 0078).

    ``origine`` : « demande » (écrite dans l'interface), « planification » (une conversation
    par tâche planifiée, ``cle`` = ``planification:<nom>``) ou « carte » (carte créée ailleurs,
    ``cle`` = ``carte:<agent>:<id>``). ``modifie_le`` sert au tri des conversations récentes.
    """

    __tablename__ = "conversation"

    titre: Mapped[str] = mapped_column(String(200))
    origine: Mapped[str] = mapped_column(String(16), default="demande")
    cle: Mapped[str | None] = mapped_column(String(200), unique=True)
    archivee: Mapped[bool] = mapped_column(default=False)


class EchangeConversation(BaseCommun):
    """Un message d'une conversation, dans l'ordre de ``rang``.

    ``auteur`` : « proprietaire » ou « estran ». ``nature`` : « texte » (message du
    propriétaire), « reponse » (réponse d'Estran, actions proposées dans ``donnees``),
    « tache » (carte confiée, suivie en direct par ``agent`` et ``carte``), « transmis »
    (message remis à l'agent d'une carte en cours) ou « bilan » (actions faites).
    """

    __tablename__ = "echange_conversation"
    __table_args__ = (
        UniqueConstraint("conversation_id", "rang"),
        Index("ix_echange_conversation_agent_carte", "agent", "carte"),
    )

    conversation_id: Mapped[str] = mapped_column(String(26), index=True)
    rang: Mapped[int]
    auteur: Mapped[str] = mapped_column(String(16))
    nature: Mapped[str] = mapped_column(String(16))
    texte: Mapped[str] = mapped_column(Text, default="")
    donnees: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    agent: Mapped[str | None] = mapped_column(String(63))
    carte: Mapped[str | None] = mapped_column(String(26))

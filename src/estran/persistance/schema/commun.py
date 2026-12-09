"""Tables de ``commun.db`` : ce que partagent les agents d'une machine.

Le superviseur écrit l'annuaire et les points de sauvegarde ; depuis le lot 4, les agents y
écrivent aussi leurs demandes d'approbation et leur consommation (ADR 0019), en transactions
courtes (WAL et ``busy_timeout``). Le bus de messages et le kanban partagé
arriveront au lot 6 par de nouvelles migrations.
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

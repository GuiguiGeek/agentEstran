"""Tables de ``agent.db`` : le travail d'un agent (spécifications techniques, 5.1).

Le contenu volumineux (messages d'un tour, contexte d'un point de reprise, résultat d'un
outil) n'est jamais stocké en base : seule son empreinte l'est, l'octet vit dans le magasin
d'objets (ET-DON-03) et la table ``objet`` le recense.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from estran.persistance.schema.socle import BaseAgent

Empreinte = String(64)


class Objet(BaseAgent):
    """Objet du magasin référencé par cette base (résultat d'outil, tour brut, asset)."""

    __tablename__ = "objet"

    empreinte: Mapped[str] = mapped_column(Empreinte, unique=True)
    taille: Mapped[int]
    nature: Mapped[str] = mapped_column(String(32))
    type_media: Mapped[str] = mapped_column(String(127), default="application/octet-stream")


class Projet(BaseAgent):
    __tablename__ = "projet"

    nom: Mapped[str] = mapped_column(String(200), unique=True)
    statut: Mapped[str] = mapped_column(String(32), default="actif")
    dossiers_autorises: Mapped[list[str]] = mapped_column(JSON, default=list)


class Carte(BaseAgent):
    """Carte du kanban de l'agent ; transitions contrôlées par ``estran.core.kanban``."""

    __tablename__ = "carte"
    __table_args__ = (CheckConstraint("priorite BETWEEN 1 AND 5", name="priorite"),)

    projet_id: Mapped[str] = mapped_column(ForeignKey("projet.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("carte.id"))
    #: Épopée de rattachement (issue #139, ADR 0093) ; son statut se calcule des cartes.
    epopee_id: Mapped[str | None] = mapped_column(
        ForeignKey("epopee.id", ondelete="SET NULL"), index=True
    )
    titre: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    priorite: Mapped[int] = mapped_column(default=3)
    etat: Mapped[str] = mapped_column(String(32), default="a_faire", index=True)
    niveau: Mapped[str | None] = mapped_column(String(32))
    budget: Mapped[float | None]
    echeance: Mapped[datetime | None]
    criteres: Mapped[list[str]] = mapped_column(JSON, default=list)
    mode_validation: Mapped[str] = mapped_column(String(32), default="auto_evaluation")
    #: Qui a créé la carte : « proprietaire » ou le nom d'un agent (EF-KAN-03).
    auteur: Mapped[str] = mapped_column(String(200), default="proprietaire")
    #: Mots exacts du propriétaire quand un modèle a rédigé titre et description (ADR 0095).
    demande: Mapped[str | None] = mapped_column(Text)
    #: Agent assigné (EF-KAN-03).
    agent: Mapped[str | None] = mapped_column(String(63))
    #: Ordre choisi par le propriétaire à priorité égale (EF-KAN-05).
    rang: Mapped[int] = mapped_column(default=0)
    #: Raison du dernier blocage, de la dernière annulation ou résumé du dernier échec.
    motif: Mapped[str | None] = mapped_column(Text)
    #: Verrou posé par mise à jour conditionnelle, avec bail (ET-BUS-07).
    verrou_agent: Mapped[str | None] = mapped_column(String(63))
    verrou_echeance: Mapped[datetime | None]
    nb_escalades: Mapped[int] = mapped_column(default=0)
    #: Compteur de révision pour les mises à jour conditionnelles.
    revision: Mapped[int] = mapped_column(default=0)


class TransitionCarte(BaseAgent):
    """Changement d'état d'une carte, pour le flux cumulé du kanban (EF-MON-07, ADR 0048).

    ``de`` est vide pour la naissance de la carte ; ``le`` est l'heure de l'horloge du kanban.
    """

    __tablename__ = "transition_carte"

    carte_id: Mapped[str] = mapped_column(ForeignKey("carte.id", ondelete="CASCADE"), index=True)
    de: Mapped[str | None] = mapped_column(String(32))
    vers: Mapped[str] = mapped_column(String(32))
    le: Mapped[datetime] = mapped_column(index=True)


class Epopee(BaseAgent):
    """Épopée : un objectif de plusieurs cartes. Ni statut ni avancement stockés : ils se
    calculent toujours à partir des cartes rattachées (issue #139, ADR 0093)."""

    __tablename__ = "epopee"

    projet_id: Mapped[str] = mapped_column(ForeignKey("projet.id"), index=True)
    titre: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")


class EpopeeDependance(BaseAgent):
    """Arête « épopée requiert épopée_requise » ; graphe acyclique vérifié par le kanban."""

    __tablename__ = "epopee_dependance"
    __table_args__ = (UniqueConstraint("epopee_id", "epopee_requise_id"),)

    epopee_id: Mapped[str] = mapped_column(ForeignKey("epopee.id", ondelete="CASCADE"), index=True)
    epopee_requise_id: Mapped[str] = mapped_column(
        ForeignKey("epopee.id", ondelete="CASCADE"), index=True
    )


class Dependance(BaseAgent):
    """Arête « carte requiert carte_requise » ; graphe acyclique vérifié par le kanban."""

    __tablename__ = "dependance"
    __table_args__ = (UniqueConstraint("carte_id", "carte_requise_id"),)

    carte_id: Mapped[str] = mapped_column(ForeignKey("carte.id", ondelete="CASCADE"), index=True)
    carte_requise_id: Mapped[str] = mapped_column(
        ForeignKey("carte.id", ondelete="CASCADE"), index=True
    )


class Boucle(BaseAgent):
    """Une tentative de traitement d'une carte."""

    __tablename__ = "boucle"

    carte_id: Mapped[str] = mapped_column(ForeignKey("carte.id"), index=True)
    #: en_cours, terminee, echouee, suspendue, interrompue ou abandonnee.
    debut: Mapped[datetime]
    fin: Mapped[datetime | None]
    statut: Mapped[str] = mapped_column(String(32), default="en_cours")
    niveau: Mapped[str | None] = mapped_column(String(32))
    modele: Mapped[str | None] = mapped_column(String(200))
    cout: Mapped[float] = mapped_column(default=0.0)
    tokens_entree: Mapped[int] = mapped_column(default=0)
    tokens_sortie: Mapped[int] = mapped_column(default=0)
    #: Pourquoi la boucle s'est arrêtée (verdict, coupe-circuit, budget…).
    motif: Mapped[str | None] = mapped_column(Text)
    #: Reçu de la boucle (JSON) dans le magasin d'objets (EF-KAN-08).
    recu: Mapped[str | None] = mapped_column(ForeignKey("objet.empreinte"))


class Tour(BaseAgent):
    __tablename__ = "tour"
    __table_args__ = (UniqueConstraint("boucle_id", "rang"),)

    boucle_id: Mapped[str] = mapped_column(ForeignKey("boucle.id"))
    rang: Mapped[int]
    #: Messages bruts du tour, dans le magasin d'objets.
    messages: Mapped[str | None] = mapped_column(ForeignKey("objet.empreinte"))
    appels_outils: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class PointReprise(BaseAgent):
    """Dernière étape terminée d'une boucle, pour reprendre après un crash (ET-BCL)."""

    __tablename__ = "point_reprise"

    boucle_id: Mapped[str] = mapped_column(ForeignKey("boucle.id"), index=True)
    etape: Mapped[str] = mapped_column(String(64))
    #: Contexte sérialisé (JSON) de la boucle à la fin de l'étape, dans le magasin d'objets.
    contexte: Mapped[str | None] = mapped_column(ForeignKey("objet.empreinte"))
    actions_en_cours: Mapped[list[str]] = mapped_column(JSON, default=list)


class Action(BaseAgent):
    """Journal des actions à effet externe, avec clé d'idempotence (ET-BCL-01)."""

    __tablename__ = "action"

    boucle_id: Mapped[str] = mapped_column(ForeignKey("boucle.id"), index=True)
    outil: Mapped[str] = mapped_column(String(200))
    parametres_masques: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cle_idempotence: Mapped[str] = mapped_column(String(200), unique=True)
    statut: Mapped[str] = mapped_column(String(32), default="prevue", index=True)
    resultat: Mapped[str | None] = mapped_column(ForeignKey("objet.empreinte"))


class Approbation(BaseAgent):
    __tablename__ = "approbation"

    action_id: Mapped[str] = mapped_column(ForeignKey("action.id"), index=True)
    demande: Mapped[str] = mapped_column(Text)
    canal: Mapped[str] = mapped_column(String(64))
    reponse: Mapped[str | None] = mapped_column(String(32))
    auteur: Mapped[str | None] = mapped_column(String(200))
    repondu_le: Mapped[datetime | None]
    expiration: Mapped[datetime | None]


# --- Lot 2 : mémoire, bible et curation (ADR 0016) -----------------------------------------


class Souvenir(BaseAgent):
    """Entrée de mémoire d'un étage durable (EF-MEM-01)."""

    __tablename__ = "souvenir"
    __table_args__ = (
        CheckConstraint("confiance BETWEEN 0 AND 1", name="confiance"),
        Index("ix_souvenir_etage_statut", "etage", "statut"),
    )

    #: projet, transprojet ou archive.
    etage: Mapped[str] = mapped_column(String(32))
    #: fait ou lecon ; une leçon échappe à la décroissance (ADR 0088).
    nature: Mapped[str] = mapped_column(String(32), default="fait", server_default="fait")
    #: Nom du projet (étages projet et archive) ; vide pour l'étage transprojet.
    projet: Mapped[str | None] = mapped_column(String(200), index=True)
    contenu: Mapped[str] = mapped_column(Text)
    #: Origines de l'entrée ; une fusion les concatène (EF-MEM-04).
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    confiance: Mapped[float] = mapped_column(default=1.0)
    usages: Mapped[int] = mapped_column(default=0)
    dernier_usage: Mapped[datetime | None]
    #: actif, a_valider, remplace, fusionne ou annule.
    statut: Mapped[str] = mapped_column(String(32), default="actif")
    remplace_par: Mapped[str | None] = mapped_column(String(26))


class EntreeBible(BaseAgent):
    """Décision, action ou note de la bible d'un projet (EF-BIB-02, 03, 06)."""

    __tablename__ = "entree_bible"

    projet: Mapped[str] = mapped_column(String(200), index=True)
    #: decision, action ou note.
    nature: Mapped[str] = mapped_column(String(32))
    date: Mapped[datetime]
    carte_id: Mapped[str | None] = mapped_column(String(26))
    boucle_id: Mapped[str | None] = mapped_column(String(26))
    enonce: Mapped[str] = mapped_column(Text)
    alternatives: Mapped[list[str]] = mapped_column(JSON, default=list)
    justification: Mapped[str] = mapped_column(Text, default="")
    auteur: Mapped[str] = mapped_column(String(200))
    #: active, remplacee ou annulee.
    statut: Mapped[str] = mapped_column(String(32), default="active")
    remplacee_par: Mapped[str | None] = mapped_column(String(26))
    #: Entrée visée par une note.
    cible: Mapped[str | None] = mapped_column(String(26), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    #: Clé d'idempotence d'une action consignée : une action n'entre qu'une fois.
    cle: Mapped[str | None] = mapped_column(String(200), unique=True)


class DemandeValidation(BaseAgent):
    """File de validation humaine des propositions du curateur (EF-MEM-05, EF-CUR-03)."""

    __tablename__ = "demande_validation"

    projet: Mapped[str | None] = mapped_column(String(200))
    #: conflit, confiance_faible ou competence.
    motif: Mapped[str] = mapped_column(String(64))
    element: Mapped[dict[str, Any]] = mapped_column(JSON)
    concernees: Mapped[list[str]] = mapped_column(JSON, default=list)
    souvenir_id: Mapped[str | None] = mapped_column(String(26))
    boucle_id: Mapped[str | None] = mapped_column(String(26))
    #: en_attente, acceptee ou rejetee.
    statut: Mapped[str] = mapped_column(String(32), default="en_attente", index=True)
    reponse: Mapped[str | None] = mapped_column(Text)
    conclue_le: Mapped[datetime | None]


class DeltaCuration(BaseAgent):
    """Delta d'une boucle dont la curation a échoué, à retenter (EF-CUR-06)."""

    __tablename__ = "delta_curation"

    delta: Mapped[dict[str, Any]] = mapped_column(JSON)
    erreur: Mapped[str] = mapped_column(Text, default="")
    essais: Mapped[int] = mapped_column(default=1)


class EcritureCuration(BaseAgent):
    """Trace de chaque écriture du curateur, annulable (EF-CUR-05)."""

    __tablename__ = "ecriture_curation"

    boucle_id: Mapped[str | None] = mapped_column(String(26), index=True)
    #: souvenir, bible ou validation.
    cible: Mapped[str] = mapped_column(String(32))
    id_cible: Mapped[str] = mapped_column(String(26))
    #: ecrit, fusionne, remplace ou en_validation.
    operation: Mapped[str] = mapped_column(String(32))
    annulee: Mapped[bool] = mapped_column(default=False)


class SessionProactive(BaseAgent):
    """Session de recherche proactive (EF-PRO-01 à 04, ADR 0033).

    Le budget quotidien dédié se lit dans ces lignes : coût et tokens sont mis à jour après
    chaque appel de modèle, session en cours comprise.
    """

    __tablename__ = "session_proactive"

    projet: Mapped[str] = mapped_column(String(200), index=True)
    theme: Mapped[str] = mapped_column(Text)
    debut: Mapped[datetime] = mapped_column(index=True)
    fin: Mapped[datetime | None]
    #: en_cours, terminee, interrompue ou echouee.
    statut: Mapped[str] = mapped_column(String(32), default="en_cours", index=True)
    motif: Mapped[str] = mapped_column(Text, default="")
    tours: Mapped[int] = mapped_column(default=0)
    cout: Mapped[float] = mapped_column(default=0.0)
    tokens: Mapped[int] = mapped_column(default=0)
    #: Carte « Terminé » du rapport (EF-PRO-04).
    carte_rapport: Mapped[str | None] = mapped_column(ForeignKey("carte.id"))
    propositions: Mapped[list[str]] = mapped_column(JSON, default=list)
    sources: Mapped[list[str]] = mapped_column(JSON, default=list)

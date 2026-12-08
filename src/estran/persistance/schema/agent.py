"""Tables de ``agent.db`` : le travail d'un agent (spécifications techniques, 5.1).

Le contenu volumineux (messages d'un tour, contexte d'un point de reprise, résultat d'un
outil) n'est jamais stocké en base : seule son empreinte l'est, l'octet vit dans le magasin
d'objets (ET-DON-03) et la table ``objet`` le recense.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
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

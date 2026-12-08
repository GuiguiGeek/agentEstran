"""Tables de ``commun.db`` : ce que partagent les agents d'une machine.

Seul le superviseur écrit dans cette base. Le bus de messages et le kanban partagé
arriveront au lot 6 par de nouvelles migrations.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text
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

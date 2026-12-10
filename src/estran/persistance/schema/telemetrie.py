"""Tables de ``telemetrie.db`` : spans et agrégats (ET-OBS-03).

Cette base est à part : son volume et sa rétention n'ont rien à voir avec les données de
travail, et elle n'est pas exportée dans le dépôt d'état Git (seuls les agrégats pourront
l'être, lot 5). Ses tables ne portent donc pas les colonnes communes (ULID, ``modifie_le``) :
un span garde son identifiant OpenTelemetry.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Float, Index, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from estran.persistance.schema.socle import CONVENTION_NOMS, HorodatageUTC

VERSION_SCHEMA_TELEMETRIE = 3


class BaseTelemetrie(DeclarativeBase):
    """Tables de ``telemetrie.db``."""

    metadata = MetaData(naming_convention=CONVENTION_NOMS)
    type_annotation_map = {datetime: HorodatageUTC}  # noqa: RUF012 (attendu par SQLAlchemy)


class SpanTelemetrie(BaseTelemetrie):
    """Un span ou un événement ponctuel (``fin == debut``)."""

    __tablename__ = "span"
    __table_args__ = (Index(None, "agent", "debut"),)

    id_span: Mapped[str] = mapped_column(String(16), primary_key=True)
    id_trace: Mapped[str] = mapped_column(String(32), index=True)
    id_parent: Mapped[str | None] = mapped_column(String(16))
    module: Mapped[str] = mapped_column(String(64))
    nom: Mapped[str] = mapped_column(String(128))
    #: Indexé : purge par date et vues chronologiques.
    debut: Mapped[datetime] = mapped_column(index=True)
    fin: Mapped[datetime | None]
    duree_ms: Mapped[float | None] = mapped_column(Float)
    statut: Mapped[str] = mapped_column(String(16))
    # Attributs de contexte (ET-OBS-01) en colonnes pour filtrer sans lire le JSON.
    agent: Mapped[str | None] = mapped_column(String(63))
    projet: Mapped[str | None] = mapped_column(String(64))
    carte: Mapped[str | None] = mapped_column(String(64))
    boucle: Mapped[str | None] = mapped_column(String(64))
    tour: Mapped[str | None] = mapped_column(String(64))
    #: Tous les attributs, en JSON canonique, après masquage des secrets.
    attributs: Mapped[str] = mapped_column(Text, default="{}")


class Metrique(BaseTelemetrie):
    """Agrégat d'un nom de span sur une minute ou un jour, mis à jour à chaque lot."""

    __tablename__ = "metrique"
    __table_args__ = (UniqueConstraint("periode", "debut", "agent", "nom", "statut"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    #: ``minute`` ou ``jour``.
    periode: Mapped[str] = mapped_column(String(8))
    debut: Mapped[datetime] = mapped_column(index=True)
    #: Chaîne vide pour les spans émis hors agent (superviseur, ligne de commande).
    agent: Mapped[str] = mapped_column(String(63), default="")
    module: Mapped[str] = mapped_column(String(64))
    nom: Mapped[str] = mapped_column(String(128))
    statut: Mapped[str] = mapped_column(String(16))
    nombre: Mapped[int] = mapped_column(Integer, default=0)
    duree_totale_ms: Mapped[float] = mapped_column(Float, default=0.0)
    duree_max_ms: Mapped[float] = mapped_column(Float, default=0.0)
    tokens_entree: Mapped[int] = mapped_column(Integer, default=0)
    tokens_sortie: Mapped[int] = mapped_column(Integer, default=0)
    tokens_cache: Mapped[int] = mapped_column(Integer, default=0)
    cout: Mapped[float] = mapped_column(Float, default=0.0)


class MesureMachine(BaseTelemetrie):
    """Relevé de la machine (EF-VIS-11, ET-OBS-05), toutes les 10 s par défaut.

    Purgé avec les spans détaillés (``retention_spans_jours``). Les pourcentages vont de 0
    à 100 ; la température est absente quand le système ne la donne pas.
    """

    __tablename__ = "mesure_machine"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instant: Mapped[datetime] = mapped_column(index=True)
    cpu_pourcent: Mapped[float] = mapped_column(Float)
    ram_pourcent: Mapped[float] = mapped_column(Float)
    ram_utilisee_mo: Mapped[float] = mapped_column(Float)
    ram_totale_mo: Mapped[float] = mapped_column(Float)
    disque_pourcent: Mapped[float] = mapped_column(Float)
    disque_libre_go: Mapped[float] = mapped_column(Float)
    temperature_c: Mapped[float | None] = mapped_column(Float)


class EntreeJournal(BaseTelemetrie):
    """Une ligne de journal de débogage (ADR 0054), écrite par chaque processus d'Estran."""

    __tablename__ = "journal"
    __table_args__ = (Index(None, "niveau", "instant"), Index(None, "composant", "instant"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instant: Mapped[datetime] = mapped_column(index=True)
    #: Valeur numérique (5 TRACE, 10 DEBUG, 20 INFO, 30 WARNING, 40 ERROR, 50 CRITICAL).
    niveau: Mapped[int] = mapped_column(Integer)
    nom_niveau: Mapped[str] = mapped_column(String(16))
    #: Nom du journal Python : ``estran.superviseur``, ``estran.api``, ``litellm``…
    composant: Mapped[str] = mapped_column(String(128))
    #: ``superviseur``, ``agent:<nom>``, ``interface``, ``passerelle``, ``bureau``…
    processus: Mapped[str] = mapped_column(String(64))
    pid: Mapped[int | None] = mapped_column(Integer)
    agent: Mapped[str | None] = mapped_column(String(63))
    projet: Mapped[str | None] = mapped_column(String(64))
    carte: Mapped[str | None] = mapped_column(String(64))
    id_trace: Mapped[str | None] = mapped_column(String(32), index=True)
    id_span: Mapped[str | None] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    #: Pile d'appels complète d'une exception.
    exception: Mapped[str | None] = mapped_column(Text)
    #: ``fichier.py:ligne (fonction)``.
    source: Mapped[str | None] = mapped_column(String(256))
    #: Champs ``extra=`` du journal, en JSON, après masquage.
    attributs: Mapped[str] = mapped_column(Text, default="{}")

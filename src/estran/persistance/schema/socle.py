"""Éléments communs aux deux bases : types, colonnes obligatoires et conventions de noms."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Dialect, MetaData, String
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column
from sqlalchemy.types import TypeDecorator

from estran.persistance.identifiants import nouvel_ulid

#: Version du schéma écrite dans chaque ligne ; incrémentée à chaque migration qui change le
#: format d'une entité, pour que l'export et l'import sachent quel format ils lisent.
VERSION_SCHEMA_AGENT = 4
VERSION_SCHEMA_COMMUN = 6

FORMAT_HORODATAGE = "%Y-%m-%dT%H:%M:%S.%fZ"

#: Noms de contraintes stables : indispensables pour que les migrations SQLite (mode
#: « batch ») retrouvent les contraintes à modifier.
CONVENTION_NOMS = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def maintenant() -> datetime:
    return datetime.now(UTC)


class HorodatageUTC(TypeDecorator[datetime]):
    """Date UTC stockée en texte ISO 8601 à largeur fixe, donc triable comme du texte.

    Refuse les dates sans fuseau : une date ambiguë rendrait l'export non déterministe.
    """

    impl = String(27)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError(f"Date sans fuseau horaire refusée : {value!r}")
        return value.astimezone(UTC).strftime(FORMAT_HORODATAGE)

    def process_result_value(self, value: str | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return datetime.strptime(value, FORMAT_HORODATAGE).replace(tzinfo=UTC)


class _Socle:
    """Colonnes obligatoires de toute table."""

    #: Valeur par défaut de ``version_schema`` ; redéfinie par chaque base.
    __version_schema__: int = 1

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=nouvel_ulid)
    cree_le: Mapped[datetime] = mapped_column(HorodatageUTC, default=maintenant)
    # Indexé : l'export incrémental lit « tout ce qui a changé depuis le dernier point »
    # (ET-SAV-02).
    modifie_le: Mapped[datetime] = mapped_column(
        HorodatageUTC, default=maintenant, onupdate=maintenant, index=True
    )

    @declared_attr
    def version_schema(cls) -> Mapped[int]:
        return mapped_column(default=cls.__version_schema__)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.id}>"


class BaseAgent(_Socle, DeclarativeBase):
    """Tables de ``agents/<agent>/agent.db``."""

    __version_schema__ = VERSION_SCHEMA_AGENT
    metadata = MetaData(naming_convention=CONVENTION_NOMS)
    type_annotation_map = {datetime: HorodatageUTC}  # noqa: RUF012 (attendu par SQLAlchemy)


class BaseCommun(_Socle, DeclarativeBase):
    """Tables de ``commun.db``, écrite par le seul superviseur."""

    __version_schema__ = VERSION_SCHEMA_COMMUN
    metadata = MetaData(naming_convention=CONVENTION_NOMS)
    type_annotation_map = {datetime: HorodatageUTC}  # noqa: RUF012 (attendu par SQLAlchemy)

"""Tables de ``agent.db`` et ``commun.db`` (spécifications techniques, 5.1 et ET-DON-02).

Chaque base a ses propres métadonnées et sa propre suite de migrations. Toute table porte
``id`` (ULID), ``cree_le``, ``modifie_le`` et ``version_schema``.

Le premier schéma couvre les entités du lot 1. Les entités des lots suivants (décisions,
souvenirs, compétences, sources RAG, messages du bus) arriveront avec leur lot, chacune par
une nouvelle migration.
"""

from estran.persistance.schema import agent, commun
from estran.persistance.schema.socle import (
    VERSION_SCHEMA_AGENT,
    VERSION_SCHEMA_COMMUN,
    BaseAgent,
    BaseCommun,
    HorodatageUTC,
    maintenant,
)

__all__ = [
    "VERSION_SCHEMA_AGENT",
    "VERSION_SCHEMA_COMMUN",
    "BaseAgent",
    "BaseCommun",
    "HorodatageUTC",
    "agent",
    "commun",
    "maintenant",
]

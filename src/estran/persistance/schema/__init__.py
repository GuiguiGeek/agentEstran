"""Tables de ``agent.db``, ``commun.db`` et ``telemetrie.db`` (spécifications techniques, 5.1,
ET-DON-02 et ET-OBS-03).

Chaque base a ses propres métadonnées et sa propre suite de migrations. Les tables de
``agent.db`` et ``commun.db`` portent ``id`` (ULID), ``cree_le``, ``modifie_le`` et
``version_schema`` ; celles de ``telemetrie.db`` gardent l'identifiant OpenTelemetry.

Le premier schéma couvre les entités du lot 1. Les entités des lots suivants (décisions,
souvenirs, compétences, sources RAG, messages du bus) arriveront avec leur lot, chacune par
une nouvelle migration.
"""

from estran.persistance.schema import agent, commun, telemetrie
from estran.persistance.schema.socle import (
    VERSION_SCHEMA_AGENT,
    VERSION_SCHEMA_COMMUN,
    BaseAgent,
    BaseCommun,
    HorodatageUTC,
    maintenant,
)
from estran.persistance.schema.telemetrie import VERSION_SCHEMA_TELEMETRIE, BaseTelemetrie

__all__ = [
    "VERSION_SCHEMA_AGENT",
    "VERSION_SCHEMA_COMMUN",
    "VERSION_SCHEMA_TELEMETRIE",
    "BaseAgent",
    "BaseCommun",
    "BaseTelemetrie",
    "HorodatageUTC",
    "agent",
    "commun",
    "maintenant",
    "telemetrie",
]

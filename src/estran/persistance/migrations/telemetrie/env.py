"""Environnement Alembic de ``telemetrie.db``."""

from estran.persistance.migrations.environnement import executer
from estran.persistance.schema import BaseTelemetrie

executer(BaseTelemetrie.metadata)

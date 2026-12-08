"""Environnement Alembic de ``agent.db``."""

from estran.persistance.migrations.environnement import executer
from estran.persistance.schema import BaseAgent

executer(BaseAgent.metadata)

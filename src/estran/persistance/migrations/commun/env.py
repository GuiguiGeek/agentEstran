"""Environnement Alembic de ``commun.db``."""

from estran.persistance.migrations.environnement import executer
from estran.persistance.schema import BaseCommun

executer(BaseCommun.metadata)

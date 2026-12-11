"""Compétences sur SQLite (étape 2.6, ADR 0030).

``CompetencesSQLite`` (contrat ``Competences``) range les compétences approuvées dans
``commun.db`` : une ligne par version, partageable entre les agents de la machine.
"""

from estran.modules.competences.livrees import semer_competences_livrees
from estran.modules.competences.sqlite import CompetencesSQLite

__all__ = ["CompetencesSQLite", "semer_competences_livrees"]

"""Planification sur ``commun.db`` et réception des webhooks (étape 4.6, ADR 0025).

- :class:`RegistrePlanificationSQLite` : file d'entrée, réservations des déclenchements et
  état des déclencheurs ; transactions ``BEGIN IMMEDIATE`` courtes, car l'API, la CLI et le
  superviseur y écrivent ;
- :class:`ServeurWebhooks` : petit serveur HTTP local (bibliothèque standard) qui reçoit
  ``POST /webhooks/<declencheur>`` signés et les dépose dans la file d'entrée ;
- :class:`IssuesGitHub` : relève des issues et commentaires du déclencheur ``github``.
"""

from estran.modules.planification.github import IssuesGitHub
from estran.modules.planification.sqlite import RegistrePlanificationSQLite
from estran.modules.planification.webhook import ServeurWebhooks

__all__ = ["IssuesGitHub", "RegistrePlanificationSQLite", "ServeurWebhooks"]

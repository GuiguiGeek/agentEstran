"""Registres du contrôle sur ``commun.db`` (lot 4, ADR 0019).

- :class:`RegistreApprobationsSQLite` : demandes d'approbation de tous les agents et journal
  à ajout seul chaîné par empreintes (EF-HUM-04, 05, ET-SEC-09) ;
- :class:`RegistreConsommationSQLite` : consommation des modèles et alertes déjà envoyées,
  pour les plafonds de budget (EF-BUD-01 à 03) ;
- :class:`RegistreAlertesSQLite` : alertes du superviseur (EF-ALR, lot 5, ADR 0035).

Plusieurs processus (agents et superviseur) écrivent dans la même base : chaque opération est
une transaction ``BEGIN IMMEDIATE`` courte, ce qui sérialise l'ajout au journal chaîné.
"""

from estran.modules.controle.alertes import RegistreAlertesSQLite
from estran.modules.controle.sqlite import (
    RegistreApprobationsSQLite,
    RegistreConsommationSQLite,
    empreinte_ligne,
)

__all__ = [
    "RegistreAlertesSQLite",
    "RegistreApprobationsSQLite",
    "RegistreConsommationSQLite",
    "empreinte_ligne",
]

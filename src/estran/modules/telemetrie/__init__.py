"""Puits d'événements livrés avec Estran (contrat PuitsEvenements, EF-MON).

- :class:`PuitsSQLite` : file mémoire bornée vidée par lots dans ``telemetrie.db``, agrégats
  par minute et par jour, purge selon la rétention (ET-OBS-02, ET-OBS-03) ;
- :class:`PuitsMemoire` : garde les derniers événements en mémoire (tests, diffusion en
  direct vers l'interface) ;
- :class:`ReleveurMachine` : relevés périodiques de la machine (EF-VIS-11, ET-OBS-05).
"""

from estran.modules.telemetrie.machine import ReleveurMachine
from estran.modules.telemetrie.memoire import PuitsMemoire
from estran.modules.telemetrie.otlp import PuitsOTLP
from estran.modules.telemetrie.sqlite import PuitsSQLite, ResultatPurge, StatistiquesPuits

__all__ = [
    "PuitsMemoire",
    "PuitsOTLP",
    "PuitsSQLite",
    "ReleveurMachine",
    "ResultatPurge",
    "StatistiquesPuits",
]

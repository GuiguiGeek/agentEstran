"""Puits d'événements livrés avec Estran (contrat PuitsEvenements, EF-MON).

- :class:`PuitsSQLite` : file mémoire bornée vidée par lots dans ``telemetrie.db``, agrégats
  par minute et par jour, purge selon la rétention (ET-OBS-02, ET-OBS-03) ;
- :class:`PuitsMemoire` : garde les derniers événements en mémoire (tests, diffusion en
  direct vers l'interface).
"""

from estran.modules.telemetrie.memoire import PuitsMemoire
from estran.modules.telemetrie.sqlite import PuitsSQLite, ResultatPurge, StatistiquesPuits

__all__ = ["PuitsMemoire", "PuitsSQLite", "ResultatPurge", "StatistiquesPuits"]

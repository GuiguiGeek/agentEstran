"""Bus d'événements interne du noyau (squelette).

Chaque module émettra ses spans par ce bus (ET-CTR-04, ET-OBS-01). Lot 1 : décorateur
commun qui ouvre un span autour de chaque opération et l'envoie au PuitsEvenements.
"""

from __future__ import annotations

from estran.interfaces.communication import PuitsEvenements
from estran.interfaces.types import Evenement


class BusEvenements:
    """Diffuse les événements aux puits abonnés sans jamais bloquer l'appelant."""

    def __init__(self) -> None:
        self._puits: list[PuitsEvenements] = []

    def brancher(self, puits: PuitsEvenements) -> None:
        self._puits.append(puits)

    def emettre(self, evenement: Evenement) -> None:
        for puits in self._puits:
            puits.recevoir(evenement)

"""Puits en mémoire : les N derniers événements, sans écriture disque."""

from __future__ import annotations

import threading
from collections import deque
from typing import ClassVar

from estran.interfaces.types import Evenement


class PuitsMemoire:
    """Garde les ``capacite`` derniers événements ; les plus anciens sont oubliés."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(self, capacite: int = 10_000) -> None:
        self._evenements: deque[Evenement] = deque(maxlen=capacite)
        self._verrou = threading.Lock()

    def recevoir(self, evenement: Evenement) -> None:
        with self._verrou:
            self._evenements.append(evenement)

    async def vider(self) -> None:
        return None

    @property
    def evenements(self) -> list[Evenement]:
        with self._verrou:
            return list(self._evenements)

    def noms(self) -> list[str]:
        return [e.nom for e in self.evenements]

    def effacer(self) -> None:
        with self._verrou:
            self._evenements.clear()

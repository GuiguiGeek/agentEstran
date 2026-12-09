"""Relevés périodiques de la machine dans ``telemetrie.db`` (EF-VIS-11, ET-OBS-05).

Le superviseur relève processeur, mémoire, disque du dossier de données et température
toutes les ``telemetrie.machine_intervalle_s`` (10 s par défaut) par la Plateforme. Le
dernier relevé reste en mémoire pour les alertes (disque presque plein, EF-ALR-01) ; la
série sert la vue « Machine ». La lecture et l'écriture passent par un fil : SQLite et
psutil sont bloquants, la boucle du superviseur ne l'est jamais.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, delete, insert

from estran.interfaces.systeme import MesureMachine
from estran.persistance.migration import Base, migrer
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.telemetrie import MesureMachine as LigneMesure

__all__ = ["ReleveurMachine"]

journal = logging.getLogger("estran.superviseur")

INTERVALLE_PURGE_S = 3600.0


class ReleveurMachine:
    """Relève la machine à intervalle fixe et garde la série dans ``telemetrie.db``."""

    def __init__(
        self,
        chemin: Path,
        mesurer: Callable[[], MesureMachine],
        *,
        intervalle_s: float = 10.0,
        retention_jours: int = 30,
        migrer_base: bool = True,
    ) -> None:
        if migrer_base:
            migrer(chemin, Base.TELEMETRIE)
        self._moteur: Engine = creer_moteur(chemin)
        self._mesurer = mesurer
        self.intervalle_s = intervalle_s
        self.retention_jours = retention_jours
        self.derniere: MesureMachine | None = None
        self.echecs = 0
        self._derniere_purge = 0.0

    def relever(self) -> MesureMachine | None:
        """Un relevé, écrit dans la base ; ``None`` (et compté) en cas d'échec."""
        try:
            mesure = self._mesurer()
            with self._moteur.begin() as cnx:
                cnx.execute(insert(LigneMesure).values(**asdict(mesure)))
        except Exception as exc:  # un relevé raté ne doit jamais gêner la supervision
            self.echecs += 1
            if self.echecs in (1, 10, 100):
                journal.warning("Relevé de la machine impossible : %s", exc)
            return None
        self.derniere = mesure
        if time.monotonic() - self._derniere_purge >= INTERVALLE_PURGE_S:
            self._derniere_purge = time.monotonic()
            self.purger()
        return mesure

    def purger(self, maintenant: datetime | None = None) -> int:
        limite = (maintenant or datetime.now(UTC)) - timedelta(days=self.retention_jours)
        with self._moteur.begin() as cnx:
            return cnx.execute(delete(LigneMesure).where(LigneMesure.instant < limite)).rowcount

    async def executer(self, arret: asyncio.Event) -> None:
        while not arret.is_set():
            await asyncio.to_thread(self.relever)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(arret.wait(), self.intervalle_s)

    def fermer(self) -> None:
        self._moteur.dispose()

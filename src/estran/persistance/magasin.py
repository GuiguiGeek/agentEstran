"""Socle commun des magasins SQLite transactionnels (kanban, bus, contrôle…).

Le pilote ``sqlite3`` ouvre lui-même des transactions différées, qu'il faudrait promouvoir
en écriture au premier ordre : en WAL, cette promotion échoue tout de suite (``SQLITE_BUSY``)
si un autre écrivain est passé entre-temps, sans attendre ``busy_timeout``. On reprend donc la
main (recette SQLAlchemy « Serializable isolation » pour pysqlite) pour émettre nous-mêmes
``BEGIN IMMEDIATE`` quand la transaction va écrire, ``BEGIN DEFERRED`` pour une lecture.

Une seule copie de ce réglage évite les corrections faites dans un magasin et oubliées dans
les autres.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from estran.persistance.moteur import creer_moteur

__all__ = ["MagasinSQLite"]

R = TypeVar("R")


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_transaction(connexion: Any) -> None:
    mode = "IMMEDIATE" if connexion.info.get("immediat") else "DEFERRED"
    connexion.exec_driver_sql(f"BEGIN {mode}")


class MagasinSQLite:
    """Accès transactionnel à une base déjà migrée, hors de la boucle d'événements.

    ``_executer`` prend le verrou d'écriture dès le début (``BEGIN IMMEDIATE``),
    ``_executer_lecture`` non. Les opérations reçoivent la session en premier argument.
    """

    def __init__(self, chemin: Path) -> None:
        self._moteur: Engine = creer_moteur(chemin)
        event.listen(self._moteur, "connect", _pilotage_manuel)
        event.listen(self._moteur, "begin", _debut_transaction)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)

    def fermer(self) -> None:
        self._moteur.dispose()

    @contextmanager
    def _transaction(self, *, ecriture: bool = True) -> Iterator[Session]:
        with self._moteur.connect() as connexion:
            connexion.info["immediat"] = ecriture
            try:
                with self._sessions(bind=connexion) as session, session.begin():
                    yield session
            finally:
                connexion.info["immediat"] = False

    def _dans_transaction(
        self, operation: Callable[..., R], *args: Any, ecriture: bool = True
    ) -> R:
        with self._transaction(ecriture=ecriture) as session:
            return operation(session, *args)

    def _dans_lecture(self, operation: Callable[..., R], *args: Any) -> R:
        return self._dans_transaction(operation, *args, ecriture=False)

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args)

    async def _executer_lecture(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_lecture, operation, *args)

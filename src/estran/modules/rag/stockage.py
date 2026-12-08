"""Connexion à la base des index RAG (``rag.db``), partagée par les index d'un agent.

Les index RAG ne sont pas des données de référence : ils se reconstruisent à partir des
sources (spécifications techniques, 5). Ils vivent donc dans leur propre fichier, hors des
migrations Alembic d'``agent.db`` : chaque index crée ses tables au besoin (``CREATE … IF NOT
EXISTS``), et un changement de format se règle en reconstruisant l'index (ADR 0007).

On utilise ``sqlite3`` directement : les tables virtuelles (FTS5, sqlite-vec) et les
requêtes de recherche y sont plus simples et plus rapides qu'à travers l'ORM. Une seule
connexion par fichier, protégée par un verrou ; le travail tourne dans un fil à part
(``asyncio.to_thread``) pour ne pas bloquer la boucle d'événements.
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

R = TypeVar("R")

ATTENTE_VERROU_MS = 5000


class BaseRag:
    """Connexion SQLite (WAL) et exécution hors de la boucle d'événements."""

    def __init__(self, chemin: Path | str) -> None:
        self.chemin = str(chemin)
        if self.chemin != ":memory:":
            Path(self.chemin).parent.mkdir(parents=True, exist_ok=True)
        self._connexion = sqlite3.connect(
            self.chemin, check_same_thread=False, isolation_level=None
        )
        self._verrou = threading.RLock()
        with self._verrou:
            self._connexion.execute("PRAGMA journal_mode=WAL")
            self._connexion.execute("PRAGMA synchronous=NORMAL")
            self._connexion.execute(f"PRAGMA busy_timeout={ATTENTE_VERROU_MS}")

    @property
    def connexion(self) -> sqlite3.Connection:
        return self._connexion

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Transaction ``BEGIN IMMEDIATE`` : validée en sortie, annulée sur exception.

        Imbriquée dans une transaction déjà ouverte par le même fil, elle s'y joint : le
        pipeline écrit ainsi une portion et ses trois index en une seule transaction.
        """
        with self._verrou:
            if self._connexion.in_transaction:
                yield self._connexion
                return
            self._connexion.execute("BEGIN IMMEDIATE")
            try:
                yield self._connexion
            except BaseException:
                self._connexion.execute("ROLLBACK")
                raise
            self._connexion.execute("COMMIT")

    def script(self, sql: str) -> None:
        """Exécute un script (création de tables), hors de toute transaction ouverte."""
        with self._verrou:
            self._connexion.executescript(sql)

    def lire(self, fonction: Callable[[sqlite3.Connection], R]) -> R:
        with self._verrou:
            return fonction(self._connexion)

    async def en_fond(self, fonction: Callable[[], R]) -> R:
        return await asyncio.to_thread(fonction)

    def fermer(self) -> None:
        with self._verrou:
            self._connexion.close()

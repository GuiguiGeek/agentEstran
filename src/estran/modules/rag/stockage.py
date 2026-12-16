"""Connexion à la base des index RAG (``rag.db``), partagée par les index d'un agent.

Les index RAG ne sont pas des données de référence : ils se reconstruisent à partir des
sources (spécifications techniques, 5). Ils vivent donc dans leur propre fichier, hors des
migrations Alembic d'``agent.db`` : chaque index crée ses tables au besoin (``CREATE … IF NOT
EXISTS``), et un changement de format se règle en reconstruisant l'index (ADR 0007).

On utilise ``sqlite3`` directement : les tables virtuelles (FTS5, sqlite-vec) et les
requêtes de recherche y sont plus simples et plus rapides qu'à travers l'ORM.

Deux connexions par fichier (issue #121) : l'écrivain, protégé par un verrou, et un lecteur
en lecture seule (WAL) pour :meth:`BaseRag.lire` et la recherche, qui n'attend donc plus la
fin d'une transaction d'indexation. Une lecture faite par le fil qui tient la transaction
passe par l'écrivain, pour voir ses propres écritures. Le travail lent tourne dans un
exécuteur dédié au RAG (:func:`en_fil_rag`), et non dans le pool par défaut de
``asyncio.to_thread`` qu'il affamait sur un Raspberry Pi.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

R = TypeVar("R")

ATTENTE_VERROU_MS = 5000
#: Fils de l'exécuteur du RAG et de l'embedding : une indexation et une recherche à la fois.
FILS_RAG = 2

_executeur: ThreadPoolExecutor | None = None
_verrou_executeur = threading.Lock()


def executeur_rag() -> ThreadPoolExecutor:
    """Exécuteur du processus réservé au RAG et à l'embedding, créé au premier usage."""
    global _executeur
    with _verrou_executeur:
        if _executeur is None:
            _executeur = ThreadPoolExecutor(FILS_RAG, thread_name_prefix="estran-rag")
        return _executeur


async def en_fil_rag[T](fonction: Callable[..., T], *args: Any) -> T:
    """Comme ``asyncio.to_thread`` (contexte compris), dans l'exécuteur du RAG."""
    contexte = contextvars.copy_context()
    appel = functools.partial(contexte.run, fonction, *args)
    return await asyncio.get_running_loop().run_in_executor(executeur_rag(), appel)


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
        self._dans_ecriture = threading.local()
        self._extensions: list[Callable[[sqlite3.Connection], Any]] = []
        self._lecteur: sqlite3.Connection | None = None
        self._verrou_lecteur = threading.Lock()
        with self._verrou:
            self._connexion.execute("PRAGMA journal_mode=WAL")
            self._connexion.execute("PRAGMA synchronous=NORMAL")
            self._connexion.execute(f"PRAGMA busy_timeout={ATTENTE_VERROU_MS}")

    def etendre(self, charger: Callable[[sqlite3.Connection], Any]) -> None:
        """Charge une extension (sqlite-vec) dans l'écrivain et dans le lecteur."""
        with self._verrou:
            if charger in self._extensions:
                return
            charger(self._connexion)
            self._extensions.append(charger)
        with self._verrou_lecteur:
            if self._lecteur is not None:
                charger(self._lecteur)

    def _ecrit(self) -> bool:
        return bool(getattr(self._dans_ecriture, "profondeur", 0))

    @contextmanager
    def _ecriture(self) -> Iterator[None]:
        with self._verrou:
            self._dans_ecriture.profondeur = getattr(self._dans_ecriture, "profondeur", 0) + 1
            try:
                yield
            finally:
                self._dans_ecriture.profondeur -= 1

    def _ouvrir_lecteur(self) -> sqlite3.Connection | None:
        """Connexion en lecture seule, ouverte au premier usage ; aucune en mémoire."""
        if self._lecteur is not None or self.chemin == ":memory:":
            return self._lecteur
        lecteur = sqlite3.connect(
            f"{Path(self.chemin).resolve().as_uri()}?mode=ro",
            uri=True, check_same_thread=False, isolation_level=None,
        )  # fmt: skip
        lecteur.execute(f"PRAGMA busy_timeout={ATTENTE_VERROU_MS}")
        # Copie sans le verrou de l'écrivain, qu'une indexation peut tenir longtemps.
        for charger in list(self._extensions):
            charger(lecteur)
        self._lecteur = lecteur
        return lecteur

    @property
    def connexion(self) -> sqlite3.Connection:
        return self._connexion

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Transaction ``BEGIN IMMEDIATE`` : validée en sortie, annulée sur exception.

        Imbriquée dans une transaction déjà ouverte par le même fil, elle s'y joint : le
        pipeline écrit ainsi une portion et ses trois index en une seule transaction.
        """
        with self._ecriture():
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
        with self._ecriture():
            self._connexion.executescript(sql)

    def lire(self, fonction: Callable[[sqlite3.Connection], R]) -> R:
        """Lecture par le lecteur ; par l'écrivain dans une transaction du même fil."""
        if not self._ecrit():
            with self._verrou_lecteur:
                lecteur = self._ouvrir_lecteur()
                if lecteur is not None:
                    return fonction(lecteur)
        with self._verrou:
            return fonction(self._connexion)

    async def en_fond(self, fonction: Callable[[], R]) -> R:
        return await en_fil_rag(fonction)

    def fermer(self) -> None:
        with self._verrou_lecteur:
            if self._lecteur is not None:
                self._lecteur.close()
                self._lecteur = None
        with self._verrou:
            self._connexion.close()

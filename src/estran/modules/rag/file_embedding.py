"""File d'embedding à basse priorité, partagée entre les agents d'une machine (spécifications 7.1).

Plusieurs agents (processus distincts) peuvent indexer en même temps sur la même machine ; sur
un Raspberry Pi, deux indexations simultanées affameraient les boucles (ET-RAG-02). La file
règle cela sans service supplémentaire :

- **entre processus**, un verrou de fichier (``<racine>/verrous/embedding.lock``) : un seul
  agent vectorise des documents à la fois, lot par lot ; les autres attendent leur tour ;
- **dans un processus**, les requêtes passent devant : un lot d'indexation attend qu'aucune
  requête ne soit en cours. Une requête ne prend pas le verrou de fichier : elle est courte et
  l'utilisateur ou la boucle l'attend ;
- les lots d'indexation sont petits (16 textes) : le verrou change souvent de main, et une
  requête n'attend jamais plus d'un lot.

Avec une file de ressources partagées (``file``, EF-AGT-04, ADR 0040), chaque lot
d'indexation passe par la file ``embedding`` de ``commun.db`` au lieu du verrou de
fichier : priorité et quota de l'agent s'appliquent alors entre les agents.

Le verrou repose sur ``fcntl.flock`` (Linux, macOS) ou ``msvcrt.locking`` (Windows) : le
système le libère si le processus meurt, il n'y a donc jamais de verrou orphelin.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from types import TracebackType
from typing import IO, Any, ClassVar

from estran.interfaces.rag import Embedder

TAILLE_LOT_FOND = 16
ATTENTE_VERROU = 0.05


class VerrouFichier:
    """Verrou exclusif entre processus, non bloquant, à réessayer (portable)."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        self._fichier: IO[bytes] | None = None

    def essayer(self) -> bool:
        if self._fichier is not None:
            raise RuntimeError("Verrou déjà tenu par ce processus.")
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        fichier = self.chemin.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                fichier.seek(0)
                msvcrt.locking(fichier.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fichier.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fichier.close()
            return False
        self._fichier = fichier
        return True

    def liberer(self) -> None:
        if self._fichier is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fichier.seek(0)
                msvcrt.locking(self._fichier.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fichier.fileno(), fcntl.LOCK_UN)
        finally:
            self._fichier.close()
            self._fichier = None

    async def prendre(self, attente: float = ATTENTE_VERROU) -> VerrouFichier:
        while not self.essayer():
            await asyncio.sleep(attente)
        return self

    async def __aenter__(self) -> VerrouFichier:
        return await self.prendre()

    async def __aexit__(
        self,
        type_exc: type[BaseException] | None,
        exc: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.liberer()


class FileEmbedding:
    """Enveloppe un ``Embedder`` : requêtes prioritaires, indexation à tour de rôle."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Embedder": "0.2.0"}

    def __init__(
        self,
        embedder: Embedder,
        chemin_verrou: Path,
        taille_lot_fond: int = TAILLE_LOT_FOND,
        attente: float = ATTENTE_VERROU,
        file: Callable[[], AbstractAsyncContextManager[Any]] | None = None,
    ) -> None:
        self.embedder = embedder
        self.file = file
        self.chemin_verrou = Path(chemin_verrou)
        self.taille_lot_fond = max(1, taille_lot_fond)
        self.attente = attente
        self._requetes = 0
        self._calcul = asyncio.Lock()
        self.lots_fond = 0

    @classmethod
    def pour_racine(
        cls,
        embedder: Embedder,
        racine: Path,
        file: Callable[[], AbstractAsyncContextManager[Any]] | None = None,
    ) -> FileEmbedding:
        return cls(embedder, racine / "verrous" / "embedding.lock", file=file)

    @property
    def dimension(self) -> int:
        return self.embedder.dimension

    @property
    def identifiant_modele(self) -> str:
        return self.embedder.identifiant_modele

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        if requete:
            self._requetes += 1
            try:
                async with self._calcul:
                    return await self.embedder.vectoriser(textes, requete=True)
            finally:
                self._requetes -= 1
        resultat: list[list[float]] = []
        for debut in range(0, len(textes), self.taille_lot_fond):
            lot = textes[debut : debut + self.taille_lot_fond]
            tour = self.file() if self.file is not None else VerrouFichier(self.chemin_verrou)
            async with tour:
                while self._requetes:  # une requête en attente passe devant
                    await asyncio.sleep(self.attente)
                async with self._calcul:
                    resultat.extend(await self.embedder.vectoriser(lot))
                self.lots_fond += 1
            await asyncio.sleep(0)  # laisse passer les autres tâches entre deux lots
        return resultat

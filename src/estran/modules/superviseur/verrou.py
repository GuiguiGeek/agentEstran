"""Verrou « un seul superviseur par machine » (spécifications techniques 2.1).

Verrou du système sur un fichier ouvert (``fcntl.flock`` sous Linux et macOS,
``msvcrt.locking`` sous Windows) : il disparaît avec le processus, même après un crash ou
une coupure, donc jamais de verrou périmé à reprendre à la main. Le fichier reste vide :
le PID du superviseur figure dans son fichier d'état (``superviseur.json``).

À ne pas confondre avec le verrou d'instance d'un agent (``instance.lock``, ET-SAV-05,
étape 1.7), qui empêche deux machines de faire tourner le même agent.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import TracebackType
from typing import IO, Self


class VerrouOccupe(RuntimeError):
    """Un autre superviseur tient déjà le verrou."""


class VerrouSuperviseur:
    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        self._fichier: IO[str] | None = None

    def acquerir(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        fichier = self.chemin.open("a+", encoding="utf-8")
        try:
            _verrouiller(fichier)
        except OSError as exc:
            fichier.close()
            raise VerrouOccupe(
                f"Un superviseur Estran tourne déjà (verrou {self.chemin})."
            ) from exc
        self._fichier = fichier

    def liberer(self) -> None:
        if self._fichier is None:
            return
        try:
            _deverrouiller(self._fichier)
        finally:
            self._fichier.close()
            self._fichier = None

    def __enter__(self) -> Self:
        self.acquerir()
        return self

    def __exit__(
        self,
        type_: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.liberer()


if sys.platform == "win32":
    import msvcrt

    def _verrouiller(fichier: IO[str]) -> None:
        # Verrouille le premier octet (au-delà de la fin du fichier vide : c'est permis).
        fichier.seek(0)
        msvcrt.locking(fichier.fileno(), msvcrt.LK_NBLCK, 1)

    def _deverrouiller(fichier: IO[str]) -> None:
        fichier.seek(0)
        msvcrt.locking(fichier.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _verrouiller(fichier: IO[str]) -> None:
        fcntl.flock(fichier.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _deverrouiller(fichier: IO[str]) -> None:
        fcntl.flock(fichier.fileno(), fcntl.LOCK_UN)

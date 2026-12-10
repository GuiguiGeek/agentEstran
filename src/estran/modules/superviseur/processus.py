"""Processus d'agents lancés par le superviseur : ``python -m estran agent <nom>``.

L'agent reçoit ses commandes sur son entrée standard et écrit ses messages sur sa sortie
standard (:mod:`estran.core.liaison`) ; sa sortie d'erreur part dans le journal du
superviseur, ligne par ligne, préfixée du nom de l'agent.

L'enfant est lancé dans son propre groupe de processus : un Ctrl+C dans le terminal ne
l'atteint pas directement, c'est le superviseur qui lui demande de s'arrêter proprement.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

from estran.core.liaison import TypeMessage, decoder, encoder

journal = logging.getLogger("estran.superviseur")

#: Taille maximale d'une ligne lue (un span volumineux tient largement dedans).
LIMITE_LIGNE = 16 * 1024 * 1024


def options_creation() -> dict[str, Any]:
    """Groupe de processus séparé, et pas de fenêtre de console sous Windows."""
    if sys.platform == "win32":
        drapeaux = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        return {"creationflags": drapeaux}
    return {"start_new_session": True}


class ProcessusLocal:
    """Un agent dans un processus enfant de la machine."""

    def __init__(self, agent: str, processus: asyncio.subprocess.Process) -> None:
        self.agent = agent
        self._processus = processus
        self._journal_erreurs = asyncio.create_task(self._relayer_erreurs())

    @property
    def pid(self) -> int | None:
        return self._processus.pid

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        sortie = self._processus.stdout
        if sortie is None:
            return
        while True:
            try:
                ligne = await sortie.readline()
            except (ValueError, asyncio.LimitOverrunError):
                journal.warning("[%s] ligne trop longue ignorée", self.agent)
                continue
            if not ligne:
                return
            message = decoder(ligne)
            if message is None:
                texte = ligne.decode("utf-8", errors="replace").rstrip()
                if texte:
                    journal.info("[%s] %s", self.agent, texte, extra={"agent": self.agent})
                continue
            yield message

    async def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
        entree = self._processus.stdin
        if entree is None or entree.is_closing() or self._processus.returncode is not None:
            return
        try:
            entree.write(encoder(type_, **champs))
            await entree.drain()
        except (ConnectionError, OSError):
            pass  # le processus vient de sortir : sa fin sera constatée par attendre()

    async def attendre(self) -> int:
        code = await self._processus.wait()
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(self._journal_erreurs, 2)
        return code

    def tuer(self) -> None:
        if self._processus.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._processus.kill()

    async def _relayer_erreurs(self) -> None:
        erreurs = self._processus.stderr
        if erreurs is None:
            return
        while True:
            try:
                ligne = await erreurs.readline()
            except (ValueError, asyncio.LimitOverrunError):
                continue
            if not ligne:
                return
            texte = ligne.decode("utf-8", errors="replace").rstrip()
            if texte:
                # Hors journal de l'agent : pile d'un plantage, avertissement d'une bibliothèque.
                journal.warning("[%s] %s", self.agent, texte, extra={"agent": self.agent})


class LanceurLocal:
    """Lance ``commande(agent)`` dans un processus enfant relié par ses flux standard."""

    def __init__(self, commande: Callable[[str], Sequence[str]]) -> None:
        self._commande = commande

    async def lancer(self, agent: str) -> ProcessusLocal:
        arguments = list(self._commande(agent))
        processus = await asyncio.create_subprocess_exec(
            *arguments,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=LIMITE_LIGNE,
            env={**os.environ, "PYTHONUTF8": "1"},
            **options_creation(),
        )
        journal.info("[%s] processus lancé (PID %s)", agent, processus.pid)
        return ProcessusLocal(agent, processus)

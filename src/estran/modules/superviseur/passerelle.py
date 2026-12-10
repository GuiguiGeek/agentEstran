"""Processus de la passerelle des modèles, lancé et relancé par le superviseur (ADR 0052).

Le superviseur tire un jeton, le place avec le chemin de ``passerelle.json`` dans son propre
environnement (les agents et sous-agents en héritent), puis lance la passerelle. Si elle
s'arrête, elle est relancée avec le même délai croissant que les agents ; les appels en
cours échouent en erreur temporaire et sont réessayés par les agents.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import sys
import time
from pathlib import Path

from estran.core.config import ConfigJournal, ConfigSuperviseur
from estran.core.superviseur import PolitiqueRedemarrage
from estran.modules.modeles.passerelle import NOM_FICHIER, VARIABLE_ADRESSE, VARIABLE_JETON
from estran.modules.superviseur.processus import LIMITE_LIGNE, options_creation

journal = logging.getLogger("estran.superviseur")

#: Délai laissé à la passerelle pour sortir après la fermeture de son entrée standard.
DELAI_ARRET_S = 5.0


class GardienPasserelle:
    """Fait tourner la passerelle jusqu'à l'arrêt du superviseur."""

    def __init__(
        self,
        racine: Path,
        config: ConfigSuperviseur,
        fichier_env: Path | None = None,
        journal: ConfigJournal | None = None,
    ) -> None:
        self.racine = racine
        self._journal = journal
        self.fichier = racine / NOM_FICHIER
        self._fichier_env = fichier_env
        self._politique = PolitiqueRedemarrage(
            config.redemarrage_initial_s, config.redemarrage_max_s, config.stabilite_s
        )
        self.pid: int | None = None
        self.redemarrages = 0

    def preparer(self) -> None:
        """Jeton neuf et adresse dans l'environnement : à faire avant de lancer les agents."""
        with contextlib.suppress(OSError):
            self.fichier.unlink()
        os.environ[VARIABLE_ADRESSE] = str(self.fichier.resolve())
        os.environ[VARIABLE_JETON] = secrets.token_urlsafe(32)

    def commande(self) -> list[str]:
        commande = [sys.executable, "-m", "estran.modules.modeles.passerelle",
                    "--racine", str(self.racine.resolve())]  # fmt: skip
        if self._fichier_env is not None:
            commande += ["--env", str(self._fichier_env.resolve())]
        if self._journal is not None:
            commande += ["--journal", self._journal.model_dump_json()]
        return commande

    async def executer(self, arret: asyncio.Event) -> None:
        try:
            while not arret.is_set():
                debut = time.monotonic()
                code = await self._une_vie(arret)
                if arret.is_set():
                    return
                delai = self._politique.delai(time.monotonic() - debut)
                self.redemarrages += 1
                journal.warning(
                    "[passerelle] sortie inattendue (code %s), relance dans %.0f s", code, delai
                )
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(arret.wait(), delai)
        finally:
            for nom in (VARIABLE_ADRESSE, VARIABLE_JETON):
                os.environ.pop(nom, None)
            with contextlib.suppress(OSError):
                self.fichier.unlink()

    async def _une_vie(self, arret: asyncio.Event) -> int | None:
        try:
            processus = await asyncio.create_subprocess_exec(
                *self.commande(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=LIMITE_LIGNE,
                env={**os.environ, "PYTHONUTF8": "1"},
                **options_creation(),
            )
        except OSError as exc:
            journal.error("[passerelle] lancement impossible : %s", exc)
            return None
        self.pid = processus.pid
        journal.info("[passerelle] processus lancé (PID %s)", processus.pid)
        relais = [
            asyncio.create_task(_relayer(processus.stdout)),
            asyncio.create_task(_relayer(processus.stderr)),
        ]
        fin = asyncio.create_task(processus.wait())
        attente_arret = asyncio.create_task(arret.wait())
        await asyncio.wait({fin, attente_arret}, return_when=asyncio.FIRST_COMPLETED)
        attente_arret.cancel()
        if not fin.done():
            # Fermer l'entrée standard demande l'arrêt ; au-delà du délai, arrêt forcé.
            if processus.stdin is not None:
                processus.stdin.close()
            try:
                await asyncio.wait_for(asyncio.shield(fin), DELAI_ARRET_S)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    processus.kill()
                await fin
        for tache in relais:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(tache, 2)
        self.pid = None
        return processus.returncode


async def _relayer(flux: asyncio.StreamReader | None) -> None:
    if flux is None:
        return
    while True:
        try:
            ligne = await flux.readline()
        except (ValueError, asyncio.LimitOverrunError):
            continue
        if not ligne:
            return
        texte = ligne.decode("utf-8", errors="replace").rstrip()
        if texte:
            journal.info("[passerelle] %s", texte)

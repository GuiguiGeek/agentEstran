"""Lancer un processus avec délai, limites et sortie bornée, sur toutes les plateformes."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = ["LANCEUR_LIMITES", "LimitesPosix", "ResultatProcessus", "lancer", "taille_dossier"]


#: Lanceur des limites POSIX (issue #122) : ``preexec_fn`` est déconseillé dans un processus
#: qui a des fils (interblocage possible entre ``fork`` et ``exec``). Un petit interpréteur
#: pose les limites sur lui-même puis se remplace par la commande (``execvp``), qui en
#: hérite. Arguments : mémoire, CPU, fichier, processus (entier ou ``-``), puis la commande.
#: Une commande introuvable rend le code 127, comme un shell.
LANCEUR_LIMITES = """
import os, resource, sys
def fixer(nom, texte):
    if texte == "-":
        return
    try:
        ressource = getattr(resource, nom)
        valeur = int(texte)
        dur = resource.getrlimit(ressource)[1]
        plafond = valeur if dur == resource.RLIM_INFINITY else min(valeur, dur)
        resource.setrlimit(ressource, (plafond, plafond))
    except (ValueError, OSError, AttributeError):
        pass
fixer("RLIMIT_CORE", "0")
fixer("RLIMIT_CPU", sys.argv[2])
fixer("RLIMIT_FSIZE", sys.argv[3])
fixer("RLIMIT_NPROC", sys.argv[4])
fixer("RLIMIT_AS", sys.argv[1])  # en dernier : plus rien à allouer avant exec
try:
    os.execvp(sys.argv[5], sys.argv[5:])
except OSError as erreur:
    sys.stderr.write(sys.argv[5] + " : " + str(erreur.strerror) + "\\n")
    sys.exit(127 if isinstance(erreur, FileNotFoundError) else 126)
"""


@dataclass(frozen=True)
class LimitesPosix:
    """Limites du noyau posées avant ``exec`` (Linux, macOS), par :data:`LANCEUR_LIMITES`."""

    memoire_octets: int | None = None
    cpu_s: int | None = None
    fichier_octets: int | None = None
    processus: int | None = None

    def envelopper(self, commande: Sequence[str]) -> list[str]:
        """``commande`` précédée du lanceur qui pose les limites puis l'exécute."""
        valeurs = (self.memoire_octets, self.cpu_s, self.fichier_octets, self.processus)
        texte = ["-" if v is None else str(int(v)) for v in valeurs]
        return [sys.executable, "-I", "-S", "-c", LANCEUR_LIMITES, *texte, *commande]


@dataclass(frozen=True)
class ResultatProcessus:
    code: int | None
    sortie: str
    erreurs: str
    duree_s: float
    delai_depasse: bool
    tronque: bool


async def _lire(
    flux: asyncio.StreamReader | None, maximum: int, tampon: bytearray | None = None
) -> tuple[bytes, bool]:
    """Garde ``maximum`` octets, lit et jette le reste (le processus ne bloque pas)."""
    garde = tampon if tampon is not None else bytearray()
    if flux is None:
        return bytes(garde), False
    tronque = False
    while bloc := await flux.read(65536):
        place = maximum - len(garde)
        if place > 0:
            garde += bloc[:place]
        if len(bloc) > place:
            tronque = True
    return bytes(garde), tronque


async def _taskkill(pid: int) -> None:
    """Arbre entier sous Windows, sans bloquer la boucle d'événements (issue #122)."""
    tueur = await asyncio.create_subprocess_exec(
        "taskkill", "/T", "/F", "/PID", str(pid),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    try:
        await asyncio.wait_for(tueur.wait(), 10)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError, OSError):
            tueur.kill()


async def _tuer(processus: asyncio.subprocess.Process) -> None:
    if processus.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if sys.platform == "win32":
            # Arbre entier : un processus lancé par la commande ne doit pas lui survivre.
            await _taskkill(processus.pid)
        else:
            os.killpg(processus.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, OSError):
        processus.kill()


async def lancer(
    commande: Sequence[str],
    *,
    dossier: Path | None,
    env: Mapping[str, str] | None,
    duree_s: float,
    sortie_max: int,
    limites: LimitesPosix | None = None,
    a_l_expiration: Callable[[], Awaitable[None]] | None = None,
) -> ResultatProcessus:
    """Lance ``commande`` sans shell ; la tue (avec ses enfants) après ``duree_s``.

    ``a_l_expiration`` complète l'arrêt quand tuer le client ne suffit pas (conteneur).
    """
    debut = time.monotonic()
    options: dict[str, object] = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
        if limites is not None:
            commande = limites.envelopper(commande)
    processus = await asyncio.create_subprocess_exec(
        *commande,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=dossier,
        env=dict(env) if env is not None else None,
        **options,  # type: ignore[arg-type]
    )
    tampon_sortie = bytearray()
    tampon_erreurs = bytearray()
    lectures = asyncio.gather(
        _lire(processus.stdout, sortie_max, tampon_sortie),
        _lire(processus.stderr, sortie_max, tampon_erreurs),
    )
    delai_depasse = False
    try:
        await asyncio.wait_for(processus.wait(), duree_s)
    except TimeoutError:
        delai_depasse = True
        if a_l_expiration is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(a_l_expiration(), 15)
        await _tuer(processus)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(processus.wait(), 10)
    except asyncio.CancelledError:
        # L'annulation ne doit pas laisser l'arbre vivant : on tue jusqu'au bout.
        await asyncio.shield(_tuer(processus))
        raise
    try:
        (sortie, t1), (erreurs, t2) = await asyncio.wait_for(lectures, 10)
    except TimeoutError:
        # Un petit-enfant détaché garde les tubes ouverts : on rend ce qui a déjà été reçu.
        lectures.cancel()
        sortie, erreurs, t1, t2 = bytes(tampon_sortie), bytes(tampon_erreurs), True, True
    return ResultatProcessus(
        code=processus.returncode,
        sortie=sortie.decode("utf-8", errors="replace"),
        erreurs=erreurs.decode("utf-8", errors="replace"),
        duree_s=round(time.monotonic() - debut, 3),
        delai_depasse=delai_depasse,
        tronque=t1 or t2,
    )


def taille_dossier(dossier: Path, plafond: int | None = None) -> int:
    """Taille des fichiers du dossier, sans suivre les liens ; s'arrête au-delà du plafond."""
    total = 0
    for racine, _, fichiers in os.walk(dossier, followlinks=False):
        for nom in fichiers:
            with contextlib.suppress(OSError):
                total += (Path(racine) / nom).lstat().st_size
            if plafond is not None and total > plafond:
                return total
    return total

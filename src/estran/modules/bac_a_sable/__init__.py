"""Bac à sable par plateforme (EF-OUT-05, ET-SBX, ADR 0024).

:func:`detecter_mecanismes` teste ce qui fonctionne vraiment sur la machine (un moteur de
conteneurs installé mais arrêté ne compte pas) ; :func:`creer_bac_a_sable` choisit le meilleur
mécanisme, ou celui de ``outils.yaml``, et le déclare dans la télémétrie.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from estran.core.bac_a_sable import Mecanisme, choisir_mecanisme
from estran.core.evenements import signaler
from estran.core.outils import ConfigBac
from estran.modules.bac_a_sable.mandataire import MandataireFiltrant
from estran.modules.bac_a_sable.mecanismes import (
    BacBase,
    BacBubblewrap,
    BacConteneur,
    BacRestreint,
    BacSandboxExec,
    BacWSL,
)

__all__ = [
    "BacBase",
    "BacBubblewrap",
    "BacConteneur",
    "BacRestreint",
    "BacSandboxExec",
    "BacWSL",
    "MandataireFiltrant",
    "creer_bac_a_sable",
    "detecter_mecanismes",
]


def _fonctionne(commande: list[str], delai_s: float = 15) -> bool:
    try:
        resultat = subprocess.run(commande, capture_output=True, timeout=delai_s, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return resultat.returncode == 0


def detecter_mecanismes(systeme: str) -> list[str]:
    """Mécanismes utilisables ici, du meilleur au moins bon ; ``restreint`` toujours."""
    trouves: list[str] = []
    for moteur in ("podman", "docker"):
        executable = shutil.which(moteur)
        if executable and _fonctionne([executable, "info", "--format", "{{.ServerVersion}}"]):
            trouves.append(moteur)
    if systeme in ("linux", "raspberrypi"):
        bwrap = shutil.which("bwrap")
        # Certaines distributions interdisent les espaces de noms sans privilèges : on essaie.
        essai = ["--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "true"]
        if bwrap and _fonctionne([bwrap, *essai]):
            trouves.append(Mecanisme.BUBBLEWRAP.value)
    elif systeme == "macos":
        if shutil.which("sandbox-exec") and _fonctionne(
            ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"]
        ):
            trouves.append(Mecanisme.SANDBOX_EXEC.value)
    elif systeme == "windows":
        wsl = shutil.which("wsl.exe")
        if wsl and _fonctionne(
            [wsl, "-e", "bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"], 60
        ):
            trouves.append(Mecanisme.WSL.value)
    trouves.append(Mecanisme.RESTREINT.value)
    return trouves


def creer_bac_a_sable(
    config: ConfigBac,
    racine: Path,
    systeme: str,
    disponibles: list[str] | None = None,
) -> BacBase:
    """Bac du mécanisme choisi ; ``racine`` reçoit les dossiers jetables."""
    if disponibles is None:
        disponibles = detecter_mecanismes(systeme)
    mecanisme = choisir_mecanisme(disponibles, config.mecanisme)
    bac: BacBase
    if mecanisme in (Mecanisme.PODMAN, Mecanisme.DOCKER):
        bac = BacConteneur(racine, config.limites, image=config.image, moteur=mecanisme.value)
    elif mecanisme is Mecanisme.BUBBLEWRAP:
        bac = BacBubblewrap(racine, config.limites)
    elif mecanisme is Mecanisme.SANDBOX_EXEC:
        bac = BacSandboxExec(racine, config.limites)
    elif mecanisme is Mecanisme.WSL:
        bac = BacWSL(racine, config.limites)
    else:
        bac = BacRestreint(racine, config.limites)
    bac.ports_autorises = frozenset(config.ports)
    signaler(
        "bac.mecanisme", mecanisme=bac.mecanisme, isolation_forte=bac.isolation_forte,
        disponibles=",".join(disponibles),
    )  # fmt: skip
    return bac

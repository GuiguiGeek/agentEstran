"""Relevés de la machine par psutil (ET-OBS-05), sur toutes les plateformes.

La température vient de ``psutil.sensors_temperatures`` (Linux, dont Raspberry Pi) ; sinon,
sur le Pi, de ``/sys/class/thermal`` ; Windows et macOS ne la donnent pas sans droits ni
outil tiers : elle reste absente, la vue « Machine » l'indique.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from pathlib import Path

import psutil

from estran.interfaces.systeme import MesureMachine

__all__ = ["mesurer", "temperature"]

FICHIER_THERMIQUE = Path("/sys/class/thermal/thermal_zone0/temp")
#: Capteurs préférés, dans l'ordre (processeur avant tout le reste).
CAPTEURS_PREFERES = ("cpu_thermal", "coretemp", "k10temp", "zenpower", "acpitz")
MO = 1024 * 1024
GO = MO * 1024


def temperature() -> float | None:
    """Température du processeur en °C, ou ``None`` si le système ne la donne pas."""
    lire = getattr(psutil, "sensors_temperatures", None)
    if lire is not None:
        capteurs: dict[str, list[object]] = {}
        with contextlib.suppress(Exception):
            capteurs = lire() or {}
        for nom in (*CAPTEURS_PREFERES, *sorted(capteurs)):
            for releve in capteurs.get(nom) or []:
                valeur = getattr(releve, "current", None)
                if isinstance(valeur, int | float) and 0 < valeur < 150:
                    return round(float(valeur), 1)
    with contextlib.suppress(OSError, ValueError):
        return round(int(FICHIER_THERMIQUE.read_text(encoding="ascii").strip()) / 1000, 1)
    return None


def _disque(dossier: Path) -> tuple[float, float]:
    """Occupation du disque qui porte ``dossier`` (ou son premier parent existant)."""
    chemin = dossier
    while not chemin.exists() and chemin.parent != chemin:
        chemin = chemin.parent
    usage = psutil.disk_usage(str(chemin))
    return float(usage.percent), round(usage.free / GO, 2)


def mesurer(dossier: Path) -> MesureMachine:
    """Un relevé ; le processeur est mesuré depuis l'appel précédent (non bloquant)."""
    memoire = psutil.virtual_memory()
    disque_pourcent, disque_libre = _disque(dossier)
    return MesureMachine(
        instant=datetime.now(UTC),
        cpu_pourcent=float(psutil.cpu_percent(interval=None)),
        ram_pourcent=float(memoire.percent),
        ram_utilisee_mo=round((memoire.total - memoire.available) / MO, 1),
        ram_totale_mo=round(memoire.total / MO, 1),
        disque_pourcent=disque_pourcent,
        disque_libre_go=disque_libre,
        temperature_c=temperature(),
    )

"""Implémentation par défaut du contrat Plateforme pour Windows, macOS, Linux et Raspberry Pi.

Seules la détection du système et la résolution du dossier de données sont réelles dans le
squelette ; le reste arrive aux lots 1 (démarrage automatique) et 4 (bacs à sable).
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import ClassVar

from estran.interfaces.systeme import Plateforme

__all__ = ["PlateformeLocale"]

NOM_APPLI = "Estran"
FICHIER_MODELE_PI = Path("/proc/device-tree/model")


def _est_raspberry_pi() -> bool:
    try:
        return (
            "raspberry pi" in FICHIER_MODELE_PI.read_text(encoding="utf-8", errors="ignore").lower()
        )
    except OSError:
        return False


def detecter_systeme() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "raspberrypi" if _est_raspberry_pi() else "linux"
    return sys.platform


class PlateformeLocale:
    """Plateforme de la machine courante."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Plateforme": "0.1.0"}

    def __init__(self, systeme: str | None = None, env: dict[str, str] | None = None) -> None:
        self._systeme = systeme or detecter_systeme()
        self._env = dict(os.environ) if env is None else env

    @property
    def nom(self) -> str:
        return self._systeme

    def dossier_donnees(self) -> Path:
        """Dossier de données par défaut (spécifications techniques, section 11.1)."""
        accueil = Path(self._env.get("HOME") or self._env.get("USERPROFILE") or Path.home())
        if self._systeme == "windows":
            base = self._env.get("LOCALAPPDATA")
            racine = Path(base) if base else accueil / "AppData" / "Local"
            return racine / NOM_APPLI
        if self._systeme == "macos":
            return accueil / "Library" / "Application Support" / NOM_APPLI
        xdg = self._env.get("XDG_DATA_HOME")
        racine = Path(xdg) if xdg else accueil / ".local" / "share"
        return racine / NOM_APPLI.lower()

    def installer_demarrage_auto(self, commande: list[str]) -> None:
        raise NotImplementedError("Démarrage automatique : prévu au lot 1.")

    def notifier(self, titre: str, texte: str) -> None:
        raise NotImplementedError("Notifications système : prévues au lot 5.")

    def detecter_materiel(self) -> dict[str, object]:
        return {
            "systeme": self._systeme,
            "architecture": platform.machine().lower(),
            "processeurs": os.cpu_count() or 1,
            "python": platform.python_version(),
        }

    def bacs_a_sable_disponibles(self) -> list[str]:
        raise NotImplementedError("Détection des bacs à sable : prévue au lot 4.")


# Vérification statique : PlateformeLocale respecte le contrat.
_verif: type[Plateforme] = PlateformeLocale

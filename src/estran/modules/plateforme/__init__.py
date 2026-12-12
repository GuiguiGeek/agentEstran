"""Implémentation par défaut du contrat Plateforme pour Windows, macOS, Linux et Raspberry Pi.

Détection du système, dossier de données et démarrage automatique (étape 1.9) sont réels ;
la détection des bacs à sable aussi (lot 4) ; les notifications arrivent au lot 5.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import ClassVar

from estran.interfaces.systeme import MesureMachine, Plateforme
from estran.modules.plateforme.demarrage import (
    Executeur,
    Mode,
    PlanDemarrage,
    appliquer,
    est_installe,
    executer_commande,
    planifier_installation,
    planifier_retrait,
)
from estran.modules.plateforme.emplacement import lire_pointeur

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

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Plateforme": "0.3.0"}

    def __init__(
        self,
        systeme: str | None = None,
        env: dict[str, str] | None = None,
        *,
        mode_demarrage: Mode = "utilisateur",
        executer: Executeur = executer_commande,
    ) -> None:
        self._systeme = systeme or detecter_systeme()
        self._env = dict(os.environ) if env is None else env
        self._mode_demarrage: Mode = mode_demarrage
        self._executer = executer

    @property
    def nom(self) -> str:
        return self._systeme

    def dossier_donnees(self) -> Path:
        """Dossier de données : celui choisi par la personne (ADR 0077), sinon le défaut.

        Le choix est noté dans ``emplacement.txt`` du dossier par défaut ; il est suivi même
        si le dossier n'existe plus (disque débranché) : mieux vaut une erreur claire que
        repartir sans rien dans un dossier vide.
        """
        defaut = self.dossier_donnees_defaut()
        return lire_pointeur(defaut) or defaut

    def dossier_donnees_defaut(self) -> Path:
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

    # Démarrage automatique (EF-PLT-03, spécifications techniques 11.1)

    def plan_installation_demarrage(self, commande: list[str]) -> PlanDemarrage:
        return planifier_installation(
            self._systeme,
            commande,
            env=self._env,
            dossier_donnees=self.dossier_donnees(),
            mode=self._mode_demarrage,
        )

    def plan_retrait_demarrage(self) -> PlanDemarrage:
        return planifier_retrait(
            self._systeme,
            env=self._env,
            dossier_donnees=self.dossier_donnees(),
            mode=self._mode_demarrage,
        )

    def installer_demarrage_auto(self, commande: list[str]) -> None:
        appliquer(self.plan_installation_demarrage(commande), self._executer)

    def desinstaller_demarrage_auto(self) -> None:
        appliquer(self.plan_retrait_demarrage(), self._executer)

    def demarrage_auto_installe(self) -> bool:
        return est_installe(self.plan_retrait_demarrage(), self._executer)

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
        """Mécanismes d'isolation qui fonctionnent ici, du meilleur au moins bon (ADR 0024)."""
        from estran.modules.bac_a_sable import detecter_mecanismes

        return detecter_mecanismes(self._systeme)

    def mesurer_machine(self, dossier: Path) -> MesureMachine:
        from estran.modules.plateforme.mesures import mesurer

        return mesurer(dossier)


# Vérification statique : PlateformeLocale respecte le contrat.
_verif: type[Plateforme] = PlateformeLocale

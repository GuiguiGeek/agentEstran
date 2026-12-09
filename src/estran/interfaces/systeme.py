"""Contrats système : secrets et abstraction de la plateforme."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from estran.interfaces.base import contrat


@runtime_checkable
@contrat("Coffre", "0.1.0")
class Coffre(Protocol):
    """Garder les secrets dans le trousseau du système (ET-SEC-01)."""

    def lire(self, nom: str) -> str | None: ...

    def ecrire(self, nom: str, valeur: str) -> None: ...

    def supprimer(self, nom: str) -> None: ...


@dataclass(frozen=True)
class MesureMachine:
    """Un relevé de la machine (EF-VIS-11, ET-OBS-05) ; pourcentages de 0 à 100."""

    instant: datetime
    cpu_pourcent: float
    ram_pourcent: float
    ram_utilisee_mo: float
    ram_totale_mo: float
    #: Disque qui porte le dossier de données.
    disque_pourcent: float
    disque_libre_go: float
    #: Absente quand le système ne la donne pas (Windows, la plupart des machines virtuelles).
    temperature_c: float | None = None


@runtime_checkable
@contrat("Plateforme", "0.3.0")
class Plateforme(Protocol):
    """Isoler toutes les différences entre systèmes d'exploitation (EF-PLT, ET-PLT-03)."""

    @property
    def nom(self) -> str:
        """windows, macos, linux ou raspberrypi."""
        ...

    def dossier_donnees(self) -> Path: ...

    def installer_demarrage_auto(self, commande: list[str]) -> None:
        """Lancer ``commande`` au démarrage de la machine et la relancer après un crash.

        Idempotent : une seconde installation remplace la première (EF-PLT-03).
        """
        ...

    def desinstaller_demarrage_auto(self) -> None:
        """Retirer le démarrage automatique ; sans effet s'il n'est pas installé."""
        ...

    def demarrage_auto_installe(self) -> bool: ...

    def notifier(self, titre: str, texte: str) -> None: ...

    def detecter_materiel(self) -> dict[str, object]: ...

    def bacs_a_sable_disponibles(self) -> list[str]: ...

    def mesurer_machine(self, dossier: Path) -> MesureMachine:
        """Processeur, mémoire, disque de ``dossier`` et température si disponible (0.3.0).

        Appelé toutes les 10 s par défaut : doit répondre en quelques millisecondes.
        """
        ...

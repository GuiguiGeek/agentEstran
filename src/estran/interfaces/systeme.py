"""Contrats système : secrets et abstraction de la plateforme."""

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


@runtime_checkable
@contrat("Plateforme", "0.2.0")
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

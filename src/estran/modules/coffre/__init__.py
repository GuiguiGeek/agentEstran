"""Coffre des secrets (ET-SEC-01, ADR 0041) : trousseau du système, sinon fichier protégé.

Ordre de lecture d'un secret ``nom`` :

1. la variable d'environnement ``NOM`` (développement, CI, conteneurs) ;
2. le trousseau du système (Gestionnaire d'identification Windows, Trousseau macOS, Secret
   Service sous Linux) par la bibliothèque ``keyring``, service ``estran`` ;
3. le fichier ``<données>/coffre.json`` (droits 0600), repli des machines sans trousseau
   utilisable : Raspberry Pi sans écran, VPS, conteneurs.

L'écriture va au trousseau s'il est utilisable, sinon au fichier. Le coffre n'est jamais
exporté dans le dépôt d'état : seuls les noms des secrets y figurent.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar, Protocol

from estran.interfaces.systeme import Coffre

__all__ = [
    "CoffreCompose",
    "CoffreEnvironnement",
    "CoffreFichier",
    "CoffreTrousseau",
    "coffre_du_processus",
    "coffre_par_defaut",
    "definir_coffre",
    "installer_coffre",
    "lire_secret",
    "trousseau_utilisable",
]

SERVICE = "estran"
#: ``COFFRE_ESTRAN=fichier`` : ignorer le trousseau (tests, conteneurs). Pas de préfixe
#: ``ESTRAN_`` : il est réservé aux surcharges de ``estran.yaml``.
VARIABLE_MODE = "COFFRE_ESTRAN"
NOM_FICHIER = "coffre.json"


class CoffreEnvironnement:
    """Lecture seule : variable d'environnement au nom du secret en majuscules."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Coffre": "0.1.0"}
    inscriptible = False

    def lire(self, nom: str) -> str | None:
        return os.environ.get(nom.upper()) or None

    def ecrire(self, nom: str, valeur: str) -> None:
        raise PermissionError("Les variables d'environnement ne s'écrivent pas depuis Estran.")

    def supprimer(self, nom: str) -> None:
        return None


class _Trousseau(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


def trousseau_utilisable() -> bool:
    """Vrai si ``keyring`` trouve un vrai trousseau (pas le repli « échec » ni « nul »)."""
    try:
        import keyring
        from keyring.backends import fail
    except Exception:  # bibliothèque absente ou cassée : repli fichier
        return False
    try:
        trousseau = keyring.get_keyring()
    except Exception:
        return False
    nom = type(trousseau).__module__
    if isinstance(trousseau, fail.Keyring) or nom.startswith("keyring.backends.null"):
        return False
    with contextlib.suppress(Exception):
        return float(getattr(trousseau, "priority", 0)) > 0
    return False


class CoffreTrousseau:
    """Trousseau du système par ``keyring`` (service ``estran``, compte = nom du secret)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Coffre": "0.1.0"}
    inscriptible = True

    def __init__(self, trousseau: _Trousseau | None = None) -> None:
        if trousseau is None:
            import keyring

            trousseau = keyring.get_keyring()
        self._trousseau = trousseau

    def lire(self, nom: str) -> str | None:
        try:
            return self._trousseau.get_password(SERVICE, nom) or None
        except Exception:  # trousseau verrouillé ou indisponible : on passe au suivant
            return None

    def ecrire(self, nom: str, valeur: str) -> None:
        self._trousseau.set_password(SERVICE, nom, valeur)

    def supprimer(self, nom: str) -> None:
        with contextlib.suppress(Exception):
            self._trousseau.delete_password(SERVICE, nom)


class CoffreFichier:
    """Repli sans trousseau : ``coffre.json`` lisible par le seul compte qui fait tourner Estran.

    Le fichier n'est pas chiffré (une clé posée à côté n'apporterait rien) ; il est protégé par
    les droits du système de fichiers et n'est jamais exporté.
    """

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Coffre": "0.1.0"}
    inscriptible = True

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        self._verrou = threading.Lock()

    def _lire_tout(self) -> dict[str, str]:
        try:
            donnees: Any = json.loads(self.chemin.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(donnees, dict):
            return {}
        return {str(k): str(v) for k, v in donnees.items()}

    def _ecrire_tout(self, secrets: dict[str, str]) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self.chemin.with_name(self.chemin.name + ".tmp")
        descripteur = os.open(provisoire, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            json.dump(secrets, flux, ensure_ascii=False, indent=1, sort_keys=True)
        with contextlib.suppress(OSError):  # Windows : droits hérités du profil
            provisoire.chmod(0o600)
        provisoire.replace(self.chemin)

    def lire(self, nom: str) -> str | None:
        with self._verrou:
            return self._lire_tout().get(nom) or None

    def ecrire(self, nom: str, valeur: str) -> None:
        with self._verrou:
            secrets = self._lire_tout()
            secrets[nom] = valeur
            self._ecrire_tout(secrets)

    def supprimer(self, nom: str) -> None:
        with self._verrou:
            secrets = self._lire_tout()
            if secrets.pop(nom, None) is not None:
                self._ecrire_tout(secrets)


class CoffreCompose:
    """Lit dans chaque coffre, dans l'ordre ; écrit dans le premier inscriptible."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Coffre": "0.1.0"}

    def __init__(self, coffres: Sequence[Coffre]) -> None:
        if not coffres:
            raise ValueError("Au moins un coffre est nécessaire.")
        self.coffres = list(coffres)

    @property
    def inscriptible(self) -> bool:
        return any(getattr(c, "inscriptible", True) for c in self.coffres)

    @property
    def emplacement(self) -> str:
        """Où vont les écritures, en clair pour l'interface."""
        for coffre in self.coffres:
            if isinstance(coffre, CoffreTrousseau):
                return "trousseau du système"
            if isinstance(coffre, CoffreFichier):
                return f"fichier {coffre.chemin}"
        return "aucun (variables d'environnement seulement)"

    def lire(self, nom: str) -> str | None:
        for coffre in self.coffres:
            valeur = coffre.lire(nom)
            if valeur:
                return valeur
        return None

    def ecrire(self, nom: str, valeur: str) -> None:
        for coffre in self.coffres:
            if getattr(coffre, "inscriptible", True):
                coffre.ecrire(nom, valeur)
                return
        raise PermissionError("Aucun coffre inscriptible : définissez la variable d'environnement.")

    def supprimer(self, nom: str) -> None:
        for coffre in self.coffres:
            coffre.supprimer(nom)


def coffre_par_defaut(racine: Path | None) -> CoffreCompose:
    """Environnement, puis trousseau s'il est utilisable, sinon fichier dans ``racine``."""
    coffres: list[Coffre] = [CoffreEnvironnement()]
    if os.environ.get(VARIABLE_MODE, "").lower() != "fichier" and trousseau_utilisable():
        coffres.append(CoffreTrousseau())
    if racine is not None:
        coffres.append(CoffreFichier(racine / NOM_FICHIER))
    return CoffreCompose(coffres)


_coffre: CoffreCompose | None = None
_verrou_global = threading.Lock()


def definir_coffre(coffre: CoffreCompose | None) -> None:
    """Coffre du processus (tests, superviseur, CLI)."""
    global _coffre
    with _verrou_global:
        _coffre = coffre


def installer_coffre(racine: Path) -> CoffreCompose:
    """Installe le coffre par défaut d'une installation dont les données sont sous ``racine``."""
    coffre = coffre_par_defaut(racine)
    definir_coffre(coffre)
    return coffre


def coffre_du_processus() -> CoffreCompose:
    """Le coffre installé ; à défaut, environnement et trousseau (sans repli fichier)."""
    global _coffre
    with _verrou_global:
        if _coffre is None:
            _coffre = coffre_par_defaut(None)
        return _coffre


def lire_secret(nom: str) -> str | None:
    """Valeur du secret ``nom`` dans le coffre du processus, ``None`` s'il est absent."""
    if not nom:
        return None
    return coffre_du_processus().lire(nom)

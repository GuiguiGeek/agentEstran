"""Outils communs aux contrats : version, registre et compatibilité."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

T = TypeVar("T", bound=type[Any])


@dataclass(frozen=True)
class Contrat:
    """Identité d'un contrat : son nom et sa version sémantique."""

    nom: str
    version: str

    @property
    def majeure(self) -> int:
        return int(self.version.split(".")[0])


#: Registre de tous les contrats déclarés, indexé par nom.
CONTRATS: dict[str, Contrat] = {}


def contrat(nom: str, version: str) -> Callable[[T], T]:
    """Déclare un protocole comme contrat versionné et l'inscrit au registre."""

    def decorer(cls: T) -> T:
        if nom in CONTRATS:
            raise ValueError(f"Contrat déjà déclaré : {nom}")
        info = Contrat(nom=nom, version=version)
        cls.__contrat__ = info
        CONTRATS[nom] = info
        return cls

    return decorer


def version_compatible(attendue: str, fournie: str) -> bool:
    """Compatibilité sémantique : même version majeure, mineure fournie >= attendue."""
    a_maj, a_min, *_ = (int(p) for p in attendue.split("."))
    f_maj, f_min, *_ = (int(p) for p in fournie.split("."))
    return a_maj == f_maj and f_min >= a_min

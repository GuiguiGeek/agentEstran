"""Chargeur de modules et de plugins (ET-PLG-01, ET-PLG-02).

Les implémentations, y compris celles livrées avec Estran, sont déclarées par points
d'entrée Python dans le groupe ``estran.modules``. Le chargeur vérifie qu'elles
respectent la version du contrat attendue avant de les instancier.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any

from estran.interfaces.base import Contrat, version_compatible
from estran.interfaces.erreurs import ErreurConfiguration

GROUPE_POINTS_ENTREE = "estran.modules"


@dataclass(frozen=True)
class ModuleDisponible:
    nom: str
    cible: str


def lister_modules() -> list[ModuleDisponible]:
    """Liste les implémentations déclarées par Estran et par les plugins installés."""
    return sorted(
        (
            ModuleDisponible(nom=ep.name, cible=ep.value)
            for ep in entry_points(group=GROUPE_POINTS_ENTREE)
        ),
        key=lambda m: m.nom,
    )


def verifier_compatibilite(contrat: Contrat, classe: type[Any]) -> None:
    """Refuse une implémentation qui déclare une version de contrat incompatible."""
    declare: dict[str, str] = getattr(classe, "__contrats_implementes__", {})
    fournie = declare.get(contrat.nom)
    if fournie is None:
        raise ErreurConfiguration(
            f"{classe.__qualname__} ne déclare pas implémenter le contrat {contrat.nom}."
        )
    if not version_compatible(contrat.version, fournie):
        raise ErreurConfiguration(
            f"{classe.__qualname__} implémente {contrat.nom} {fournie}, "
            f"incompatible avec la version attendue {contrat.version}."
        )


def charger(nom: str, contrat: Contrat) -> type[Any]:
    """Charge l'implémentation ``nom`` et vérifie sa compatibilité avec ``contrat``."""
    for ep in entry_points(group=GROUPE_POINTS_ENTREE):
        if ep.name == nom:
            classe = ep.load()
            if not isinstance(classe, type):
                raise ErreurConfiguration(f"Le point d'entrée {nom} ne désigne pas une classe.")
            verifier_compatibilite(contrat, classe)
            return classe
    raise ErreurConfiguration(f"Module introuvable : {nom}. Est-il installé ?")

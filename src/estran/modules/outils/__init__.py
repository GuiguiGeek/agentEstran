"""Outils de base, plugins d'outils et serveurs MCP (EF-OUT-03, 04, 07 ; ADR 0023).

Un outil est un point d'entrée ``outil.<nom>`` du groupe ``estran.modules`` qui désigne une
classe respectant le contrat ``Outil`` : les outils livrés avec Estran sont déclarés ainsi,
exactement comme ceux d'un plugin, sans toucher au cœur (EF-OUT-07). La classe reçoit les
ressources si elle a une méthode de classe ``creer(ressources)`` ou si elle dérive de
:class:`OutilBase` ; sinon elle est construite sans argument.
"""

from __future__ import annotations

from collections.abc import Iterable
from importlib.metadata import entry_points
from typing import Any

from estran.core.chargeur import GROUPE_POINTS_ENTREE, verifier_compatibilite
from estran.core.evenements import signaler
from estran.core.outils import CatalogueOutils
from estran.interfaces.base import CONTRATS
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.outils import Outil
from estran.interfaces.types import StatutEvenement
from estran.modules.outils.base import MissionSousAgent, OutilBase, RessourcesOutils, SourceRag
from estran.modules.outils.execution import ExecuterCode, ExecuterCommande
from estran.modules.outils.fichiers import (
    ChercherFichiers,
    EcrireFichier,
    LireFichier,
    ListerDossier,
    SupprimerFichier,
)
from estran.modules.outils.git import (
    GitEnregistrer,
    GitEtat,
    GitIntegrer,
    GitPreparer,
    GitPublier,
)
from estran.modules.outils.internes import (
    ChercherDocuments,
    CreerCarte,
    EnvoyerMessageAgent,
    ListerCartes,
    NotifierProprietaire,
)
from estran.modules.outils.web import ChercherWeb, LirePage

__all__ = [
    "PREFIXE_OUTIL",
    "ChercherDocuments",
    "ChercherFichiers",
    "ChercherWeb",
    "CreerCarte",
    "EcrireFichier",
    "EnvoyerMessageAgent",
    "ExecuterCode",
    "ExecuterCommande",
    "GitEnregistrer",
    "GitEtat",
    "GitIntegrer",
    "GitPreparer",
    "GitPublier",
    "LireFichier",
    "LirePage",
    "ListerCartes",
    "ListerDossier",
    "MissionSousAgent",
    "NotifierProprietaire",
    "OutilBase",
    "RessourcesOutils",
    "SourceRag",
    "SupprimerFichier",
    "construire_catalogue",
]

PREFIXE_OUTIL = "outil."
_CONTRAT_OUTIL = CONTRATS["Outil"]


def _instancier(classe: type[Any], ressources: RessourcesOutils) -> Any | None:
    """Instance prête, ou ``None`` si l'outil n'a pas ce qu'il lui faut ici."""
    disponible = getattr(classe, "disponible", None)
    if callable(disponible) and not disponible(ressources):
        return None
    creer = getattr(classe, "creer", None)
    if callable(creer):
        return creer(ressources)
    if issubclass(classe, OutilBase):
        return classe(ressources)
    return classe()


def construire_catalogue(
    ressources: RessourcesOutils,
    supplementaires: Iterable[Outil] = (),
    *,
    origine_supplementaires: str = "estran",
) -> CatalogueOutils:
    """Catalogue de l'agent : outils déclarés par points d'entrée (Estran d'abord, puis les
    plugins), puis ``supplementaires`` (outil ``rappel`` de la mémoire, outils MCP)."""
    catalogue = CatalogueOutils(ressources.systeme)
    points = sorted(
        (
            ep
            for ep in entry_points(group=GROUPE_POINTS_ENTREE)
            if ep.name.startswith(PREFIXE_OUTIL)
        ),
        key=lambda ep: (not ep.value.startswith("estran."), ep.name),
    )
    for ep in points:
        origine = (
            "estran"
            if ep.value.startswith("estran.")
            else f"plugin:{ep.dist.name if ep.dist else ep.value}"
        )
        try:
            classe = ep.load()
            if not isinstance(classe, type):
                raise ErreurConfiguration(f"{ep.value} ne désigne pas une classe.")
            verifier_compatibilite(_CONTRAT_OUTIL, classe)
            outil = _instancier(classe, ressources)
        except Exception as exc:  # un plugin cassé ne doit pas empêcher l'agent de tourner
            signaler("outils.refus", outil=ep.name, erreur=str(exc), statut=StatutEvenement.ERREUR)
            catalogue.refuser(ep.name.removeprefix(PREFIXE_OUTIL), origine, str(exc))
            continue
        if outil is not None:
            catalogue.ajouter(outil, origine)
    for outil in supplementaires:
        description = outil.decrire()
        catalogue.ajouter(outil, str(description.get("origine") or origine_supplementaires))
    return catalogue

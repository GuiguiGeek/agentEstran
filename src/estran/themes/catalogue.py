"""Découverte et chargement des thèmes.

Un thème est un dossier (ET-THM-01) :

    mon-theme/
      theme.json              manifeste : nom, mode, licence, provenance des assets
      jetons.tokens.json      jetons au format Design Tokens
      assets/                 polices, images, sons (facultatif)

Sources, de la moins à la plus prioritaire en cas d'identifiant en double : thèmes livrés avec
Estran, thèmes fournis par des plugins (point d'entrée ``estran.themes`` : une fonction sans
argument qui renvoie le dossier contenant ses thèmes, EF-THM-12), thèmes de l'utilisateur
(dossier ``themes/`` des données, versionné dans le dépôt d'état).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from estran.themes.jetons import ErreurJetons, Jeton, aplatir, fusionner, resoudre
from estran.themes.modele import Manifeste, Mode

__all__ = [
    "BASE_PAR_MODE",
    "DOSSIER_COUCHES",
    "DOSSIER_LIVRES",
    "Catalogue",
    "ErreurTheme",
    "Theme",
    "charger_couche",
    "charger_theme",
]

DOSSIER_LIVRES = Path(__file__).parent / "livres"
DOSSIER_COUCHES = Path(__file__).parent / "couches"
GROUPE_PLUGINS = "estran.themes"
MANIFESTE = "theme.json"
JETONS = "jetons.tokens.json"
BASE_PAR_MODE = {Mode.CLAIR: "estran-clair", Mode.SOMBRE: "estran-sombre"}


class ErreurTheme(ValueError):
    """Thème illisible : dossier, fichier et correction attendue."""


@dataclass(frozen=True)
class Theme:
    manifeste: Manifeste
    dossier: Path
    jetons_propres: Mapping[str, Jeton]
    jetons: Mapping[str, Jeton] = field(default_factory=dict)
    """Jetons complets : chaîne d'héritage fusionnée puis alias résolus."""

    @property
    def id(self) -> str:
        return self.manifeste.id


def _lire_json(fichier: Path) -> Any:
    try:
        return json.loads(fichier.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ErreurTheme(f"{fichier} : fichier absent") from exc
    except json.JSONDecodeError as exc:
        raise ErreurTheme(f"{fichier}, ligne {exc.lineno} : JSON invalide ({exc.msg})") from exc


def charger_couche(fichier: Path) -> dict[str, Jeton]:
    """Lit un fichier de jetons partiel (couche d'adaptation ou palette)."""
    donnees = _lire_json(fichier)
    if not isinstance(donnees, dict):
        raise ErreurTheme(f"{fichier} : objet JSON attendu")
    try:
        return aplatir(donnees)
    except ErreurJetons as exc:
        raise ErreurTheme(f"{fichier} : {exc}") from exc


def charger_theme(dossier: Path) -> Theme:
    """Lit un dossier de thème, sans résoudre l'héritage (voir :class:`Catalogue`)."""
    brut = _lire_json(dossier / MANIFESTE)
    try:
        manifeste = Manifeste.model_validate(brut)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(racine)'} : {e['msg']}" for e in exc.errors()
        )
        raise ErreurTheme(f"{dossier / MANIFESTE} : {details}") from exc
    if manifeste.id != dossier.name:
        raise ErreurTheme(
            f"{dossier / MANIFESTE} : l'id {manifeste.id!r} doit être le nom du dossier "
            f"({dossier.name!r})"
        )
    for asset in manifeste.assets:
        if not (dossier / asset.fichier).is_file():
            raise ErreurTheme(f"{dossier} : asset déclaré mais absent : {asset.fichier}")
    return Theme(manifeste, dossier, charger_couche(dossier / JETONS))


def _dossiers_plugins() -> Iterable[Path]:
    for ep in entry_points(group=GROUPE_PLUGINS):
        fournisseur = ep.load()
        yield Path(fournisseur())


class Catalogue:
    """Ensemble des thèmes disponibles, héritage résolu."""

    def __init__(self, dossiers: Iterable[Path] | None = None, *, plugins: bool = True) -> None:
        sources = [DOSSIER_LIVRES]
        if plugins:
            sources.extend(_dossiers_plugins())
        sources.extend(dossiers or [])
        self._bruts: dict[str, Theme] = {}
        for source in sources:
            if not source.is_dir():
                continue
            for dossier in sorted(p for p in source.iterdir() if (p / MANIFESTE).is_file()):
                theme = charger_theme(dossier)
                self._bruts[theme.id] = theme
        self._resolus: dict[str, Theme] = {}

    def ids(self) -> list[str]:
        return sorted(self._bruts)

    def __contains__(self, identifiant: object) -> bool:
        return identifiant in self._bruts

    def _chaine(self, identifiant: str) -> list[Theme]:
        chaine: list[Theme] = []
        courant: str | None = identifiant
        while courant is not None:
            if courant not in self._bruts:
                raise ErreurTheme(f"thème inconnu : {courant!r} (disponibles : {self.ids()})")
            theme = self._bruts[courant]
            if theme in chaine:
                raise ErreurTheme(f"héritage circulaire : {[t.id for t in chaine]}")
            chaine.append(theme)
            parent = theme.manifeste.herite_de
            if parent is None and theme.id not in BASE_PAR_MODE.values():
                parent = BASE_PAR_MODE[theme.manifeste.mode]
            courant = parent
        return list(reversed(chaine))

    def theme(self, identifiant: str) -> Theme:
        if identifiant not in self._resolus:
            chaine = self._chaine(identifiant)
            fusion = fusionner(*(t.jetons_propres for t in chaine))
            try:
                jetons = resoudre(fusion)
            except ErreurJetons as exc:
                raise ErreurTheme(f"thème {identifiant} : {exc}") from exc
            brut = self._bruts[identifiant]
            self._resolus[identifiant] = Theme(
                brut.manifeste, brut.dossier, brut.jetons_propres, jetons
            )
        return self._resolus[identifiant]

    def themes(self) -> list[Theme]:
        return [self.theme(i) for i in self.ids()]

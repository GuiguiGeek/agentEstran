"""Modèles de données des thèmes : manifeste, réglages d'adaptation et ``interface.yaml``."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from estran.interfaces.erreurs import ErreurConfiguration

__all__ = [
    "Asset",
    "ConfigInterface",
    "Manifeste",
    "Mode",
    "PaletteGraphiques",
    "Preference",
    "ReglagesAdaptation",
    "RevueOriginalite",
    "charger_config_interface",
    "schema_interface",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mode(StrEnum):
    CLAIR = "clair"
    SOMBRE = "sombre"


class Asset(Strict):
    """Élément graphique, sonore ou typographique d'un thème (EF-THM-05, ET-THM-01)."""

    fichier: str = Field(pattern=r"^assets/[A-Za-z0-9._/-]+$")
    nature: Literal["police", "image", "son"]
    provenance: str = Field(min_length=3, description="Créé pour Estran, ou URL de la source")
    licence: str = Field(min_length=2, description="Identifiant SPDX, ex. OFL-1.1, CC-BY-4.0")
    auteur: str = Field(min_length=1)


class RevueOriginalite(Strict):
    """Revue d'originalité d'un thème inspiré de la pop culture (ET-THM-08)."""

    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    relecteur: str
    inspiration: str = Field(description="Genre ou époque évoqués, jamais une œuvre précise")
    elements_verifies: list[str] = Field(min_length=1)
    conclusion: str


class Manifeste(Strict):
    """Fichier ``theme.json`` : identité, mode, provenance des assets et décorations."""

    format: Literal[1] = 1
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    nom: str = Field(min_length=1, max_length=60)
    description: str = ""
    version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    auteur: str = "Estran"
    licence: str = "Apache-2.0"
    mode: Mode
    herite_de: str | None = Field(
        default=None, description="Thème parent ; par défaut le thème de base du même mode"
    )
    pop_culture: bool = False
    assets: list[Asset] = Field(default_factory=list)
    decorations: dict[str, str] = Field(
        default_factory=dict,
        description="Valeurs CSS décoratives (motifs de fond) ; masquées si l'utilisateur "
        "désactive les décorations, ignorées par les technologies d'assistance",
    )
    revue_originalite: RevueOriginalite | None = None


class Preference(StrEnum):
    """Suivre le système, ou forcer un choix."""

    SYSTEME = "systeme"
    REDUITES = "reduites"
    NORMALES = "normales"


class PaletteGraphiques(StrEnum):
    THEME = "theme"
    PROTANOPIE = "protanopie"
    DEUTERANOPIE = "deuteranopie"
    TRITANOPIE = "tritanopie"
    ACHROMATOPSIE = "achromatopsie"


class ReglagesAdaptation(Strict):
    """Réglages d'adaptation visuelle, prioritaires sur tout thème (EF-THM-07, EF-THM-09).

    Une valeur ``None`` laisse la main au thème ; toute autre valeur l'emporte toujours.
    """

    taille_texte: int = Field(default=100, ge=100, le=200, description="En %, jusqu'à 200 %")
    focus_epaisseur: float | None = Field(default=None, ge=2, le=10, description="En px")
    focus_decalage: float | None = Field(default=None, ge=0, le=10, description="En px")
    curseur_agrandi: bool = False
    interlignage: float | None = Field(default=None, ge=1.5, le=3.0)
    espacement_lettres: float | None = Field(default=None, ge=0, le=0.4, description="En em")
    espacement_mots: float | None = Field(default=None, ge=0, le=1.0, description="En em")
    espacement_paragraphes: float | None = Field(
        default=None, ge=0, le=4.0, description="En multiple de la taille du texte"
    )
    police: Literal["theme", "lisibilite", "dyslexie"] = "theme"
    schema_couleurs: Literal["systeme", "clair", "sombre"] = "systeme"
    contraste: Literal["systeme", "normal", "eleve"] = "systeme"
    sombre_attenue: bool = Field(
        default=False, description="Mode sombre à luminance réduite (moins éblouissant)"
    )
    animations: Preference = Preference.SYSTEME
    transparences: Preference = Preference.SYSTEME
    palette_graphiques: PaletteGraphiques = PaletteGraphiques.THEME
    decorations: bool = True
    sons: bool = Field(default=False, description="Sons d'interface, coupés par défaut")


class Actualisation(Strict):
    """Fréquences d'actualisation de l'interface, en secondes (ADR 0053)."""

    flux_s: float = Field(
        default=1.0, ge=0.2, le=10, description="Relève des nouveautés pour le flux en direct"
    )
    tableau_de_bord_s: int = Field(default=15, ge=2, le=3600)
    agents_s: int = Field(default=15, ge=2, le=3600)
    machine_s: int = Field(default=15, ge=2, le=3600)
    planification_s: int = Field(default=60, ge=2, le=3600)
    observation_s: int = Field(default=30, ge=2, le=3600)


class Voix(Strict):
    """Dialogue vocal (ADR 0062) : dictée par un serveur Whisper local, lecture par les voix
    du système. Rien ne part sur Internet sauf si le navigateur le fait lui-même."""

    transcription_adresse: str | None = Field(
        default=None,
        description=(
            "Adresse du serveur de transcription local, par exemple "
            "http://127.0.0.1:8178/inference (whisper.cpp) ; vide : reconnaissance du "
            "navigateur si elle existe"
        ),
    )
    transcription_format: Literal["whisper.cpp", "openai"] = Field(
        default="whisper.cpp",
        description="« openai » pour un serveur compatible /v1/audio/transcriptions",
    )
    transcription_modele: str = Field(
        default="whisper-1", description="Nom du modèle, pour le format « openai »"
    )
    langue: str = Field(default="fr", description="Langue parlée (code ISO, ex. fr)")
    lecture_auto: bool = Field(
        default=False, description="Lire les réponses à voix haute dès qu'elles arrivent"
    )
    vitesse: float = Field(default=1.0, ge=0.5, le=2.0, description="Vitesse de lecture")
    voix: str | None = Field(default=None, description="Nom de la voix du système ; vide : auto")


class ConfigInterface(Strict):
    """Contenu de ``interface.yaml`` (rechargé à chaud)."""

    version_format: int = 1
    theme: str = Field(
        default="systeme",
        description="Identifiant du thème, ou « systeme » pour suivre le clair/sombre du système",
    )
    langue: str = "fr"
    reglages: ReglagesAdaptation = Field(default_factory=ReglagesAdaptation)
    actualisation: Actualisation = Field(default_factory=Actualisation)
    voix: Voix = Field(default_factory=Voix)


def charger_config_interface(fichier: Path) -> ConfigInterface:
    """Lit ``interface.yaml`` ; fichier absent = valeurs par défaut (thème du système)."""
    if not fichier.is_file():
        return ConfigInterface()
    try:
        donnees: Any = yaml.safe_load(fichier.read_text(encoding="utf-8")) or {}
        return ConfigInterface.model_validate(donnees)
    except yaml.YAMLError as exc:
        raise ErreurConfiguration(f"{fichier} : YAML invalide ({exc})") from exc
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])} : {e['msg']}" for e in exc.errors()
        )
        raise ErreurConfiguration(f"{fichier} : {details}") from exc


def schema_interface() -> dict[str, Any]:
    """Schéma JSON publié de ``interface.yaml`` (ET-CFG-01)."""
    return ConfigInterface.model_json_schema()

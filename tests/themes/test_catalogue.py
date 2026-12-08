"""Catalogue : thèmes de l'utilisateur, plugins et erreurs de chargement (EF-THM-02, 12)."""

import json
import shutil
from pathlib import Path

import pytest

from estran.themes import catalogue as module_catalogue
from estran.themes.catalogue import DOSSIER_LIVRES, Catalogue, ErreurTheme
from estran.themes.jetons import couleur


def _theme_utilisateur(racine: Path, identifiant: str = "mon-theme", **manifeste: object) -> Path:
    dossier = racine / identifiant
    dossier.mkdir(parents=True)
    contenu = {"format": 1, "id": identifiant, "nom": "Mon thème", "mode": "clair", **manifeste}
    (dossier / "theme.json").write_text(json.dumps(contenu), encoding="utf-8")
    jetons = {"couleur": {"$type": "color", "accent": {"$value": "#7a1fa2"}}}
    (dossier / "jetons.tokens.json").write_text(json.dumps(jetons), encoding="utf-8")
    return dossier


def test_theme_utilisateur_herite_de_la_base(tmp_path: Path) -> None:
    _theme_utilisateur(tmp_path)
    cat = Catalogue([tmp_path], plugins=False)
    theme = cat.theme("mon-theme")
    assert couleur(theme.jetons["couleur.accent"]).hex == "#7a1fa2"
    assert couleur(theme.jetons["couleur.fond"]).hex == "#f6f4ee"


def test_duplication_d_un_theme_livre(tmp_path: Path) -> None:
    """EF-THM-02 : dupliquer = copier le dossier et changer l'id."""
    copie = tmp_path / "ma-borne"
    shutil.copytree(DOSSIER_LIVRES / "borne-arcade", copie)
    manifeste = json.loads((copie / "theme.json").read_text("utf-8"))
    manifeste["id"] = "ma-borne"
    (copie / "theme.json").write_text(json.dumps(manifeste), encoding="utf-8")
    assert "ma-borne" in Catalogue([tmp_path], plugins=False)


def test_theme_fourni_par_un_plugin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """EF-THM-12 : point d'entrée ``estran.themes``."""
    _theme_utilisateur(tmp_path, "theme-plugin")

    class PointEntree:
        def load(self) -> object:
            return lambda: tmp_path

    monkeypatch.setattr(module_catalogue, "entry_points", lambda group: [PointEntree()])
    assert "theme-plugin" in Catalogue()


def test_id_different_du_dossier_refuse(tmp_path: Path) -> None:
    dossier = _theme_utilisateur(tmp_path)
    dossier.rename(tmp_path / "autre-nom")
    with pytest.raises(ErreurTheme, match="nom du dossier"):
        Catalogue([tmp_path], plugins=False)


def test_heritage_circulaire_detecte(tmp_path: Path) -> None:
    _theme_utilisateur(tmp_path, "aa", herite_de="bb")
    _theme_utilisateur(tmp_path, "bb", herite_de="aa")
    with pytest.raises(ErreurTheme, match="circulaire"):
        Catalogue([tmp_path], plugins=False).theme("aa")


def test_asset_declare_mais_absent(tmp_path: Path) -> None:
    asset = {
        "fichier": "assets/fond.svg",
        "nature": "image",
        "provenance": "Créé pour Estran",
        "licence": "CC-BY-4.0",
        "auteur": "Moi",
    }
    _theme_utilisateur(tmp_path, assets=[asset])
    with pytest.raises(ErreurTheme, match="asset déclaré mais absent"):
        Catalogue([tmp_path], plugins=False)


def test_manifeste_invalide_explique(tmp_path: Path) -> None:
    _theme_utilisateur(tmp_path, mode="fluo")
    with pytest.raises(ErreurTheme, match="mode"):
        Catalogue([tmp_path], plugins=False)


def test_theme_inconnu() -> None:
    with pytest.raises(ErreurTheme, match="inconnu"):
        Catalogue(plugins=False).theme("absent")

"""Fichier interface.yaml, schéma publié et commandes ``estran theme``."""

import json
from pathlib import Path

import pytest

from estran.cli import main
from estran.interfaces import ErreurConfiguration
from estran.themes.modele import charger_config_interface, schema_interface

RACINE = Path(__file__).resolve().parents[2]


def test_interface_livree_valide() -> None:
    config = charger_config_interface(RACINE / "config" / "interface.yaml")
    assert config.theme == "systeme"
    assert config.reglages.sons is False


def test_reglage_hors_limites_refuse(tmp_path: Path) -> None:
    fichier = tmp_path / "interface.yaml"
    fichier.write_text("reglages:\n  taille_texte: 300\n", encoding="utf-8")
    with pytest.raises(ErreurConfiguration, match="taille_texte"):
        charger_config_interface(fichier)


def test_le_schema_publie_est_a_jour() -> None:
    publie = json.loads(
        (RACINE / "config" / "schemas" / "interface.schema.json").read_text("utf-8")
    )
    assert publie == schema_interface(), (
        "Regénérer : uv run estran theme schema > config/schemas/interface.schema.json"
    )


def test_cli_lister_et_verifier(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["theme", "lister"]) == 0
    assert "terminal-phosphore" in capsys.readouterr().out
    assert main(["theme", "verifier", "odyssee-stellaire"]) == 0
    assert "Conforme" in capsys.readouterr().out


def test_cli_verifier_un_dossier_non_conforme(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dossier = tmp_path / "pale"
    dossier.mkdir()
    (dossier / "theme.json").write_text(
        json.dumps({"id": "pale", "nom": "Pâle", "mode": "clair"}), encoding="utf-8"
    )
    jetons = {"couleur": {"$type": "color", "texte": {"$value": "#c8c8c8"}}}
    (dossier / "jetons.tokens.json").write_text(json.dumps(jetons), encoding="utf-8")
    assert main(["theme", "verifier", str(dossier), "--corriger"]) == 1
    sortie = capsys.readouterr().out
    assert "THM-CONTRASTE" in sortie
    assert "Après correction automatique : Conforme" in sortie


def test_cli_compiler_et_apercu(tmp_path: Path) -> None:
    css = tmp_path / "theme.css"
    assert (
        main(
            [
                "theme",
                "compiler",
                "--config",
                str(RACINE / "config" / "interface.yaml"),
                "--sortie",
                str(css),
            ]
        )
        == 0
    )
    assert "--estran-couleur-fond" in css.read_text("utf-8")
    galerie = tmp_path / "galerie.html"
    assert main(["theme", "apercu", "--sortie", str(galerie)]) == 0
    html = galerie.read_text("utf-8")
    assert '<html lang="fr">' in html
    assert html.count("<table>") >= 8

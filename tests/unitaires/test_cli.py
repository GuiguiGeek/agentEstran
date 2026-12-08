from pathlib import Path

import pytest

from estran.cli import main

RACINE = Path(__file__).resolve().parents[2]


def test_verifier_la_config_livree(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["config", "verifier", "--fichier", str(RACINE / "config" / "estran.yaml")])
    assert code == 0
    assert "Configuration valide" in capsys.readouterr().out


def test_config_invalide_renvoie_une_erreur(tmp_path: Path) -> None:
    fichier = tmp_path / "estran.yaml"
    fichier.write_text("api:\n  port: -1\n", encoding="utf-8")
    assert main(["config", "verifier", "--fichier", str(fichier)]) == 1


def test_modules_liste_la_plateforme_par_defaut(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["modules"]) == 0
    assert "plateforme.defaut" in capsys.readouterr().out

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


def test_donnees_initialiser_puis_etat(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = tmp_path / "donnees"
    assert main(["donnees", "initialiser", "--racine", str(racine), "--agent", "principal"]) == 0
    assert (racine / "agents" / "principal" / "agent.db").is_file()
    capsys.readouterr()
    assert main(["donnees", "etat", "--racine", str(racine)]) == 0
    sortie = capsys.readouterr().out
    # commun.db, telemetrie.db et agent.db
    assert sortie.count("à jour") == 3


def test_donnees_nom_d_agent_invalide(tmp_path: Path) -> None:
    assert main(["donnees", "initialiser", "--racine", str(tmp_path), "--agent", "../x"]) == 1


def _args_modeles(*action: str) -> list[str]:
    config = RACINE / "config"
    return ["modeles", "--modeles", str(config / "modeles.yaml"),
            "--roles", str(config / "roles.yaml"), *action]  # fmt: skip


def test_modeles_verifier(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_args_modeles("verifier")) == 0
    assert "Registre valide" in capsys.readouterr().out


def test_modeles_lister(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_args_modeles("lister")) == 0
    assert "claude-standard" in capsys.readouterr().out


def test_modeles_tester_un_nom_inconnu(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_args_modeles("tester", "inexistant")) == 1
    assert "Modèles connus" in capsys.readouterr().err


def test_modeles_registre_invalide(tmp_path: Path) -> None:
    fichier = tmp_path / "modeles.yaml"
    fichier.write_text("modeles: []\n", encoding="utf-8")
    assert main(["modeles", "--modeles", str(fichier), "verifier"]) == 1

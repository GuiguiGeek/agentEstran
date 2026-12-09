"""Commande ``estran proactif`` : vérification, historique des sessions, schéma."""

import json
from pathlib import Path

import pytest

from estran.cli import main

CONFIG = """
budget_quotidien: {cout: 0.5}
agents:
  muet: {actif: false}
projets:
  site:
    themes:
      - Nouveautés d'Astro
      - sujet: RGAA
        sources: [https://accessibilite.numerique.gouv.fr/]
"""


def test_cli_proactif(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fichier = tmp_path / "proactif.yaml"
    fichier.write_text(CONFIG, encoding="utf-8")
    agents = tmp_path / "agents.yaml"
    agents.write_text("agents: {veilleur: {role: veille}}\n", encoding="utf-8")
    options = ["--racine", str(tmp_path / "donnees"), "--proactif", str(fichier),
               "--agents", str(agents)]  # fmt: skip
    assert main(["proactif", *options, "verifier"]) == 0
    sortie = capsys.readouterr().out
    assert "principal : 2 thème(s)" in sortie and "[site] RGAA" in sortie
    assert "veilleur : 2 thème(s)" in sortie and "muet : aucun thème" in sortie
    assert main(["proactif", *options, "sessions"]) == 0
    sortie = capsys.readouterr().out
    assert "sur 0.5000" in sortie and "Aucune session." in sortie
    assert main(["proactif", *options, "sessions", "--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["sessions"] == [] and donnees["jour"]["plafond"]["cout"] == 0.5
    fichier.write_text("categories: [ecriture]\n", encoding="utf-8")
    assert main(["proactif", *options, "verifier"]) == 1
    assert "lecture seule" in capsys.readouterr().err
    assert main(["proactif", "schema"]) == 0
    assert "ConfigProactif" in capsys.readouterr().out

"""Commande ``estran planification`` (EF-BUD-05 : le coût mensuel est affiché)."""

import json
from pathlib import Path

import pytest

from estran.cli import main

CONFIG = """
declencheurs:
  revue:
    type: cron
    cron: "0 8 * * mon-fri"
    fuseau: Europe/Paris
    agent: principal
    cout_carte: 0.1
    carte: {projet: veille, titre: "Revue {date}"}
  depot:
    type: webhook
    secret: webhook_essai
    agent: principal
    carte: {projet: site, titre: "Commit"}
"""


def test_cli_planification(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                           monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    fichier = tmp_path / "planification.yaml"
    fichier.write_text(CONFIG, encoding="utf-8")
    racine = ["--racine", str(tmp_path / "donnees"), "--planification", str(fichier)]
    assert main(["planification", *racine, "verifier"]) == 0
    assert "2 déclencheurs" in capsys.readouterr().out
    assert main(["donnees", "initialiser", "--racine", str(tmp_path / "donnees"),
                 "--agent", "principal"]) == 0  # fmt: skip
    capsys.readouterr()
    assert main(["planification", *racine, "lister"]) == 0
    sortie = capsys.readouterr().out
    assert "par mois" in sortie and "prochaine" in sortie
    assert main(["planification", *racine, "lister", "--json"]) == 0
    lignes = json.loads(capsys.readouterr().out)
    assert lignes[0]["estimation"]["cout_carte"] == 0.1
    assert main(["planification", *racine, "declencher", "revue", "--donnees", '{"a": 1}']) == 0
    assert "déposé" in capsys.readouterr().out
    assert main(["planification", *racine, "declencher", "absent"]) == 1
    corps = tmp_path / "corps.json"
    corps.write_text("{}", encoding="utf-8")
    assert main(["planification", *racine, "signer", "depot", str(corps)]) == 1
    monkeypatch.setenv("WEBHOOK_ESSAI", "cle")
    assert main(["planification", *racine, "signer", "depot", str(corps)]) == 0
    assert capsys.readouterr().out.startswith("sha256=")

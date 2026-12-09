"""Commandes « estran agents » et « estran forum » (lot 6)."""

import json
from pathlib import Path

import pytest

from estran.cli import main
from estran.core.multi_agents import ConfigAgents

RACINE = Path(__file__).parents[2]


def test_cfg_01_schema_agents_publie_a_jour() -> None:
    publie = json.loads((RACINE / "config" / "schemas" / "agents.schema.json").read_text("utf-8"))
    assert publie == ConfigAgents.model_json_schema(), (
        "Regénérer : uv run estran agents schema > config/schemas/agents.schema.json"
    )


def test_agents_verifier(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["agents", "--agents", str(RACINE / "config/agents.yaml"), "verifier"]) == 0
    assert "Profils valides" in capsys.readouterr().out


def test_forum_du_proprietaire(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = str(tmp_path / "d")
    options = ["--racine", racine, "--agents", str(RACINE / "config/agents.yaml")]
    assert main(["donnees", "initialiser", "--racine", racine, "--agent", "principal"]) == 0
    assert main(["agents", *options, "annuaire"]) == 0
    assert "principal : generaliste" in capsys.readouterr().out
    assert main(["forum", *options, "ecrire", "general", "Bonjour", "--a", "principal"]) == 0
    id_message = capsys.readouterr().out.split(":")[1].strip()
    assert main(["forum", *options, "epingler", id_message]) == 0
    assert main(["forum", *options, "moderer", id_message, "Hors", "sujet"]) == 0
    capsys.readouterr()
    assert main(["forum", *options, "lire", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["forum", *options, "lire", "--moderes", "--json"]) == 0
    (message,) = json.loads(capsys.readouterr().out)
    assert message["epingle"] and message["modere"] == "Hors sujet"
    assert message["auteur"] == "proprietaire" and message["destinataires"] == ["principal"]
    assert main(["forum", *options, "ecrire", "nulle-part", "x"]) == 1
    assert "Salon inconnu" in capsys.readouterr().err


def test_kanban_partage_et_delegations(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = str(tmp_path / "d")
    options = ["--racine", racine, "--agents", str(RACINE / "config/agents.yaml")]
    assert main(["donnees", "initialiser", "--racine", racine, "--agent", "principal"]) == 0
    assert main(["agents", *options, "partager", "Écrire la doc", "--projet", "Estran",
                 "--competences", "redaction"]) == 0  # fmt: skip
    id_carte = capsys.readouterr().out.split(":")[1].strip()
    assert main(["agents", *options, "partagees"]) == 0
    assert "[ouverte] P3 Estran : Écrire la doc ; compétences redaction" in capsys.readouterr().out
    assert main(["agents", *options, "retirer", id_carte]) == 0
    assert main(["agents", *options, "retirer", id_carte]) == 1
    capsys.readouterr()
    assert main(["agents", *options, "delegations"]) == 0
    assert "Aucune délégation." in capsys.readouterr().out

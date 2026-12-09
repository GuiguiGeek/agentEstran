"""Commandes « estran memoire » et « estran bible » (EF-MEM-07, EF-BIB-05, EF-BIB-06)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from estran.cli import main


def test_memoire_de_bout_en_bout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = ["--racine", str(tmp_path / "donnees")]
    assert main(["memoire", "ajouter", "Répondre en français.", *racine]) == 0
    ident = capsys.readouterr().out.strip()
    assert (
        main(
            [
                "memoire",
                "ajouter",
                "Base SQLite",
                "--etage",
                "projet",
                "--projet",
                "Estran",
                *racine,
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["memoire", "chercher", "francais", *racine]) == 0
    assert ident in capsys.readouterr().out
    assert main(["memoire", "modifier", ident, "--confiance", "0.5", *racine]) == 0
    assert json.loads(capsys.readouterr().out)["confiance"] == 0.5
    sortie = tmp_path / "souvenirs.jsonl"
    assert main(["memoire", "exporter", "--sortie", str(sortie), *racine]) == 0
    assert len(sortie.read_text("utf-8").splitlines()) == 2
    assert main(["memoire", "supprimer", ident, *racine]) == 0
    capsys.readouterr()
    assert main(["memoire", "lister", "--statut", "tous", *racine]) == 0
    assert ident not in capsys.readouterr().out
    assert main(["memoire", "validations", *racine]) == 0
    assert main(["memoire", "accepter", "inconnue", *racine]) == 1
    assert "introuvable" in capsys.readouterr().err


def test_bible_de_bout_en_bout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = ["--racine", str(tmp_path / "donnees")]
    assert main(["bible", "decider", "Estran", "Licence MIT", "--alternative", "GPL", *racine]) == 0
    premiere = capsys.readouterr().out.strip()
    assert (
        main(
            [
                "bible",
                "decider",
                "Estran",
                "Licence Apache 2.0",
                "--remplace",
                premiere,
                "--justification",
                "brevets",
                *racine,
            ]
        )
        == 0
    )
    seconde = capsys.readouterr().out.strip()
    assert main(["bible", "annoter", seconde, "Validé le 8 déc.", *racine]) == 0
    capsys.readouterr()
    sortie = tmp_path / "bible.md"
    assert main(["bible", "exporter", "Estran", "--sortie", str(sortie), *racine]) == 0
    capsys.readouterr()
    texte = sortie.read_text("utf-8")
    assert "Licence Apache 2.0" in texte and "remplacée" in texte and "Validé le 8 déc." in texte
    assert main(["bible", "lister", "Estran", "--nature", "decision", *racine]) == 0
    assert capsys.readouterr().out.count("\n") == 2

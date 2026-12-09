"""Connecteurs dossier et dépôt Git (étape 3.1, EF-RAG-01)."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from estran.interfaces import Connecteur, ErreurConfiguration, ErreurPermanente
from estran.modules.rag.connecteurs import (
    CREE,
    MODIFIE,
    SUPPRIME,
    ConnecteurDepotGit,
    ConnecteurDossier,
)


def tout[T](iterateur: AsyncIterator[T]) -> list[T]:
    async def lire() -> list[T]:
        return [e async for e in iterateur]

    return asyncio.run(lire())


def preparer(racine: Path) -> None:
    (racine / "docs").mkdir(parents=True)
    (racine / "docs" / "a.md").write_text("# A\n\nTexte.", encoding="utf-8", newline="\n")
    (racine / "b.py").write_text("def b():\n    return 1\n", encoding="utf-8", newline="\n")
    (racine / "image.png").write_bytes(b"\x89PNG")
    (racine / "node_modules").mkdir()
    (racine / "node_modules" / "x.js").write_text("x", encoding="utf-8", newline="\n")


def test_dossier_liste_lit_et_detecte(tmp_path: Path) -> None:
    preparer(tmp_path)
    c = ConnecteurDossier(tmp_path, exclure=("secret*",))
    (tmp_path / "secret.txt").write_text("non", encoding="utf-8", newline="\n")
    assert isinstance(c, Connecteur)
    assert tout(c.lister()) == ["b.py", "docs/a.md"]
    assert asyncio.run(c.lire("docs/a.md")) == b"# A\n\nTexte."
    assert sorted(tout(c.detecter_changements())) == [("b.py", CREE), ("docs/a.md", CREE)]
    assert tout(c.detecter_changements()) == []

    (tmp_path / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8", newline="\n")
    os.utime(tmp_path / "b.py", ns=(1, 1))
    (tmp_path / "docs" / "a.md").unlink()
    (tmp_path / "c.txt").write_text("nouveau", encoding="utf-8", newline="\n")
    assert sorted(tout(c.detecter_changements())) == [
        ("b.py", MODIFIE), ("c.txt", CREE), ("docs/a.md", SUPPRIME)
    ]  # fmt: skip


def test_dossier_etat_repris_apres_redemarrage(tmp_path: Path) -> None:
    preparer(tmp_path)
    premier = ConnecteurDossier(tmp_path)
    tout(premier.detecter_changements())
    second = ConnecteurDossier(tmp_path, etat=dict(premier.etat))
    assert tout(second.detecter_changements()) == []


def test_dossier_refuse_de_sortir_de_la_racine(tmp_path: Path) -> None:
    preparer(tmp_path)
    with pytest.raises(ErreurPermanente):
        asyncio.run(ConnecteurDossier(tmp_path / "docs").lire("../b.py"))
    with pytest.raises(ErreurConfiguration):
        ConnecteurDossier(tmp_path / "absent")


def git(dossier: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
        cwd=dossier, check=True, capture_output=True,
    )  # fmt: skip


@pytest.mark.skipif(shutil.which("git") is None, reason="git absent")
def test_depot_git(tmp_path: Path) -> None:
    origine = tmp_path / "origine"
    origine.mkdir()
    git(origine, "init", "-q", "-b", "main")
    preparer(origine)
    (origine / ".gitignore").write_text("node_modules/\n", encoding="utf-8", newline="\n")
    git(origine, "add", ".")
    git(origine, "commit", "-q", "-m", "un")

    c = ConnecteurDepotGit(str(origine), tmp_path / "copie", branche="main")
    assert isinstance(c, Connecteur)
    assert sorted(tout(c.detecter_changements())) == [("b.py", CREE), ("docs/a.md", CREE)]
    assert tout(c.lister()) == ["b.py", "docs/a.md"]
    assert tout(c.detecter_changements()) == []

    (origine / "b.py").write_text("def b():\n    return 3\n", encoding="utf-8", newline="\n")
    git(origine, "rm", "-q", "docs/a.md")
    (origine / "d.md").write_text("# D", encoding="utf-8", newline="\n")
    git(origine, "add", ".")
    git(origine, "commit", "-q", "-m", "deux")
    assert sorted(tout(c.detecter_changements())) == [
        ("b.py", MODIFIE), ("d.md", CREE), ("docs/a.md", SUPPRIME)
    ]  # fmt: skip
    assert asyncio.run(c.lire("b.py")).endswith(b"return 3\n")

    # Reprise après redémarrage : l'état est le dernier commit indexé.
    repris = ConnecteurDepotGit(str(origine), tmp_path / "copie", "main",
                                dernier_commit=c.dernier_commit)  # fmt: skip
    assert tout(repris.detecter_changements()) == []

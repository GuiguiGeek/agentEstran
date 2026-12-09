"""Aides communes aux tests des outils."""

import asyncio
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from estran.core.outils import ConfigOutils, DossierAutorise
from estran.modules.bac_a_sable import BacRestreint
from estran.modules.outils import RessourcesOutils


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def ressources(tmp_path: Path) -> RessourcesOutils:
    """Agent avec un dossier autorisé en lecture (« docs ») et un en écriture (« site »)."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "note.md").write_text("# Titre\nligne deux\nligne trois\n", encoding="utf-8")
    site = tmp_path / "site"
    site.mkdir()
    config = ConfigOutils(
        dossiers=[DossierAutorise(chemin=docs)],
        projets={"web": {"dossiers": [DossierAutorise(chemin=site, ecriture=True)]}},
    )
    return RessourcesOutils(
        agent="principal",
        dossier_agent=tmp_path / "agent",
        config=lambda: config,
        systeme="linux",
        bac=BacRestreint(tmp_path / "bacs"),
    )

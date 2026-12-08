from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from estran.persistance import DossierDonnees, fabrique_sessions, initialiser


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def session_agent(dossier: DossierDonnees) -> Iterator[Session]:
    fabrique = fabrique_sessions(dossier.agent_db("principal"))
    with fabrique() as session:
        yield session
    fabrique.kw["bind"].dispose()

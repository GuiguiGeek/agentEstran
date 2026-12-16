"""Épopées dans l'API du kanban et la CLI (issue #139, ADR 0093)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.cli import main
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def client(dossier: DossierDonnees, tmp_path: Path) -> Iterator[TestClient]:
    (tmp_path / "config").mkdir()
    c = ContexteApi(dossier, tmp_path / "interface.yaml", dossier_config=tmp_path / "config")
    yield TestClient(creer_application(c), base_url=BASE)
    c.fermer()


def test_epopee_creee_rattachee_et_affichee(client: TestClient) -> None:
    cree = client.post(
        "/api/agents/principal/epopees", json={"projet": "Site", "titre": "Lancer le site"},
        headers=ECRITURE,
    )  # fmt: skip
    assert cree.status_code == 201, cree.text
    id_epopee = cree.json()["id"]
    carte = client.post(
        "/api/agents/principal/cartes",
        json={"projet": "Site", "titre": "Page d'accueil", "epopee": id_epopee},
        headers=ECRITURE,
    )
    assert carte.status_code == 201 and carte.json()["epopee"] == id_epopee
    seconde = client.post(
        "/api/agents/principal/cartes", json={"projet": "Site", "titre": "Mentions"},
        headers=ECRITURE,
    ).json()  # fmt: skip
    rattachee = client.post(
        f"/api/agents/principal/cartes/{seconde['id']}/epopee", json={"epopee": id_epopee},
        headers=ECRITURE,
    )  # fmt: skip
    assert rattachee.status_code == 200 and rattachee.json()["epopee"] == id_epopee
    (epopee,) = client.get("/api/agents/principal/kanban").json()["epopees"]
    assert (epopee["statut"], epopee["terminees"], epopee["total"]) == ("a_faire", 0, 2)
    assert epopee["avancement"] == 0
    inconnue = client.post(
        "/api/agents/principal/cartes", json={"projet": "Site", "titre": "x", "epopee": "Z"},
        headers=ECRITURE,
    )  # fmt: skip
    assert inconnue.status_code == 422
    cycle = client.post(
        "/api/agents/principal/epopees",
        json={"projet": "Site", "titre": "B", "dependances": ["inconnue"]}, headers=ECRITURE,
    )  # fmt: skip
    assert cycle.status_code == 422


def test_cli_epopees(dossier: DossierDonnees, capsys: pytest.CaptureFixture[str]) -> None:
    racine = ["--racine", str(dossier.racine)]
    assert main(["epopees", *racine, "creer", "Site", "Lancer le site"]) == 0
    id_epopee = capsys.readouterr().out.strip()
    assert main(["epopees", *racine, "lister"]) == 0
    sortie = capsys.readouterr().out
    assert id_epopee in sortie and "0/0" in sortie and "à faire" in sortie
    assert main(["epopees", *racine, "dependance", id_epopee, id_epopee]) == 1

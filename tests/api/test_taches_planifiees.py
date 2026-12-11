"""Tâches planifiées créées et modifiées depuis l'interface (ADR 0072)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.core.planification import charger_planification
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
CONFIG = Path(__file__).resolve().parents[2] / "config"

SOIR = {
    "type": "cron",
    "cron": "30 18 * * mon-fri",
    "fuseau": "Europe/Paris",
    "agent": "principal",
    "carte": {"projet": "veille", "titre": "Bilan du {date}", "description": "Faire le bilan.",
              "criteres": ["Cinq lignes"]},
}  # fmt: skip


@pytest.fixture
def config(tmp_path: Path) -> Path:
    dossier = tmp_path / "config"
    dossier.mkdir()
    shutil.copy(CONFIG / "planification.yaml", dossier / "planification.yaml")
    return dossier


@pytest.fixture
def client(tmp_path: Path, config: Path) -> Iterator[TestClient]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    c = ContexteApi(d, config / "interface.yaml")
    yield TestClient(creer_application(c), base_url=BASE)
    c.fermer()


def test_lire_creer_modifier_activer_supprimer(client: TestClient, config: Path) -> None:
    lues = client.get("/api/planification/declencheurs").json()["declencheurs"]
    assert lues["revue-du-matin"]["carte"]["titre"] == "Revue du {date}"

    r = client.post(
        "/api/planification/declencheurs", json={"nom": "bilan-du-soir", "declencheur": SOIR},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    fichier = config / "planification.yaml"
    texte = fichier.read_text("utf-8")
    assert "# Exemple, inactif" in texte  # commentaires gardés
    assert charger_planification(fichier).declencheurs["bilan-du-soir"].cron == SOIR["cron"]
    assert list((config / ".precedent").glob("planification-*.yaml"))

    doublon = client.post(
        "/api/planification/declencheurs", json={"nom": "bilan-du-soir", "declencheur": SOIR},
        headers=ECRITURE,
    )  # fmt: skip
    assert doublon.status_code == 409

    modifie = {**SOIR, "cron": "0 19 * * *"}
    r = client.put("/api/planification/declencheurs/bilan-du-soir", json=modifie, headers=ECRITURE)
    assert r.status_code == 200, r.text
    assert charger_planification(fichier).declencheurs["bilan-du-soir"].cron == "0 19 * * *"

    r = client.put(
        "/api/planification/declencheurs/revue-du-matin/actif", json={"actif": True},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200
    assert charger_planification(fichier).declencheurs["revue-du-matin"].actif

    r = client.delete("/api/planification/declencheurs/bilan-du-soir", headers=ECRITURE)
    assert r.status_code == 200
    assert "bilan-du-soir" not in yaml.safe_load(fichier.read_text("utf-8"))["declencheurs"]


def test_erreurs_expliquees(client: TestClient) -> None:
    r = client.post(
        "/api/planification/declencheurs", json={"nom": "Mauvais Nom", "declencheur": SOIR},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 422 and "minuscules" in r.json()["detail"]
    sans_cron = {k: v for k, v in SOIR.items() if k != "cron"}
    r = client.post(
        "/api/planification/declencheurs", json={"nom": "x", "declencheur": sans_cron},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 422 and "cron" in r.json()["detail"]
    assert (
        client.delete("/api/planification/declencheurs/inconnu", headers=ECRITURE).status_code
        == 404
    )
    assert client.delete("/api/planification/declencheurs/revue-du-matin").status_code == 403

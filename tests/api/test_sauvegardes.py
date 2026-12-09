"""Points de sauvegarde depuis l'interface : lister, créer en un clic, comparer (EF-SAV-03,
EF-SAV-04). Écart trouvé par la recette du lot 1 (étape 1.10) : seule la ligne de commande
le permettait."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import IdentiteMachine, PointsSauvegarde

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
MACHINE = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    config = tmp_path / "config"
    config.mkdir()
    (config / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")

    def points() -> PointsSauvegarde:
        return PointsSauvegarde(dossier, tmp_path / "etat", dossier_config=config,
                                machine=MACHINE)  # fmt: skip

    contexte = ContexteApi(dossier, tmp_path / "interface.yaml", points=points)
    yield TestClient(creer_application(contexte), base_url=BASE)
    contexte.fermer()


def test_ef_sav_03_creer_un_point_nomme_puis_ef_sav_04_lister_et_comparer(
    client: TestClient,
) -> None:
    assert client.get("/api/sauvegardes").json() == {"disponible": True, "points": []}
    premier = client.post("/api/sauvegardes", json={"nom": "Avant essai"}, headers=ECRITURE)
    assert premier.status_code == 201, premier.text
    carte = {"projet": "Estran", "titre": "Nouvelle carte"}
    assert client.post("/api/agents/principal/cartes", json=carte, headers=ECRITURE).is_success
    second = client.post("/api/sauvegardes", json={"nom": "Après"}, headers=ECRITURE)
    assert second.status_code == 201

    points = client.get("/api/sauvegardes").json()["points"]
    assert [p["nom"] for p in points] == ["Après", "Avant essai"]
    assert {p["type"] for p in points} == {"manuel"}
    assert all(p["cree_le"] and p["etiquette"] for p in points)

    params = {"avant": points[1]["etiquette"], "apres": points[0]["etiquette"]}
    diff = client.get("/api/sauvegardes/comparer", params=params)
    assert diff.status_code == 200
    chemins = [c["chemin"] for c in diff.json()["changements"]]
    assert any("carte" in c for c in chemins), chemins


def test_creation_exige_l_en_tete_et_un_nom(client: TestClient) -> None:
    assert client.post("/api/sauvegardes", json={"nom": "x"}).status_code == 403
    assert client.post("/api/sauvegardes", json={"nom": ""}, headers=ECRITURE).status_code == 422


def test_comparaison_de_points_inconnus(client: TestClient) -> None:
    reponse = client.get("/api/sauvegardes/comparer", params={"avant": "a", "apres": "b"})
    assert reponse.status_code == 404


def test_indisponible_sans_depot(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml")
    client = TestClient(creer_application(contexte), base_url=BASE)
    assert client.get("/api/sauvegardes").json() == {"disponible": False, "points": []}
    assert client.post("/api/sauvegardes", json={"nom": "x"}, headers=ECRITURE).status_code == 503
    contexte.fermer()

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
from estran.persistance.sauvegarde.secrets import FICHIER_AUTORISATIONS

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
    assert client.get("/api/sauvegardes").json() == {
        "disponible": True, "points": [], "echec": None,
    }  # fmt: skip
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
    assert client.get("/api/sauvegardes").json() == {
        "disponible": False, "points": [], "echec": None,
    }  # fmt: skip
    assert client.post("/api/sauvegardes", json={"nom": "x"}, headers=ECRITURE).status_code == 503
    contexte.fermer()


def test_echec_visible_puis_faux_positif_leve_depuis_l_interface(
    client: TestClient, tmp_path: Path
) -> None:
    """ADR 0058 : un point bloqué par un secret probable apparaît dans la page, et le
    propriétaire lève le faux positif par son empreinte sans jamais voir la valeur."""
    jeton = "8Kx2mQ9vR4tL7wZ1pN6bY3cF5hJ0sD8gA2eU"
    carte = {"projet": "Estran", "titre": "Carte", "description": f"jeton {jeton}"}
    assert client.post("/api/agents/principal/cartes", json=carte, headers=ECRITURE).is_success
    refus = client.post("/api/sauvegardes", json={"nom": "bloqué"}, headers=ECRITURE)
    assert refus.status_code == 409
    echec = client.get("/api/sauvegardes").json()["echec"]
    assert echec["nom"] == "bloqué" and echec["erreur"].startswith("Export bloqué")
    assert jeton not in str(echec)
    [detection] = echec["detections"]
    assert detection["regle"] == "entropie élevée"

    invalide = {"empreintes": ["pas-une-empreinte"]}
    assert client.post("/api/sauvegardes/autoriser", json=invalide,
                       headers=ECRITURE).status_code == 422  # fmt: skip
    autorisation = {"empreintes": [detection["empreinte"]], "motif": "essai"}
    reponse = client.post("/api/sauvegardes/autoriser", json=autorisation, headers=ECRITURE)
    assert reponse.json() == {"ajoutees": 1}
    autorisees = (tmp_path / "etat" / FICHIER_AUTORISATIONS).read_text(encoding="utf-8")
    assert detection["empreinte"] in autorisees

    assert client.post("/api/sauvegardes", json={"nom": "bloqué"}, headers=ECRITURE).is_success
    assert client.get("/api/sauvegardes").json()["echec"] is None

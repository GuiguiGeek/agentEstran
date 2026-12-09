"""Dépôt distant depuis l'interface : relier, envoyer, phrase de récupération (EF-VER-07,
ADR 0041)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.core.config import ConfigDepotEtat
from estran.modules.coffre import CoffreCompose, CoffreFichier, definir_coffre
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
    definir_coffre(CoffreCompose([CoffreFichier(dossier.racine / "coffre.json")]))

    def points() -> PointsSauvegarde:
        return PointsSauvegarde(
            dossier, dossier.racine / "etat-estran", dossier_config=config, machine=MACHINE
        )

    points().creer("premier")
    contexte = ContexteApi(
        dossier, tmp_path / "interface.yaml", points=points, depot_etat=ConfigDepotEtat()
    )
    yield TestClient(creer_application(contexte), base_url=BASE)
    contexte.fermer()
    definir_coffre(None)


def test_ef_ver_07_relier_envoyer_et_afficher_la_phrase(client: TestClient, tmp_path: Path) -> None:
    etat = client.get("/api/depot").json()
    assert etat["disponible"] and not etat["relie"] and "coffre.json" in etat["coffre"]

    nas = str(tmp_path / "nas")
    liaison = {"url": nas, "frequence": "horaire", "chiffrement": True}
    sans_entete = client.put("/api/depot", json=liaison)
    assert sans_entete.status_code == 403
    reponse = client.put("/api/depot", json=liaison, headers=ECRITURE)
    assert reponse.status_code == 200, reponse.text
    phrase = reponse.json()["phrase"]
    assert phrase and len(phrase.split("-")) == 14

    etat = client.get("/api/depot").json()
    assert etat["relie"] and etat["frequence"] == "horaire" and etat["cle"]
    envoi = client.post("/api/depot/synchroniser", headers=ECRITURE)
    assert envoi.status_code == 200 and envoi.json()["chiffre"]
    assert client.get("/api/depot").json()["derniere"]
    assert client.post("/api/depot/cle", headers=ECRITURE).json()["phrase"] == phrase

    assert client.delete("/api/depot", headers=ECRITURE).json() == {"relie": False}
    refus = client.post("/api/depot/synchroniser", headers=ECRITURE)
    assert refus.status_code == 409 and "Aucun dépôt distant" in refus.json()["detail"]


def test_depot_public_ou_adresse_invalide_refuses(client: TestClient) -> None:
    for url in ("http://exemple.org/etat", "git@github.com:moi/etat.git"):
        reponse = client.put("/api/depot", json={"url": url}, headers=ECRITURE)
        assert reponse.status_code == 422
        assert "https://" in reponse.json()["detail"]


def test_sans_config_depot_indisponible(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "d")
    initialiser(dossier, [])
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml")
    with TestClient(creer_application(contexte), base_url=BASE) as client:
        assert client.get("/api/depot").json() == {"disponible": False}
        assert client.post("/api/depot/synchroniser", headers=ECRITURE).status_code == 503
    contexte.fermer()

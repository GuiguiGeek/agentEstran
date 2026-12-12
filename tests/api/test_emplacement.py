"""Emplacement des données dans l'interface (ADR 0078).

- lecture : chemin, taille, place libre, demande et dernier déplacement ;
- vérification d'un dossier saisi ; déplacement demandé puis superviseur arrêté ;
- annulation ; dossier fixé par ``estran.yaml`` : non modifiable ici ;
- l'API sert l'état aux sessions seulement.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.authentification import definir_mot_de_passe, gardien_pour
from estran.core.config import ConfigApi
from estran.modules.plateforme import emplacement as em
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
MOT = "marée-basse-2026!"


class PlateformeEssai:
    nom = "linux"

    def __init__(self, defaut: Path, choisi: Path | None = None) -> None:
        self.defaut = defaut
        self.choisi = choisi or defaut

    def dossier_donnees(self) -> Path:
        return em.lire_pointeur(self.defaut) or self.choisi

    def dossier_donnees_defaut(self) -> Path:
        return self.defaut


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


def _contexte(dossier: DossierDonnees, tmp_path: Path, plateforme: PlateformeEssai) -> ContexteApi:
    definir_mot_de_passe(dossier.racine, MOT)
    arrets: list[bool] = []
    ctx = ContexteApi(
        dossier,
        tmp_path / "interface.yaml",
        acces=gardien_pour(ConfigApi(), dossier.racine),
        arreter=lambda: arrets.append(True),
        plateforme=plateforme,
    )
    ctx.arrets = arrets  # type: ignore[attr-defined]
    return ctx


@pytest.fixture
def contexte(dossier: DossierDonnees, tmp_path: Path) -> Iterator[ContexteApi]:
    ctx = _contexte(dossier, tmp_path, PlateformeEssai(dossier.racine))
    yield ctx
    ctx.fermer()


def _client(contexte: ContexteApi) -> TestClient:
    client = TestClient(creer_application(contexte), base_url=BASE)
    assert client.post("/api/session", json={"mot_de_passe": MOT}, headers=ECRITURE).is_success
    return client


def test_emplacement_reserve_aux_sessions(contexte: ContexteApi) -> None:
    anonyme = TestClient(creer_application(contexte), base_url=BASE)
    assert anonyme.get("/api/emplacement").status_code == 401
    assert anonyme.post("/api/emplacement/ouvrir", headers=ECRITURE).status_code == 401


def test_lecture_de_l_emplacement(contexte: ContexteApi, dossier: DossierDonnees) -> None:
    etat = _client(contexte).get("/api/emplacement").json()
    assert etat["dossier"] == str(dossier.racine)
    assert etat["modifiable"] and not etat["choisi"]
    assert etat["taille_octets"] > 0 and etat["fichiers"] > 0
    assert etat["libre_octets"] > 0
    assert etat["demande"] is None and etat["dernier"] is None
    # Sans application de bureau, le superviseur arrêté redémarre par son service.
    assert etat["redemarrage"] == "service"


def test_verifier_puis_deplacer(
    contexte: ContexteApi, dossier: DossierDonnees, tmp_path: Path
) -> None:
    client = _client(contexte)
    occupe = tmp_path / "occupe"
    occupe.mkdir()
    (occupe / "x").write_text("x", encoding="utf-8")
    refus = client.post("/api/emplacement/verifier", json={"chemin": str(occupe)}, headers=ECRITURE)
    assert refus.status_code == 200 and not refus.json()["ok"]
    assert (
        client.post(
            "/api/emplacement/deplacer", json={"chemin": str(occupe)}, headers=ECRITURE
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/emplacement/verifier", json={"chemin": "relatif"}, headers=ECRITURE
        ).status_code
        == 422
    )

    cible = tmp_path / "D" / "estran"
    ok = client.post("/api/emplacement/verifier", json={"chemin": str(cible)}, headers=ECRITURE)
    assert ok.json()["ok"] and ok.json()["cible"] == str(cible)
    r = client.post("/api/emplacement/deplacer", json={"chemin": str(cible)}, headers=ECRITURE)
    assert r.status_code == 202, r.text
    assert r.json()["demande"]["cible"] == str(cible)
    # Demande notée dans le dossier par défaut ; rien n'est encore déplacé.
    assert em.demande_en_attente(dossier.racine) == r.json()["demande"]
    assert not cible.exists()
    assert client.get("/api/emplacement").json()["demande"]["cible"] == str(cible)

    # Annulation possible tant qu'Estran n'a pas redémarré.
    assert client.delete("/api/emplacement/demande", headers=ECRITURE).json() == {"annulee": True}
    assert em.demande_en_attente(dossier.racine) is None


def test_le_superviseur_s_arrete_apres_la_demande(
    contexte: ContexteApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("estran.api.emplacement.DELAI_ARRET_S", 0.0)
    monkeypatch.setenv("BUREAU_ESTRAN", "1")
    client = _client(contexte)
    r = client.post(
        "/api/emplacement/deplacer", json={"chemin": str(tmp_path / "D")}, headers=ECRITURE
    )
    assert r.json()["redemarrage"] == "automatique"
    # Le rappel planifié part dès que la boucle reprend la main.
    client.get("/api/emplacement")
    asyncio.run(asyncio.sleep(0))
    assert contexte.arrets == [True]  # type: ignore[attr-defined]


def test_dossier_fixe_par_la_configuration(dossier: DossierDonnees, tmp_path: Path) -> None:
    contexte = _contexte(
        dossier, tmp_path, PlateformeEssai(tmp_path / "defaut", choisi=tmp_path / "defaut")
    )
    try:
        client = _client(contexte)
        etat = client.get("/api/emplacement").json()
        assert not etat["modifiable"] and "estran.yaml" in etat["raison"]
        r = client.post(
            "/api/emplacement/deplacer", json={"chemin": str(tmp_path / "D")}, headers=ECRITURE
        )
        assert r.status_code == 409
    finally:
        contexte.fermer()


def test_dernier_deplacement_affiche(contexte: ContexteApi, dossier: DossierDonnees) -> None:
    resultat = em.ResultatDeplacement(False, "/a", "/b", "Copie interrompue, rien n'a changé.")
    (dossier.racine / em.NOM_RESULTAT).write_text(
        __import__("json").dumps(resultat.en_dict()), encoding="utf-8"
    )
    dernier = _client(contexte).get("/api/emplacement").json()["dernier"]
    assert dernier["ok"] is False and "interrompue" in dernier["message"]

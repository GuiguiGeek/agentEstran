"""Accès depuis le téléphone par l'API (ADR 0097).

- le nom ``<machine>.<tailnet>.ts.net`` n'est admis qu'une fois l'interface publiée ;
- par ce nom : HTTPS obligatoire, Funnel (Internet) refusé, mot de passe exigé et jamais
  créable, application de bureau et réglages de l'accès hors d'atteinte, comptes filtrés ;
- les réglages ne se font que depuis la machine ; QR code ; fichiers de l'application
  installable servis sans session.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from faux_tailscale import NOM, FauxTailscale

from estran.api import ContexteApi, creer_application
from estran.api.application import DOSSIER_STATIQUE
from estran.api.authentification import definir_mot_de_passe, gardien_pour
from estran.core.config import ConfigApi
from estran.modules.plateforme.tailscale import AccesTelephone, ClientTailscale
from estran.persistance import DossierDonnees, initialiser

LOCAL = "http://127.0.0.1:8765"
TAILNET = f"https://{NOM}"
ECRITURE = {"X-Estran": "1"}
ECRITURE_TAILNET = {"X-Estran": "1", "Origin": TAILNET}
MOT = "marée-basse-2026!"


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


def _contexte(
    dossier: DossierDonnees,
    tmp_path: Path,
    faux: FauxTailscale,
    *,
    mot: bool = True,
    authentification: bool = True,
    comptes: tuple[str, ...] = (),
) -> ContexteApi:
    if mot:
        definir_mot_de_passe(dossier.racine, MOT)
    client = ClientTailscale(
        "tailscale", executer=faux, connecter=lambda a, d: "https://login.tailscale.com/a/xyz"
    )
    return ContexteApi(
        dossier,
        tmp_path / "interface.yaml",
        acces=gardien_pour(ConfigApi(authentification=authentification), dossier.racine),
        telephone=AccesTelephone(dossier.racine, client, comptes=comptes),
    )


def _client(contexte: ContexteApi, base: str) -> TestClient:
    return TestClient(creer_application(contexte), base_url=base)


def _connecter(client: TestClient, base: str) -> None:
    entetes = ECRITURE_TAILNET if base == TAILNET else ECRITURE
    reponse = client.post("/api/session", json={"mot_de_passe": MOT}, headers=entetes)
    assert reponse.status_code == 200, reponse.text


@pytest.fixture
def publie(dossier: DossierDonnees, tmp_path: Path) -> Iterator[tuple[ContexteApi, FauxTailscale]]:
    faux = FauxTailscale()
    contexte = _contexte(dossier, tmp_path, faux)
    with _client(contexte, LOCAL) as local:
        _connecter(local, LOCAL)
        reponse = local.post("/api/telephone/publication", headers=ECRITURE)
        assert reponse.status_code == 200, reponse.text
        assert reponse.json()["url"] == f"https://{NOM}/"
    assert ["serve", "--bg", "--yes", "--https=443", "http://127.0.0.1:8765"] in faux.commandes
    yield contexte, faux


def test_nom_tailnet_refuse_avant_publication(dossier: DossierDonnees, tmp_path: Path) -> None:
    contexte = _contexte(dossier, tmp_path, FauxTailscale())
    with _client(contexte, TAILNET) as client:
        assert client.get("/api/session").status_code == 421


def test_session_par_le_tailnet(publie: tuple[ContexteApi, FauxTailscale]) -> None:
    contexte, _ = publie
    with _client(contexte, TAILNET) as client:
        assert client.get("/api/etat").status_code == 401
        reponse = client.post("/api/session", json={"mot_de_passe": MOT}, headers=ECRITURE_TAILNET)
        assert reponse.status_code == 200
        assert "secure" in reponse.headers["set-cookie"].lower()
        assert client.get("/api/etat").status_code == 200
        etat = client.get("/api/telephone").json()
        assert etat["depuis_la_machine"] is False
        assert etat["publication"]["url"] == f"https://{NOM}/"


def test_funnel_toujours_refuse(publie: tuple[ContexteApi, FauxTailscale]) -> None:
    contexte, _ = publie
    with _client(contexte, TAILNET) as client:
        _connecter(client, TAILNET)
        reponse = client.get("/api/etat", headers={"Tailscale-Funnel-Request": "?1"})
        assert reponse.status_code == 403
    with _client(contexte, LOCAL) as client:
        assert (
            client.get("/api/session", headers={"Tailscale-Funnel-Request": "?1"}).status_code
            == 403
        )
        # Même une route à jeton d'API (ADR 0096) ne passe pas.
        entetes = {"Tailscale-Funnel-Request": "?1", "Authorization": "Bearer inconnu"}
        assert client.get("/api/client", headers=entetes).status_code == 403


def test_https_obligatoire_par_le_tailnet(publie: tuple[ContexteApi, FauxTailscale]) -> None:
    contexte, _ = publie
    with _client(contexte, f"http://{NOM}") as client:
        assert client.get("/api/session").status_code == 403


def test_reglages_et_bureau_hors_d_atteinte_du_tailnet(
    publie: tuple[ContexteApi, FauxTailscale],
) -> None:
    contexte, faux = publie
    with _client(contexte, TAILNET) as client:
        _connecter(client, TAILNET)
        assert (
            client.delete("/api/telephone/publication", headers=ECRITURE_TAILNET).status_code == 403
        )
        assert client.post("/api/telephone/connexion", headers=ECRITURE_TAILNET).status_code == 403
        assert client.get("/api/bureau/etat").status_code == 403
    assert contexte.telephone.nom_publie == NOM
    assert ["serve", "--yes", "--https=443", "off"] not in faux.commandes


def test_premier_mot_de_passe_jamais_par_le_tailnet(
    dossier: DossierDonnees, tmp_path: Path
) -> None:
    faux = FauxTailscale()
    contexte = _contexte(dossier, tmp_path, faux, mot=False)
    faux.publier("http://127.0.0.1:8765")
    (dossier.racine / "telephone.json").write_text(
        json.dumps({"nom": NOM, "cible": "http://127.0.0.1:8765", "port": 8765}), "utf-8"
    )
    contexte.telephone = AccesTelephone(dossier.racine, contexte.telephone.client)
    with _client(contexte, TAILNET) as client:
        reponse = client.post(
            "/api/session/configurer", json={"mot_de_passe": MOT}, headers=ECRITURE_TAILNET
        )
        assert reponse.status_code == 403
        assert client.get("/api/assistant").status_code == 403
    assert contexte.acces is not None and not contexte.acces.configure
    # Depuis la machine non plus : aucune session possible tant que le mot de passe manque.
    with _client(contexte, LOCAL) as client:
        assert client.post("/api/telephone/publication", headers=ECRITURE).status_code == 401


def test_authentification_coupee(dossier: DossierDonnees, tmp_path: Path) -> None:
    faux = FauxTailscale()
    contexte = _contexte(dossier, tmp_path, faux, authentification=False)
    with _client(contexte, LOCAL) as client:
        reponse = client.post("/api/telephone/publication", headers=ECRITURE)
        assert reponse.status_code == 409
        assert "authentification" in json.dumps(reponse.json(), ensure_ascii=False).lower()
    assert not any(c[:2] == ["serve", "--bg"] for c in faux.commandes)


def test_comptes_tailscale_filtres(dossier: DossierDonnees, tmp_path: Path) -> None:
    faux = FauxTailscale()
    contexte = _contexte(dossier, tmp_path, faux, comptes=("moi@exemple.fr",))
    with _client(contexte, LOCAL) as local:
        _connecter(local, LOCAL)
        assert local.post("/api/telephone/publication", headers=ECRITURE).status_code == 200
    with _client(contexte, TAILNET) as client:
        assert client.get("/api/session").status_code == 403
        assert (
            client.get(
                "/api/session", headers={"Tailscale-User-Login": "autre@exemple.fr"}
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/session", headers={"Tailscale-User-Login": "moi@exemple.fr"}
            ).status_code
            == 200
        )


def test_retrait_depuis_la_machine(publie: tuple[ContexteApi, FauxTailscale]) -> None:
    contexte, faux = publie
    with _client(contexte, LOCAL) as client:
        _connecter(client, LOCAL)
        reponse = client.delete("/api/telephone/publication", headers=ECRITURE)
        assert reponse.json() == {"retiree": True, "laissee": False}
    assert faux.serve == {}
    with _client(contexte, TAILNET) as client:
        assert client.get("/api/session").status_code == 421


def test_qr_code_et_connexion(dossier: DossierDonnees, tmp_path: Path) -> None:
    faux = FauxTailscale(backend="NeedsLogin")
    contexte = _contexte(dossier, tmp_path, faux)
    with _client(contexte, LOCAL) as client:
        _connecter(client, LOCAL)
        assert client.get("/api/telephone/qr.svg?cible=adresse").status_code == 404
        assert client.post("/api/telephone/connexion", headers=ECRITURE).json() == {
            "lien": "https://login.tailscale.com/a/xyz"
        }
        reponse = client.get("/api/telephone/qr.svg?cible=connexion")
        assert reponse.status_code == 200
        assert reponse.headers["content-type"].startswith("image/svg+xml")
        assert reponse.text.startswith("<svg")


def test_etat_demande_une_session(publie: tuple[ContexteApi, FauxTailscale]) -> None:
    contexte, _ = publie
    with _client(contexte, LOCAL) as client:
        assert client.get("/api/telephone").status_code == 401


def test_application_installable(dossier: DossierDonnees, tmp_path: Path) -> None:
    racine_ui = Path(__file__).resolve().parents[2] / "ui" / "public"
    manifeste = json.loads((racine_ui / "manifest.webmanifest").read_text("utf-8"))
    assert manifeste["display"] == "standalone" and manifeste["start_url"] == "/"
    tailles = {i["sizes"] for i in manifeste["icons"]}
    assert {"192x192", "512x512"} <= tailles
    assert any(i.get("purpose") == "maskable" for i in manifeste["icons"])
    for icone in manifeste["icons"]:
        assert (racine_ui / icone["src"].lstrip("/")).is_file()
    sw = (racine_ui / "sw.js").read_text("utf-8")
    assert "/api" not in sw.replace("// ", "")  # aucune réponse de l'API n'est mise en cache
    contexte = _contexte(dossier, tmp_path, FauxTailscale())
    with _client(contexte, LOCAL) as client:
        assert client.get("/secret.txt").status_code == 404
        if (DOSSIER_STATIQUE / "manifest.webmanifest").is_file():
            reponse = client.get("/manifest.webmanifest")  # sans session
            assert reponse.status_code == 200
            assert reponse.headers["content-type"].startswith("application/manifest+json")
            assert client.get("/sw.js").headers["content-type"].startswith("text/javascript")

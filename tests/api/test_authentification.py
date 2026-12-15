"""Authentification de l'interface (EF-TDB-07, ET-SEC-07, ADR 0038)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.authentification import (
    COOKIE,
    ESSAIS_LIBRES,
    GardienAcces,
    MotDePasseFaible,
    TropDEssais,
    definir_mot_de_passe,
    gardien_pour,
)
from estran.core.config import ConfigApi
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
BON = "marée-basse-2026!"


class Horloge:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_mot_de_passe_hache_argon2id_et_fichier_prive(tmp_path: Path) -> None:
    chemin = definir_mot_de_passe(tmp_path, BON)
    contenu = json.loads(chemin.read_text("utf-8"))
    assert contenu["hash"].startswith("$argon2id$")
    assert BON not in chemin.read_text("utf-8")
    if sys.platform != "win32":
        assert chemin.stat().st_mode & 0o777 == 0o600
    for faible in ("court", "aaaaaaaaaaaaaaaa"):
        with pytest.raises(MotDePasseFaible):
            definir_mot_de_passe(tmp_path, faible)


def test_sessions_expirent_et_force_brute(tmp_path: Path) -> None:
    horloge = Horloge()
    gardien = GardienAcces(tmp_path, inactivite_s=60, duree_max_s=300, horloge=horloge)
    assert not gardien.configure
    jeton = gardien.configurer(BON)
    with pytest.raises(PermissionError):
        gardien.configurer("un-autre-mot-de-passe")  # le premier compte seulement
    assert gardien.valider(jeton) and not gardien.valider("faux") and not gardien.valider(None)
    horloge.t += 59
    assert gardien.valider(jeton)  # l'activité prolonge
    horloge.t += 61
    assert not gardien.valider(jeton)  # inactivité
    jeton = gardien.connecter(BON)
    for _ in range(6):
        horloge.t += 59
        gardien.valider(jeton)
    assert not gardien.valider(jeton)  # durée maximale dépassée malgré l'activité
    # Force brute : délai croissant après ESSAIS_LIBRES échecs, même pour le bon mot de passe.
    for _ in range(ESSAIS_LIBRES):
        with pytest.raises(PermissionError):
            gardien.connecter("mauvais-mot-de-passe")
    with pytest.raises(TropDEssais) as exc:
        gardien.connecter(BON)
    assert exc.value.attente == pytest.approx(1)
    horloge.t += 1.1
    with pytest.raises(PermissionError):
        gardien.connecter("encore-mauvais")
    with pytest.raises(TropDEssais) as exc:
        gardien.connecter(BON)
    assert exc.value.attente == pytest.approx(2)
    horloge.t += 2.1
    assert gardien.valider(gardien.connecter(BON))


def test_changement_hors_processus_ferme_les_sessions(tmp_path: Path) -> None:
    gardien = GardienAcces(tmp_path)
    jeton = gardien.configurer(BON)
    definir_mot_de_passe(tmp_path, "nouveau-mot-de-passe-long")  # estran interface --mot-de-passe
    assert not gardien.valider(jeton)
    with pytest.raises(PermissionError):
        gardien.connecter(BON)
    assert gardien.valider(gardien.connecter("nouveau-mot-de-passe-long"))


def test_gardien_selon_la_config(tmp_path: Path) -> None:
    assert gardien_pour(ConfigApi(authentification=False), tmp_path) is None
    g = gardien_pour(ConfigApi(session_inactivite_min=10, session_max_h=2), tmp_path)
    assert g is not None and g.inactivite_s == 600 and g.duree_max_s == 7200


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml", acces=GardienAcces(dossier.racine))
    return TestClient(creer_application(contexte), base_url=BASE)


def test_ef_tdb_07_api_protegee(client: TestClient) -> None:
    assert client.get("/api/session").json() == {
        "authentification": True, "configure": False, "connecte": False,
    }  # fmt: skip
    for chemin in ("/api/etat", "/api/vues/chronologie", "/api/flux", "/api/alertes"):
        assert client.get(chemin).status_code == 401, chemin
    assert client.get("/api/theme.css").status_code == 200  # page de connexion stylée
    # L'application elle-même reste servie, sans données (503 si elle n'est pas construite).
    assert client.get("/").status_code in (200, 503)
    # Création : protégée contre les requêtes intersites comme toute écriture.
    assert client.post("/api/session/configurer", json={"mot_de_passe": BON}).status_code == 403
    r = client.post("/api/session/configurer", json={"mot_de_passe": "court"}, headers=ECRITURE)
    assert r.status_code == 422
    r = client.post("/api/session/configurer", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=43200" in cookie
    assert client.get("/api/etat").status_code == 200
    r = client.post("/api/session/configurer", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert r.status_code == 403  # déjà configuré
    assert client.delete("/api/session", headers=ECRITURE).json() == {"connecte": False}
    assert client.get("/api/etat").status_code == 401


def test_connexion_erreurs_et_changement(client: TestClient) -> None:
    client.post("/api/session/configurer", json={"mot_de_passe": BON}, headers=ECRITURE)
    client.cookies.clear()
    r = client.post("/api/session", json={"mot_de_passe": "faux"}, headers=ECRITURE)
    assert r.status_code == 403
    for _ in range(ESSAIS_LIBRES - 1):
        client.post("/api/session", json={"mot_de_passe": "faux"}, headers=ECRITURE)
    r = client.post("/api/session", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_changer_le_mot_de_passe(client: TestClient) -> None:
    client.post("/api/session/configurer", json={"mot_de_passe": BON}, headers=ECRITURE)
    autre = TestClient(client.app, base_url=BASE)
    autre.post("/api/session", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert autre.get("/api/etat").status_code == 200
    r = client.post(
        "/api/session/changer", json={"ancien": "faux", "nouveau": "x" * 20}, headers=ECRITURE
    )
    assert r.status_code == 403
    r = client.post(
        "/api/session/changer",
        json={"ancien": BON, "nouveau": "nouvelle-phrase-de-passe"},
        headers=ECRITURE,
    )
    assert r.status_code == 200 and COOKIE in r.headers["set-cookie"]
    assert client.get("/api/etat").status_code == 200
    assert autre.get("/api/etat").status_code == 401  # les autres sessions sont fermées


def test_sans_authentification(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [])
    client = TestClient(
        creer_application(ContexteApi(dossier, tmp_path / "interface.yaml")), base_url=BASE
    )
    assert client.get("/api/session").json()["connecte"] is True
    assert client.get("/api/etat").status_code == 200


def test_cookie_secure_seulement_en_https(client: TestClient) -> None:
    """Issue 123 : ``Secure`` suit le schéma de la page (mandataire TLS, ADR 0080)."""
    r = client.post("/api/session/configurer", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert "secure" not in r.headers["set-cookie"].lower()
    https = TestClient(client.app, base_url=BASE.replace("http://", "https://"))
    r = https.post("/api/session", json={"mot_de_passe": BON}, headers=ECRITURE)
    assert r.status_code == 200
    assert "; secure" in r.headers["set-cookie"].lower()

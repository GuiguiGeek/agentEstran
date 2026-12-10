"""Routes de débogage de l'API (ADR 0054)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.interfaces.types import Evenement, StatutEvenement
from estran.modules.telemetrie import PuitsSQLite
from estran.modules.telemetrie.journal import INSERTION
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
T0 = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)


def _instant(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    lignes = [
        (_instant(T0), 10, "DEBUG", "estran.api", "interface", 1, None, None, None, None, None,
         "GET /api/etat → 200", None, "a.py:1 (f)", "{}"),
        (_instant(T0 + timedelta(seconds=1)), 20, "INFO", "estran.superviseur", "superviseur",
         2, None, None, None, None, None, "Superviseur démarré", None, None, "{}"),
        (_instant(T0 + timedelta(seconds=2)), 30, "WARNING", "estran.api.vues", "interface", 1,
         None, None, None, None, None, "GET /api/vues → 422", None, None, "{}"),
        (_instant(T0 + timedelta(seconds=3)), 40, "ERROR", "estran.boucle", "agent:principal",
         3, "principal", "p", "c1", "a" * 32, "b" * 16, "Outil en échec", "Traceback…",
         None, '{"outil": "lire"}'),
    ]  # fmt: skip
    with closing(sqlite3.connect(d.telemetrie_db)) as cnx, cnx:
        cnx.executemany(INSERTION, lignes)
    puits = PuitsSQLite(d.telemetrie_db, demarrer=False)
    puits.recevoir(
        Evenement(
            id_trace="a" * 32,
            module="boucle",
            nom="boucle.tour",
            debut=T0 + timedelta(seconds=2, milliseconds=500),
            fin=T0 + timedelta(seconds=2, milliseconds=530),
            statut=StatutEvenement.ERREUR,
            attributs={"agent": "principal", "erreur.type": "ValueError", "erreur.message": "x"},
        )
    )
    puits.vider_maintenant()
    puits.fermer()
    return d


@pytest.fixture
def client(dossier: DossierDonnees, tmp_path: Path) -> Iterator[TestClient]:
    c = ContexteApi(dossier, tmp_path / "interface.yaml", dossier_config=tmp_path)
    yield TestClient(creer_application(c), base_url=BASE)
    c.fermer()


def _messages(reponse: dict[str, list[dict[str, object]]]) -> list[object]:
    return [e["message"] for e in reponse["entrees"]]


def test_entrees_les_plus_recentes_d_abord(client: TestClient) -> None:
    r = client.get("/api/debogage/entrees").json()
    assert _messages(r) == [
        "Outil en échec", "GET /api/vues → 422", "Superviseur démarré", "GET /api/etat → 200",
    ]  # fmt: skip
    assert r["complet"] is True
    erreur = r["entrees"][0]
    assert erreur["agent"] == "principal" and erreur["exception"] == "Traceback…"
    assert erreur["attributs"] == {"outil": "lire"}
    assert erreur["instant"].startswith("2026-12-10T14:00:03")


@pytest.mark.parametrize(
    ("parametres", "attendus"),
    [
        ({"niveau_min": "warn"}, ["Outil en échec", "GET /api/vues → 422"]),
        ({"niveaux": "DEBUG,ERROR"}, ["Outil en échec", "GET /api/etat → 200"]),
        ({"composant": "estran.api"}, ["GET /api/vues → 422", "GET /api/etat → 200"]),
        ({"processus": "superviseur"}, ["Superviseur démarré"]),
        ({"agent": "principal"}, ["Outil en échec"]),
        ({"trace": "a" * 32}, ["Outil en échec"]),
        ({"texte": "LIRE"}, ["Outil en échec"]),
        ({"texte": "100%_"}, []),
        ({"depuis": "2026-12-10T14:00:01Z", "jusqua": "2026-12-10T14:00:02.5Z"},
         ["GET /api/vues → 422", "Superviseur démarré"]),
        ({"avant": "2026-12-10T14:00:01Z"}, ["GET /api/etat → 200"]),
    ],
)  # fmt: skip
def test_filtres(client: TestClient, parametres: dict[str, str], attendus: list[str]) -> None:
    reponse = client.get("/api/debogage/entrees", params=parametres)
    assert reponse.status_code == 200, reponse.text
    assert _messages(reponse.json()) == attendus


def test_suivi_par_apres_dans_l_ordre_chronologique(client: TestClient) -> None:
    r = client.get("/api/debogage/entrees", params={"apres": "2026-12-10T14:00:01Z"}).json()
    assert _messages(r) == ["GET /api/vues → 422", "Outil en échec"]


def test_spans_meles_a_la_chronologie(client: TestClient) -> None:
    r = client.get("/api/debogage/entrees", params={"spans": "true", "trace": "a" * 32}).json()
    types = [(e["type"], e["nom_niveau"]) for e in r["entrees"]]
    assert types == [("journal", "ERROR"), ("span", "ERROR")]
    span = r["entrees"][1]
    assert span["composant"] == "span.boucle"
    assert "ValueError : x" in span["message"]


def test_filtres_invalides(client: TestClient) -> None:
    assert client.get("/api/debogage/entrees", params={"niveau_min": "bavard"}).status_code == 422
    assert client.get("/api/debogage/entrees", params={"depuis": "hier"}).status_code == 422


def test_resume(client: TestClient) -> None:
    r = client.get("/api/debogage/resume", params={"minutes": 60 * 24 * 365}).json()
    assert r["par_niveau"]["ERROR"] == 1 and r["par_niveau"]["TRACE"] == 0
    assert r["processus"] == ["agent:principal", "interface", "superviseur"]
    assert "estran.boucle" in r["composants"]
    assert r["modules_spans"] == ["boucle"]


def test_export_jsonl(client: TestClient) -> None:
    r = client.get("/api/debogage/export", params={"niveau_min": "INFO"})
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    lignes = r.text.strip().splitlines()
    assert len(lignes) == 3
    assert '"Superviseur démarré"' in lignes[0]  # ordre chronologique


def test_niveaux_a_chaud(client: TestClient, dossier: DossierDonnees) -> None:
    etat = client.get("/api/debogage/niveaux").json()
    assert etat["global"] == "INFO" and etat["surcharges"] == []
    assert etat["tiers"]["litellm"] == "WARNING"
    refus = client.put("/api/debogage/niveaux", json={"composant": "x", "niveau": "DEBUG"})
    assert refus.status_code == 403  # en-tête X-Estran exigé
    r = client.put(
        "/api/debogage/niveaux", json={"composant": "estran.api", "niveau": "trace"},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200
    (s,) = r.json()["surcharges"]
    assert s["niveau"] == "TRACE" and s["expire_le"] is not None  # 60 min par défaut
    assert (dossier.racine / "journaux" / "niveaux.json").is_file()
    sans_limite = client.put(
        "/api/debogage/niveaux", json={"niveau": "DEBUG", "duree_min": 0}, headers=ECRITURE
    ).json()
    assert {"composant": "", "niveau": "DEBUG", "expire_le": None} in sans_limite["surcharges"]
    mauvais = client.put("/api/debogage/niveaux", json={"niveau": "x"}, headers=ECRITURE)
    assert mauvais.status_code == 422
    r = client.delete("/api/debogage/niveaux", params={"composant": "estran.api"},
                      headers=ECRITURE)  # fmt: skip
    assert [s["composant"] for s in r.json()["surcharges"]] == [""]


def test_fichiers(client: TestClient, dossier: DossierDonnees) -> None:
    dossier_journaux = dossier.racine / "journaux"
    dossier_journaux.mkdir(exist_ok=True)
    (dossier_journaux / "bureau.log").write_text(
        "".join(f"ligne {i} WARNING\n" if i % 2 else f"ligne {i}\n" for i in range(10)),
        encoding="utf-8",
    )
    (dossier_journaux / "niveaux.json").write_text("{}")
    noms = [f["nom"] for f in client.get("/api/debogage/fichiers").json()["fichiers"]]
    assert noms == ["bureau.log"]
    r = client.get("/api/debogage/fichiers/bureau.log", params={"lignes": 3}).json()
    assert r["lignes"] == ["ligne 7 WARNING", "ligne 8", "ligne 9 WARNING"]
    r = client.get("/api/debogage/fichiers/bureau.log", params={"texte": "warning"}).json()
    assert len(r["lignes"]) == 5
    assert client.get("/api/debogage/fichiers/..%2Festran.yaml").status_code == 404
    assert client.get("/api/debogage/fichiers/absent.log").status_code == 404


def test_erreurs_de_l_interface_au_journal(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="estran.interface.client")
    corps = {"message": "TypeError: x is undefined", "pile": "at Page (Couts.tsx:12)",
             "page": "#/couts"}  # fmt: skip
    assert client.post("/api/debogage/client", json=corps, headers=ECRITURE).json() == {
        "retenu": True
    }
    (enregistrement,) = [r for r in caplog.records if r.name == "estran.interface.client"]
    assert enregistrement.levelno == logging.ERROR
    assert enregistrement.page == "#/couts"  # type: ignore[attr-defined]
    for _ in range(40):
        dernier = client.post("/api/debogage/client", json=corps, headers=ECRITURE).json()
    assert dernier == {"retenu": False}  # plafond par minute


def test_requetes_en_echec_journalisees(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="estran.api")
    client.get("/api/debogage/entrees", params={"niveau_min": "bavard"})
    assert any(
        r.levelno == logging.WARNING and "422" in r.getMessage()
        for r in caplog.records if r.name == "estran.api"
    )  # fmt: skip

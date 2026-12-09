"""Export OTLP/HTTP JSON (EF-MON-05, ADR 0039)."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from estran.core.config import ConfigOTLP, ConfigTelemetrie
from estran.interfaces.types import Evenement, StatutEvenement
from estran.modules.telemetrie import PuitsOTLP
from estran.modules.telemetrie.otlp import en_tetes, requete_otlp

DEBUT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _ev(nom: str = "boucle.tour", erreur: bool = False, parent: str | None = None) -> Evenement:
    return Evenement(
        module=nom.split(".")[0], nom=nom, debut=DEBUT, fin=DEBUT + timedelta(milliseconds=250),
        id_parent=parent, statut=StatutEvenement.ERREUR if erreur else StatutEvenement.OK,
        attributs={"agent": "principal", "tokens": 12, "cout": 0.5, "ok": True,
                   "etapes": ["micro"], "detail": {"a": 1}, "vide": None},
    )  # fmt: skip


def test_format_otlp_json() -> None:
    e = _ev(erreur=True, parent="ab" * 8)
    corps = requete_otlp([e], "estran-test")
    ressource = corps["resourceSpans"][0]
    assert {"key": "service.name", "value": {"stringValue": "estran-test"}} in ressource[
        "resource"
    ]["attributes"]
    span = ressource["scopeSpans"][0]["spans"][0]
    assert span["traceId"] == e.id_trace and len(span["traceId"]) == 32
    assert span["spanId"] == e.id_span and span["parentSpanId"] == "ab" * 8
    assert span["startTimeUnixNano"] == str(int(DEBUT.timestamp()) * 10**9)
    assert int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"]) == 250_000_000
    assert span["status"] == {"code": 2}
    attributs = {a["key"]: a["value"] for a in span["attributes"]}
    assert attributs["tokens"] == {"intValue": "12"} and attributs["ok"] == {"boolValue": True}
    assert attributs["cout"] == {"doubleValue": 0.5}
    assert attributs["etapes"] == {"arrayValue": {"values": [{"stringValue": "micro"}]}}
    assert attributs["estran.module"] == {"stringValue": "boucle"}
    assert "vide" not in attributs
    json.dumps(corps)  # sérialisable tel quel


def test_en_tetes() -> None:
    assert en_tetes("Authorization=Bearer a=b, X-Org = moi,invalide") == {
        "Authorization": "Bearer a=b", "X-Org": "moi",
    }  # fmt: skip
    assert en_tetes(None) == {}


def test_lots_file_bornee_et_pannes(caplog: pytest.LogCaptureFixture) -> None:
    envois: list[dict[str, Any]] = []
    panne = {"active": False}

    def envoyer(corps: dict[str, Any]) -> None:
        if panne["active"]:
            raise ConnectionError("récepteur injoignable")
        envois.append(corps)

    puits = PuitsOTLP(
        ConfigOTLP(actif=True, taille_file=100, taille_lot=40), envoyer=envoyer, demarrer=False
    )
    for _ in range(150):
        puits.recevoir(_ev())
    assert puits.stats.ecartes == 50  # jamais de blocage : l'excédent est compté
    puits.vider_maintenant()
    assert [len(c["resourceSpans"][0]["scopeSpans"][0]["spans"]) for c in envois] == [40, 40, 20]
    panne["active"] = True
    puits.recevoir(_ev())
    puits.vider_maintenant()
    assert puits.stats.echecs == 1 and puits.stats.envoyes == 100
    assert "Export OTLP impossible" in caplog.text
    puits.fermer()


def test_envoi_http_reel_avec_en_tetes() -> None:
    recus: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    class Recepteur(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            corps = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            recus.append((self.path, dict(self.headers), corps))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args: object) -> None:
            pass

    serveur = HTTPServer(("127.0.0.1", 0), Recepteur)
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        config = ConfigOTLP(actif=True, url=f"http://127.0.0.1:{serveur.server_port}/")
        puits = PuitsOTLP(config, entetes={"Authorization": "Bearer jeton"}, demarrer=False)
        puits.recevoir(_ev())
        puits.fermer()
    finally:
        serveur.shutdown()
    chemin, entetes, corps = recus[0]
    assert chemin == "/v1/traces"
    assert entetes["Authorization"] == "Bearer jeton"
    assert entetes["Content-Type"] == "application/json"
    assert corps["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == "boucle.tour"


def test_coupe_par_defaut() -> None:
    assert ConfigTelemetrie().otlp.actif is False

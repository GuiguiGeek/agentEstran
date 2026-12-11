"""Dialogue vocal : transcription relayée au serveur Whisper local (ADR 0074)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api import voix as module_voix
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1", "Content-Type": "audio/wav"}


@pytest.fixture
def contexte(tmp_path: Path) -> Iterator[ContexteApi]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    c = ContexteApi(d, tmp_path / "interface.yaml")
    yield c
    c.fermer()


def _regler(contexte: ContexteApi, **voix: Any) -> None:
    contexte.fichier_interface.write_text(yaml.safe_dump({"voix": voix}), "utf-8")


def test_sans_serveur_la_transcription_explique_quoi_faire(contexte: ContexteApi) -> None:
    client = TestClient(creer_application(contexte), base_url=BASE)
    r = client.get("/api/voix").json()
    assert r["transcription"] is False and "whisper-server" in r["aide"]
    refus = client.post("/api/voix/transcrire", content=b"RIFF", headers=ECRITURE)
    assert refus.status_code == 409 and "whisper" in refus.json()["detail"]


@pytest.mark.parametrize("format_", ["whisper.cpp", "openai"])
def test_transcription_relayee(
    contexte: ContexteApi, monkeypatch: pytest.MonkeyPatch, format_: str
) -> None:
    recu: dict[str, Any] = {}

    def serveur(requete: httpx.Request) -> httpx.Response:
        recu["url"] = str(requete.url)
        recu["corps"] = requete.content
        return httpx.Response(200, json={"text": "  Bonjour   Estran \n"})

    vrai = httpx.AsyncClient
    monkeypatch.setattr(
        module_voix.httpx, "AsyncClient",
        lambda **kw: vrai(transport=httpx.MockTransport(serveur), **kw),
    )  # fmt: skip
    _regler(contexte, transcription_adresse="http://127.0.0.1:8178/inference",
            transcription_format=format_)  # fmt: skip
    client = TestClient(creer_application(contexte), base_url=BASE)
    r = client.post("/api/voix/transcrire", content=b"RIFF-audio", headers=ECRITURE)
    assert r.status_code == 200, r.text
    assert r.json() == {"texte": "Bonjour Estran"}
    assert recu["url"] == "http://127.0.0.1:8178/inference"
    assert b"RIFF-audio" in recu["corps"] and b'name="language"' in recu["corps"]
    assert (b'name="model"' in recu["corps"]) is (format_ == "openai")


def test_serveur_injoignable(contexte: ContexteApi) -> None:
    _regler(contexte, transcription_adresse="http://127.0.0.1:9/inference")
    client = TestClient(creer_application(contexte), base_url=BASE)
    r = client.post("/api/voix/transcrire", content=b"RIFF", headers=ECRITURE)
    assert r.status_code == 502 and "ne répond pas" in r.json()["detail"]

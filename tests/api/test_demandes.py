"""Demandes en langage courant : proposition d'agent et de carte (ADR 0059)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.core.appel_modeles import ResultatAppel
from estran.core.registre_modeles import Role
from estran.interfaces.types import MessageModele, ReponseModele
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


class Faux:
    async def generer_pour_role(
        self,
        role: Role,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        contenu = json.dumps(
            {"agent": "codeur", "confiance": 0.8, "motif": "Du code.", "projet": "estran",
             "titre": "Corriger la CI", "priorite": 2, "criteres": ["CI verte"]}
        )  # fmt: skip
        return ResultatAppel(reponse=ReponseModele(contenu=contenu, cout=0.02), modele="m")


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "codeur", "veilleur"])
    config = tmp_path / "config"
    config.mkdir()
    (config / "agents.yaml").write_text(
        "agents:\n"
        "  codeur: {titre: Développeur, competences: [python]}\n"
        "  veilleur: {titre: Veille, suspendu: true}\n",
        "utf-8",
    )
    return d


def _client(dossier: DossierDonnees, tmp_path: Path, **options: Any) -> Iterator[TestClient]:
    c = ContexteApi(dossier, tmp_path / "config" / "interface.yaml", **options)
    yield TestClient(creer_application(c), base_url=BASE)
    c.fermer()


@pytest.fixture
def client(dossier: DossierDonnees, tmp_path: Path) -> Iterator[TestClient]:
    yield from _client(dossier, tmp_path, repartition=Faux)


def test_proposition_par_le_modele_sans_rien_creer(client: TestClient) -> None:
    r = client.post(
        "/api/demandes/proposer", json={"texte": "La CI est rouge, répare-la"}, headers=ECRITURE
    )
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["agent"], p["decideur"], p["carte"]["titre"]) == (
        "codeur",
        "modele",
        "Corriger la CI",
    )
    assert p["carte"]["description"] == "La CI est rouge, répare-la"
    # L'agent suspendu n'est pas proposé.
    assert [c["nom"] for c in p["candidats"]] == ["codeur", "principal"]
    assert client.get("/api/agents/codeur/kanban").json()["cartes"] == []
    # Le coût est compté à l'agent proposé.
    couts = client.get("/api/couts").json()
    assert "codeur" in json.dumps(couts)


def test_agent_impose_et_erreurs(client: TestClient) -> None:
    r = client.post(
        "/api/demandes/proposer", json={"texte": "Bonjour", "agent": "principal"}, headers=ECRITURE
    )
    assert (r.status_code, r.json()["decideur"]) == (200, "impose")
    r = client.post(
        "/api/demandes/proposer", json={"texte": "x", "agent": "veilleur"}, headers=ECRITURE
    )
    assert r.status_code == 422
    assert client.post("/api/demandes/proposer", json={"texte": "x"}).status_code == 403


def test_sans_modele_repli_par_mots_cles(dossier: DossierDonnees, tmp_path: Path) -> None:
    for client in _client(dossier, tmp_path):
        r = client.post(
            "/api/demandes/proposer", json={"texte": "Un script python à écrire"}, headers=ECRITURE
        )
        assert r.status_code == 200, r.text
        assert (r.json()["agent"], r.json()["decideur"]) == ("codeur", "mots_cles")

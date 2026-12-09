"""Créer, cloner, suspendre et supprimer des agents (EF-AGT-05, ADR 0036)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.cli import main
from estran.core.multi_agents import Abonnements, ProfilAgent, charger_agents, dossier_profils
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.modules.superviseur.gestion import MARQUEUR_SUSPENSION, GestionAgents
from estran.persistance import DossierDonnees, initialiser

AGENTS_YAML = """\
salons:
  - nom: general
  - nom: code
agents:
  principal:
    role: generaliste
    abonnements: {salons: [general]}
"""


@pytest.fixture
def config(tmp_path: Path) -> Path:
    fichier = tmp_path / "config" / "agents.yaml"
    fichier.parent.mkdir()
    fichier.write_text(AGENTS_YAML, encoding="utf-8")
    return fichier


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


def test_profils_d_agents_d_fusionnes(config: Path) -> None:
    profils = dossier_profils(config)
    profils.mkdir()
    (profils / "veilleur.yaml").write_text("role: veilleur\nabonnements: {salons: [code]}\n")
    charge = charger_agents(config)
    assert charge.profil("veilleur").role == "veilleur"
    assert charge.profil("principal").role == "generaliste"
    (profils / "principal.yaml").write_text("role: autre\n")
    with pytest.raises(ErreurConfiguration, match="déjà décrit"):
        charger_agents(config)
    (profils / "principal.yaml").unlink()
    (profils / "veilleur.yaml").write_text("abonnements: {salons: [inconnu]}\n")
    with pytest.raises(ErreurConfiguration):
        charger_agents(config)


def test_creer_un_agent_ecrit_ses_donnees_et_son_profil(
    dossier: DossierDonnees, config: Path
) -> None:
    gestion = GestionAgents(dossier, config)
    profil = ProfilAgent(role="testeur", competences=["pytest"],
                         abonnements=Abonnements(salons=["code"]))  # fmt: skip
    gestion.creer("testeur", profil)
    assert dossier.agent_db("testeur").is_file()
    assert charger_agents(config).profil("testeur").competences == ["pytest"]
    assert "testeur" in (dossier_profils(config) / "testeur.yaml").read_text("utf-8")
    assert gestion.voulus() == (["principal", "testeur"], {})

    with pytest.raises(ErreurPermanente, match="existe déjà"):
        gestion.creer("testeur")
    with pytest.raises(ErreurConfiguration):
        gestion.creer("Majuscules")
    with pytest.raises(ErreurConfiguration):  # salon inconnu : rien n'est écrit
        gestion.creer("autre", ProfilAgent(abonnements=Abonnements(salons=["nulle-part"])))
    assert not (dossier_profils(config) / "autre.yaml").exists()
    assert "autre" not in dossier.agents_existants()


def test_creer_sans_profil(dossier: DossierDonnees, config: Path, tmp_path: Path) -> None:
    gestion = GestionAgents(dossier, config)
    gestion.creer("simple")  # profil par défaut, écrit pour être visible
    assert (dossier_profils(config) / "simple.yaml").is_file()
    # Un agent décrit dans agents.yaml mais sans données garde son profil.
    autre = GestionAgents(DossierDonnees(tmp_path / "vide"), config)
    autre.creer("principal")
    assert not (dossier_profils(config) / "principal.yaml").exists()


def test_cloner_copie_le_profil_et_sur_demande_le_rag(
    dossier: DossierDonnees, config: Path
) -> None:
    gestion = GestionAgents(dossier, config)
    rag = dossier.dossier_agent("principal") / "rag.db"
    with sqlite3.connect(rag) as base:
        base.execute("CREATE TABLE t (x)")
        base.execute("INSERT INTO t VALUES (42)")
    gestion.cloner("principal", "jumeau", avec_rag=True)
    gestion.cloner("principal", "sans-rag")
    assert charger_agents(config).profil("jumeau").abonnements.salons == ["general"]
    with sqlite3.connect(dossier.dossier_agent("jumeau") / "rag.db") as base:
        assert base.execute("SELECT x FROM t").fetchone() == (42,)
    assert not (dossier.dossier_agent("sans-rag") / "rag.db").exists()
    with pytest.raises(ErreurPermanente, match="inconnu"):
        gestion.cloner("fantome", "x")


def test_suspendre_reprendre_puis_supprimer(dossier: DossierDonnees, config: Path) -> None:
    etat: dict[str, Any] = {"agents": {"testeur": {"pid": 12, "etat": "actif"}}}
    gestion = GestionAgents(dossier, config, etat_superviseur=lambda: etat)
    gestion.creer("testeur")
    with pytest.raises(ErreurPermanente, match="Suspendre"):
        gestion.supprimer("testeur")

    gestion.suspendre("testeur", "Vacances")
    assert (dossier.dossier_agent("testeur") / MARQUEUR_SUSPENSION).is_file()
    assert gestion.voulus() == (["principal"], {"testeur": "Vacances"})
    gestion.reprendre("testeur")
    assert gestion.voulus()[0] == ["principal", "testeur"]

    gestion.suspendre("testeur")
    with pytest.raises(ErreurPermanente, match="tourne encore"):
        gestion.supprimer("testeur")
    etat["agents"]["testeur"] = {"pid": None, "etat": "suspendu"}
    corbeille = gestion.supprimer("testeur")
    assert "testeur" not in dossier.agents_existants()
    assert (corbeille / "donnees" / "agent.db").is_file()
    assert (corbeille / "testeur.yaml").is_file()
    assert "testeur" not in charger_agents(config).agents


def test_suspension_par_le_profil(dossier: DossierDonnees, config: Path) -> None:
    config.write_text(AGENTS_YAML + "    suspendu: true\n", encoding="utf-8")
    gestion = GestionAgents(dossier, config)
    assert gestion.voulus() == ([], {"principal": "Suspendu dans la configuration (agents.yaml)."})
    with pytest.raises(ErreurConfiguration, match="suspendu: true"):
        gestion.reprendre("principal")


def test_api_de_gestion(dossier: DossierDonnees, config: Path, tmp_path: Path) -> None:
    entetes = {"X-Estran": "1"}
    sans = TestClient(
        creer_application(ContexteApi(dossier, tmp_path / "i.yaml")), base_url="http://127.0.0.1"
    )
    assert sans.post("/api/agents", json={"nom": "x"}, headers=entetes).status_code == 503

    contexte = ContexteApi(dossier, tmp_path / "i.yaml", gestion=GestionAgents(dossier, config))
    client = TestClient(creer_application(contexte), base_url="http://127.0.0.1")
    cree = client.post(
        "/api/agents", json={"nom": "veilleur", "profil": {"role": "veilleur"}}, headers=entetes
    )
    assert cree.status_code == 201 and cree.json()["profil"]["role"] == "veilleur"
    assert client.post("/api/agents", json={"nom": "veilleur"}, headers=entetes).status_code == 409
    invalide = client.post(
        "/api/agents", json={"nom": "y", "profil": {"inconnu": 1}}, headers=entetes
    )
    assert invalide.status_code == 422
    clone = client.post("/api/agents/veilleur/cloner", json={"nom": "veilleur-2"}, headers=entetes)
    assert clone.status_code == 201
    url = "/api/agents/veilleur-2/suspension"
    assert client.put(url, json={"suspendu": True, "motif": "test"}, headers=entetes).is_success
    supprime = client.delete("/api/agents/veilleur-2", headers=entetes)
    assert supprime.status_code == 200 and "corbeille" in supprime.json()
    assert client.put(
        "/api/agents/veilleur/suspension", json={"suspendu": False}, headers=entetes
    ).is_success
    assert client.delete("/api/agents/veilleur", headers=entetes).status_code == 409
    contexte.fermer()
    sans.close()


def test_cli_de_gestion(tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    racine = str(tmp_path / "d")
    options = ["--racine", racine, "--agents", str(config)]
    assert main(["agents", *options, "creer", "testeur", "--role", "testeur",
                 "--salons", "code", "--competences", "pytest,ruff"]) == 0  # fmt: skip
    assert charger_agents(config).profil("testeur").competences == ["pytest", "ruff"]
    assert main(["agents", *options, "cloner", "testeur", "testeur-bis"]) == 0
    assert main(["agents", *options, "supprimer", "testeur-bis"]) == 1
    assert "Suspendre" in capsys.readouterr().err
    assert main(["agents", *options, "suspendre", "testeur-bis", "plus", "utile"]) == 0
    assert main(["agents", *options, "supprimer", "testeur-bis"]) == 0
    assert main(["agents", *options, "reprendre", "testeur"]) == 0
    sortie = capsys.readouterr().out
    assert "corbeille" in sortie and "repris" in sortie
    assert "testeur-bis" not in DossierDonnees(Path(racine)).agents_existants()

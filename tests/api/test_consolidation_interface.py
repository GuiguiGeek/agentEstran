"""Lot 7 : approbations, bible, mémoire, sources et compétences dans l'interface (ADR 0048)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.core.liaison import TypeMessage
from estran.interfaces.types import (
    Acteur,
    Carte,
    Competence,
    DemandeApprobation,
    EntreeBible,
    EtageMemoire,
    EtatCarte,
    NatureEntreeBible,
    Souvenir,
)
from estran.modules.competences.sqlite import CompetencesSQLite
from estran.modules.controle import RegistreApprobationsSQLite
from estran.modules.memoire.bible import BibleSQLite
from estran.modules.memoire.memoire import MemoireSQLite
from estran.modules.rag.sources import Source, charger, inscrire
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def commandes() -> list[tuple[str, TypeMessage]]:
    return []


@pytest.fixture
def contexte(
    dossier: DossierDonnees, tmp_path: Path, commandes: list[tuple[str, TypeMessage]]
) -> Iterator[ContexteApi]:
    async def commander(agent: str, type_: TypeMessage, _champs: Mapping[str, Any]) -> bool:
        commandes.append((agent, type_))
        return True

    (tmp_path / "config").mkdir()
    c = ContexteApi(
        dossier,
        tmp_path / "interface.yaml",
        commander=commander,
        dossier_config=tmp_path / "config",
    )
    yield c
    c.fermer()


@pytest.fixture
def client(contexte: ContexteApi) -> TestClient:
    return TestClient(creer_application(contexte), base_url=BASE)


def _demande_en_attente(dossier: DossierDonnees, contexte: ContexteApi) -> tuple[str, str]:
    async def preparer() -> tuple[str, str]:
        kanban = contexte.kanban("principal")
        id_carte = await kanban.creer(Carte(projet="Estran", titre="Publier la version"))
        await kanban.prendre_prochaine("principal", 60)
        await kanban.transitionner(
            id_carte, EtatCarte.EN_ATTENTE_APPROBATION, acteur=Acteur.AGENT, agent="principal"
        )
        registre = RegistreApprobationsSQLite(dossier.commun_db)
        try:
            demande = await registre.creer(DemandeApprobation(
                agent="principal", projet="Estran", carte=id_carte, boucle="B1",
                titre_carte="Publier la version", cle="publier", outil="git_push",
                raison="Pousser l'étiquette v1.0", cout_estime=0.02,
            ))  # fmt: skip
        finally:
            registre.fermer()
        return demande.id, id_carte

    return asyncio.run(preparer())


def test_ef_gui_04_approuver_depuis_l_interface(
    client: TestClient,
    dossier: DossierDonnees,
    contexte: ContexteApi,
    commandes: list[tuple[str, TypeMessage]],
) -> None:
    id_demande, id_carte = _demande_en_attente(dossier, contexte)
    demandes = client.get("/api/approbations").json()["demandes"]
    assert [d["id"] for d in demandes] == [id_demande]
    assert demandes[0]["raison"] == "Pousser l'étiquette v1.0"

    reponse = client.post(
        f"/api/approbations/{id_demande}", json={"reponse": "approuvee"}, headers=ECRITURE
    )
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["demande"]["canal"] == "interface"
    assert reponse.json()["agent_reveille"] is True
    assert commandes == [("principal", TypeMessage.REPRENDRE)]
    carte = asyncio.run(contexte.kanban("principal").lire(id_carte))
    assert carte.etat is EtatCarte.EN_COURS
    assert client.get("/api/approbations").json()["demandes"] == []

    deja = client.post(
        f"/api/approbations/{id_demande}", json={"reponse": "refusee"}, headers=ECRITURE
    )
    assert deja.status_code == 409
    inconnue = client.post("/api/approbations/X", json={"reponse": "refusee"}, headers=ECRITURE)
    assert inconnue.status_code == 404


def test_ef_gui_04_modifier_exige_une_consigne(
    client: TestClient, dossier: DossierDonnees, contexte: ContexteApi
) -> None:
    id_demande, _ = _demande_en_attente(dossier, contexte)
    vide = client.post(
        f"/api/approbations/{id_demande}", json={"reponse": "modifiee"}, headers=ECRITURE
    )
    assert vide.status_code == 422
    ok = client.post(
        f"/api/approbations/{id_demande}",
        json={"reponse": "modifiee", "commentaire": "Pousse sur la branche de test."},
        headers=ECRITURE,
    )
    assert ok.json()["demande"]["commentaire"] == "Pousse sur la branche de test."


def test_question_non_bloquante_repondue_depuis_l_interface(
    client: TestClient,
    dossier: DossierDonnees,
    contexte: ContexteApi,
    commandes: list[tuple[str, TypeMessage]],
) -> None:
    """ADR 0092 : une question se règle par une réponse écrite, remise à la carte."""
    from estran.interfaces.types import NatureDemande

    async def preparer() -> str:
        registre = RegistreApprobationsSQLite(dossier.commun_db)
        try:
            demande = await registre.creer(DemandeApprobation(
                agent="principal", carte="C1", boucle="B1", cle="q",
                nature=NatureDemande.QUESTION, outil="interpeller_proprietaire",
                raison="Quel ton pour le courriel ?", parametres={"categorie": "arbitrage"},
            ))  # fmt: skip
        finally:
            registre.fermer()
        return demande.id

    id_demande = asyncio.run(preparer())
    assert [d["nature"] for d in client.get("/api/approbations").json()["demandes"]] == ["question"]
    url = f"/api/approbations/{id_demande}"
    assert client.post(url, json={"reponse": "approuvee"}, headers=ECRITURE).status_code == 422
    vide = client.post(url, json={"reponse": "repondue"}, headers=ECRITURE)
    assert vide.status_code == 422
    ok = client.post(
        url, json={"reponse": "repondue", "commentaire": "Ton cordial."}, headers=ECRITURE
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["demande"]["reponse"] == "repondue"
    assert commandes == [("principal", TypeMessage.MESSAGE)]  # pas de reprise de carte


def test_ef_qua_03_bible_retrouvable_depuis_le_tableau_de_bord(
    client: TestClient, dossier: DossierDonnees
) -> None:
    async def remplir() -> None:
        bible = BibleSQLite(dossier.agent_db("principal"))
        try:
            await bible.ajouter(EntreeBible(
                projet="Estran", enonce="SQLite pour la persistance",
                justification="Embarqué, sans serveur", alternatives=["PostgreSQL"],
            ))  # fmt: skip
            await bible.ajouter(EntreeBible(
                projet="Estran", nature=NatureEntreeBible.ACTION, enonce="Étiquette v1.0 poussée",
                details={"outil": "git_push"},
            ))  # fmt: skip
            await bible.ajouter(EntreeBible(projet="Maison", enonce="Chauffage au bois"))
        finally:
            bible.fermer()

    asyncio.run(remplir())
    tout = client.get("/api/bible").json()
    assert tout["agent"] == "principal" and tout["projets"] == ["Estran", "Maison"]
    assert tout["projet"] == "Estran"
    assert [e["enonce"] for e in tout["entrees"]] == [
        "Étiquette v1.0 poussée",
        "SQLite pour la persistance",
    ]
    actions = client.get("/api/bible", params={"nature": "action"}).json()["entrees"]
    assert [e["details"]["outil"] for e in actions] == ["git_push"]
    trouve = client.get("/api/bible", params={"projet": "Estran", "q": "persistance"}).json()
    assert [e["enonce"] for e in trouve["entrees"]] == ["SQLite pour la persistance"]
    assert client.get("/api/bible", params={"agent": "inconnu"}).status_code == 404


def test_ef_gui_05_supprimer_un_souvenir(client: TestClient, dossier: DossierDonnees) -> None:
    async def ecrire() -> str:
        memoire = MemoireSQLite(dossier.agent_db("principal"))
        try:
            s = await memoire.ecrire(
                Souvenir(etage=EtageMemoire.TRANSPROJET, contenu="Guillaume préfère le tutoiement")
            )
        finally:
            memoire.fermer()
        return s.id

    id_souvenir = asyncio.run(ecrire())
    souvenirs = client.get("/api/agents/principal/memoire").json()["souvenirs"]
    assert [s["contenu"] for s in souvenirs] == ["Guillaume préfère le tutoiement"]
    assert client.delete(f"/api/agents/principal/memoire/{id_souvenir}").status_code == 403
    supprime = client.delete(f"/api/agents/principal/memoire/{id_souvenir}", headers=ECRITURE)
    assert supprime.status_code == 200
    assert client.get("/api/agents/principal/memoire").json()["souvenirs"] == []
    encore = client.delete(f"/api/agents/principal/memoire/{id_souvenir}", headers=ECRITURE)
    assert encore.status_code == 404


def test_ef_gui_05_retirer_une_source(
    client: TestClient, contexte: ContexteApi, tmp_path: Path
) -> None:
    inscrire(
        contexte.config,
        Source(agent="principal", nom="notes", type="dossier", cible=str(tmp_path)),
    )
    sources = client.get("/api/rag/sources").json()["sources"]
    assert [(s["agent"], s["nom"], s["type"]) for s in sources] == [
        ("principal", "notes", "dossier")
    ]
    retrait = client.delete("/api/agents/principal/rag/sources/notes", headers=ECRITURE)
    assert retrait.status_code == 200 and retrait.json()["declaration_retiree"] is True
    assert charger(contexte.config).sources == []
    absente = client.delete("/api/agents/principal/rag/sources/notes", headers=ECRITURE)
    assert absente.status_code == 404


def test_competences_partagees_visibles(client: TestClient, dossier: DossierDonnees) -> None:
    async def enregistrer() -> None:
        magasin = CompetencesSQLite(dossier.commun_db)
        try:
            for nom, partagee in (("publier-une-version", True), ("ranger-les-notes", False)):
                await magasin.enregistrer(Competence(
                    nom=nom, description=f"Procédure {nom}", agent="principal",
                    partagee=partagee, contenu=f"---\nnom: {nom}\ndescription: x\n---\n# Étapes\n",
                ))  # fmt: skip
        finally:
            magasin.fermer()

    asyncio.run(enregistrer())
    liste = client.get("/api/competences").json()["competences"]
    assert [(c["nom"], c["partagee"]) for c in liste] == [
        ("publier-une-version", True),
        ("ranger-les-notes", False),
    ]

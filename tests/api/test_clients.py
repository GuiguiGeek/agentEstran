"""API à jeton pour les programmes clients (ADR 0096).

- jeton porteur seule clé de ``/api/client`` ; créé et retiré depuis l'interface, empreinte
  seule gardée ; un jeton retiré est refusé tout de suite ;
- une demande devient une carte ordinaire du kanban de l'agent du jeton, visible du seul jeton
  créateur ; idempotence, plafond de cartes actives ;
- le client suit l'état et lit le livrable, peut annuler ; il ne tranche aucune approbation
  et n'écrit jamais dans une boucle en cours.
"""

from __future__ import annotations

import asyncio
import json
import stat
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.authentification import definir_mot_de_passe, gardien_pour
from estran.api.clients import CARTES_ACTIVES_MAX
from estran.api.jetons_api import NOM_JETONS, RegistreJetonsApi
from estran.core.config import ConfigApi
from estran.core.liaison import TypeMessage
from estran.core.masquage import Masqueur
from estran.interfaces.types import Acteur, EtatCarte
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
MOT_DE_PASSE = "marée-basse-2026!"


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
    definir_mot_de_passe(dossier.racine, MOT_DE_PASSE)
    c = ContexteApi(
        dossier,
        tmp_path / "interface.yaml",
        commander=commander,
        dossier_config=tmp_path / "config",
        acces=gardien_pour(ConfigApi(), dossier.racine),
    )
    yield c
    c.fermer()


@pytest.fixture
def session(contexte: ContexteApi) -> TestClient:
    """Client connecté comme propriétaire (cookie de session)."""
    client = TestClient(creer_application(contexte), base_url=BASE)
    r = client.post("/api/session", json={"mot_de_passe": MOT_DE_PASSE}, headers=ECRITURE)
    assert r.status_code == 200, r.text
    return client


def creer_jeton(session: TestClient, **champs: Any) -> tuple[str, dict[str, Any]]:
    corps = {"nom": "Domotique", "agent": "principal", **champs}
    r = session.post("/api/jetons-api", json=corps, headers=ECRITURE)
    assert r.status_code == 201, r.text
    return r.json()["valeur"], r.json()["jeton"]


def porteur(jeton: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {jeton}"}


def demander(client: TestClient, jeton: str, texte: str = "Résume la météo", **en_tetes: str
             ) -> dict[str, Any]:  # fmt: skip
    r = client.post(
        "/api/client/cartes", json={"demande": texte}, headers={**porteur(jeton), **en_tetes}
    )
    assert r.status_code == 201, r.text
    carte: dict[str, Any] = r.json()
    return carte


def test_jeton_seule_cle_et_empreinte_seule_gardee(
    session: TestClient, dossier: DossierDonnees
) -> None:
    assert session.get("/api/client").status_code == 401
    jeton, fiche = creer_jeton(session)
    assert jeton.startswith("estran_") and len(jeton) > 40
    assert "empreinte" not in fiche and fiche["debut"] == jeton[:11]
    fichier = dossier.racine / NOM_JETONS
    assert jeton not in fichier.read_text(encoding="utf-8")
    assert stat.S_IMODE(fichier.stat().st_mode) == 0o600
    # Ni cookie, ni en-tête X-Estran, ni hôte local exigés : le jeton suffit.
    nu = TestClient(session.app, base_url="https://estran.exemple.ts.net")
    r = nu.get("/api/client", headers=porteur(jeton))
    assert r.status_code == 200, r.text
    assert r.json()["agent"] == "principal" and r.json()["client"] == "Domotique"
    assert nu.get("/api/client", headers=porteur(jeton + "x")).status_code == 401
    assert nu.get("/api/client", headers={"Authorization": jeton}).status_code == 401
    # Le jeton n'ouvre rien d'autre que /api/client.
    for chemin in ("/api/etat", "/api/approbations", "/api/jetons-api", "/api/clientele"):
        refus = nu.get(chemin, headers={**porteur(jeton), "Host": "127.0.0.1"})
        assert refus.status_code in {401, 421}, chemin
    liste = session.get("/api/jetons-api").json()["jetons"]
    assert [j["nom"] for j in liste] == ["Domotique"]
    assert liste[0]["derniere_utilisation"] is not None
    assert session.delete(f"/api/jetons-api/{fiche['id']}", headers=ECRITURE).status_code == 200
    assert nu.get("/api/client", headers=porteur(jeton)).status_code == 401
    assert session.delete(f"/api/jetons-api/{fiche['id']}", headers=ECRITURE).status_code == 404


def test_jeton_pour_un_agent_inconnu_refuse(session: TestClient) -> None:
    r = session.post("/api/jetons-api", json={"nom": "X", "agent": "fantome"}, headers=ECRITURE)
    assert r.status_code == 404


def test_une_demande_devient_une_carte_ordinaire(
    session: TestClient, contexte: ContexteApi, commandes: list[tuple[str, TypeMessage]]
) -> None:
    jeton, _ = creer_jeton(session, projet="maison")
    r = session.post(
        "/api/client/cartes",
        json={"demande": "Range le garage\nen détail", "criteres": ["Liste écrite"],
              "priorite": 2, "reference": "dom-42"},
        headers=porteur(jeton),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    vue = r.json()
    assert vue["etat"] == "a_faire" and vue["libelle_etat"] == "À faire"
    assert vue["reference"] == "dom-42" and vue["rejouee"] is False
    assert ("principal", TypeMessage.REVEILLER) in commandes
    carte = asyncio.run(contexte.kanban("principal").lire(vue["id"]))
    assert carte.projet == "maison" and carte.titre == "Range le garage"
    assert carte.criteres == ["Liste écrite"] and carte.priorite == 2
    assert carte.auteur == "api:Domotique" and "Domotique" in carte.description
    # Visible dans le kanban de l'interface comme toute carte.
    kanban = session.get("/api/agents/principal/kanban").json()
    assert [c["id"] for c in kanban["cartes"]] == [vue["id"]]
    # Un autre jeton ne voit pas la carte, ni une carte créée dans l'interface.
    autre, _ = creer_jeton(session, nom="Script")
    assert session.get(f"/api/client/cartes/{vue['id']}", headers=porteur(autre)).status_code == 404
    assert session.get("/api/client/cartes", headers=porteur(autre)).json() == {"cartes": []}
    assert [c["id"] for c in session.get(
        "/api/client/cartes", headers=porteur(jeton)).json()["cartes"]] == [vue["id"]]  # fmt: skip


def test_demande_vide_refusee(session: TestClient) -> None:
    jeton, _ = creer_jeton(session)
    for corps in ({"demande": "  "}, {"demande": ""}, {}):
        r = session.post("/api/client/cartes", json=corps, headers=porteur(jeton))
        assert r.status_code == 422, corps


def test_idempotence_rejeu_et_conflit(session: TestClient, contexte: ContexteApi) -> None:
    jeton, _ = creer_jeton(session)
    premier = demander(session, jeton, "Une tâche", **{"Idempotency-Key": "cle-1"})
    r = session.post(
        "/api/client/cartes", json={"demande": "Une tâche"},
        headers={**porteur(jeton), "Idempotency-Key": "cle-1"},
    )  # fmt: skip
    assert r.status_code == 200 and r.json()["id"] == premier["id"] and r.json()["rejouee"]
    assert len(asyncio.run(contexte.kanban("principal").lister())) == 1
    conflit = session.post(
        "/api/client/cartes", json={"demande": "Autre"},
        headers={**porteur(jeton), "Idempotency-Key": "cle-1"},
    )  # fmt: skip
    assert conflit.status_code == 409
    invalide = session.post(
        "/api/client/cartes", json={"demande": "x"},
        headers={**porteur(jeton), "Idempotency-Key": "a b"},
    )  # fmt: skip
    assert invalide.status_code == 422


def test_plafond_de_cartes_actives(session: TestClient) -> None:
    jeton, _ = creer_jeton(session)
    for i in range(CARTES_ACTIVES_MAX):
        demander(session, jeton, f"Tâche {i}")
    r = session.post("/api/client/cartes", json={"demande": "De trop"}, headers=porteur(jeton))
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_etat_suivi_et_attente_du_proprietaire(session: TestClient, contexte: ContexteApi) -> None:
    jeton, _ = creer_jeton(session)
    vue = demander(session, jeton)
    url = f"/api/client/cartes/{vue['id']}"
    tableau = contexte.kanban("principal")

    async def attendre_puis_bloquer() -> None:
        await tableau.prendre_prochaine("principal", 60)
        await tableau.transitionner(
            vue["id"], EtatCarte.EN_ATTENTE_APPROBATION, acteur=Acteur.AGENT, agent="principal"
        )

    asyncio.run(attendre_puis_bloquer())
    attente = session.get(url, headers=porteur(jeton)).json()
    assert attente["etat"] == "en_attente_approbation" and "propriétaire" in attente["attente"]
    # Aucune route pour trancher depuis un programme client.
    for chemin in ("approbation", "approuver", "message"):
        r = session.post(f"{url}/{chemin}", json={}, headers=porteur(jeton))
        assert r.status_code in {404, 405}, chemin


def test_annuler(session: TestClient) -> None:
    jeton, _ = creer_jeton(session)
    vue = demander(session, jeton)
    url = f"/api/client/cartes/{vue['id']}"
    r = session.post(f"{url}/annuler", headers=porteur(jeton))
    assert r.status_code == 200 and r.json()["etat"] == "annule" and r.json()["conclue"]
    assert "Domotique" in r.json()["motif"]
    deja = session.post(f"{url}/annuler", headers=porteur(jeton))
    assert deja.status_code == 200 and deja.json()["etat"] == "annule"


def test_flux_jusqu_a_la_conclusion(session: TestClient) -> None:
    jeton, _ = creer_jeton(session)
    vue = demander(session, jeton)
    session.post(f"/api/client/cartes/{vue['id']}/annuler", headers=porteur(jeton))
    with session.stream("GET", f"/api/client/cartes/{vue['id']}/flux", headers=porteur(jeton)) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        donnees = [json.loads(ligne[6:]) for ligne in r.iter_lines() if ligne.startswith("data: ")]
    assert [d["etat"] for d in donnees] == ["annule"]


def test_registre_relu_par_un_autre_processus(tmp_path: Path) -> None:
    registre = RegistreJetonsApi(tmp_path)
    fiche, brut = registre.creer("A", "principal")
    autre = RegistreJetonsApi(tmp_path)
    assert autre.verifier(f"Bearer {brut}") is not None
    assert registre.revoquer(fiche.id)
    assert autre.verifier(f"Bearer {brut}") is None
    assert autre.verifier(None) is None and autre.verifier("Basic abc") is None


def test_un_jeton_est_masque_dans_les_journaux(tmp_path: Path) -> None:
    _, brut = RegistreJetonsApi(tmp_path).creer("A", "principal")
    assert brut not in Masqueur().texte(f"jeton={brut}")

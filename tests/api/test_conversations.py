"""Conversations de l'accueil : demandes, réponses et tâches dans un même fil (ADR 0078)."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.conversations import contexte_conversation
from estran.core.appel_modeles import ResultatAppel
from estran.core.liaison import TypeMessage
from estran.core.registre_modeles import Role
from estran.interfaces.types import Carte, EtatCarte, MessageModele, ReponseModele
from estran.modules.conversations import Conversation, Echange, titre_de
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
CONFIG = Path(__file__).resolve().parents[2] / "config"


class Faux:
    """Modèle de pilotage simulé : rend la réponse préparée et mémorise les messages reçus."""

    def __init__(self) -> None:
        self.reponse: dict[str, Any] = {}
        self.appels: list[list[MessageModele]] = []

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele], outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None, agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.appels.append(list(messages))
        return ResultatAppel(
            reponse=ReponseModele(contenu=json.dumps(self.reponse), cout=0.0), modele="m"
        )


class Commandes:
    """Superviseur simulé : garde les commandes reçues."""

    def __init__(self) -> None:
        self.recues: list[tuple[str, TypeMessage, dict[str, Any]]] = []

    async def __call__(self, agent: str, type_: TypeMessage, champs: Mapping[str, Any]) -> bool:
        self.recues.append((agent, type_, dict(champs)))
        return True


@pytest.fixture
def faux() -> Faux:
    return Faux()


@pytest.fixture
def commandes() -> Commandes:
    return Commandes()


@pytest.fixture
def contexte(tmp_path: Path, faux: Faux, commandes: Commandes) -> Iterator[ContexteApi]:
    config = tmp_path / "config"
    config.mkdir()
    for nom in ("planification.yaml", "budgets.yaml"):
        shutil.copy(CONFIG / nom, config / nom)
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "codeur"])
    c = ContexteApi(d, config / "interface.yaml", repartition=lambda: faux, commander=commandes)
    yield c
    c.fermer()


@pytest.fixture
def client(contexte: ContexteApi) -> TestClient:
    return TestClient(creer_application(contexte), base_url=BASE)


def _confier(agent: str, titre: str) -> dict[str, Any]:
    return {"actions": [{"action": "confier", "parametres": {
        "agent": agent, "titre": titre, "projet": "estran"}}]}  # fmt: skip


def _ouvrir(client: TestClient, texte: str, **extra: Any) -> dict[str, Any]:
    r = client.post("/api/conversations", json={"texte": texte, **extra}, headers=ECRITURE)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def test_titre_tire_de_la_demande() -> None:
    assert titre_de("  Fais une synthèse\nen détail") == "Fais une synthèse"
    long = "mot " * 40
    t = titre_de(long)
    assert t.endswith("…") and len(t) <= 81


def test_demande_confiee_aussitot_et_suivie_dans_le_fil(
    client: TestClient, faux: Faux, contexte: ContexteApi, commandes: Commandes
) -> None:
    faux.reponse = {"reponse": "Je confie la synthèse.", **_confier("codeur", "Synthèse")}
    d = _ouvrir(client, "Fais une synthèse des issues ouvertes")
    assert d["conversation"]["titre"] == "Fais une synthèse des issues ouvertes"
    natures = [e["nature"] for e in d["echanges"]]
    assert natures == ["texte", "reponse", "tache"]
    tache = d["echanges"][2]
    assert tache["agent"] == "codeur" and tache["donnees"]["decideur"] == "modele"
    assert tache["tache"]["carte"]["titre"] == "Synthèse"
    assert tache["tache"]["libelle_etat"] == "À faire"
    assert tache["tache"]["livrable"] == "" and tache["tache"]["approbations"] == []
    # La carte existe vraiment dans le kanban de l'agent, et l'agent est réveillé.
    cartes = asyncio.run(contexte.kanban("codeur").lister())
    assert [c.titre for c in cartes] == ["Synthèse"]
    assert ("codeur", TypeMessage.REVEILLER, {}) in commandes.recues

    liste = client.get("/api/conversations").json()["conversations"]
    assert len(liste) == 1
    assert liste[0]["etat"] == "a_faire" and liste[0]["taches"] == 1


def test_suite_remise_a_la_tache_en_cours(
    client: TestClient, faux: Faux, contexte: ContexteApi, commandes: Commandes
) -> None:
    faux.reponse = _confier("codeur", "Synthèse")
    d = _ouvrir(client, "Synthèse des issues")
    id_carte = d["echanges"][-1]["carte"]
    tableau = contexte.kanban("codeur")

    async def demarrer() -> None:
        await tableau.prendre_prochaine("codeur", bail_s=60)

    asyncio.run(demarrer())
    assert asyncio.run(tableau.lire(id_carte)).etat is EtatCarte.EN_COURS
    r = client.post(
        f"/api/conversations/{d['conversation']['id']}/messages",
        json={"texte": "Ajoute l'effort estimé"}, headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    dernier = r.json()["echanges"][-1]
    assert dernier["nature"] == "transmis" and dernier["carte"] == id_carte
    assert ("codeur", TypeMessage.MESSAGE, {"texte": "Ajoute l'effort estimé"}) in commandes.recues
    # Aucune nouvelle carte.
    assert len(asyncio.run(tableau.lister())) == 1


def test_suite_apres_la_fin_cree_une_tache_avec_le_contexte(
    client: TestClient, faux: Faux, contexte: ContexteApi
) -> None:
    faux.reponse = _confier("codeur", "Synthèse")
    d = _ouvrir(client, "Synthèse des issues")
    ident = d["conversation"]["id"]
    # Le modèle reçoit l'historique et l'agent précédent, et peut choisir un autre agent.
    faux.reponse = _confier("principal", "Estimer l'effort")
    r = client.post(
        f"/api/conversations/{ident}/messages", json={"texte": "Estime l'effort"},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    dernier_user = faux.appels[-1][1].contenu
    assert isinstance(dernier_user, str)
    assert "<historique>" in dernier_user and "Propriétaire : Synthèse des issues" in dernier_user
    assert "<agent_precedent>codeur</agent_precedent>" in dernier_user
    tache = r.json()["echanges"][-1]
    assert tache["nature"] == "tache" and tache["agent"] == "principal"
    assert tache["donnees"]["decideur"] == "modele"
    carte = tache["tache"]["carte"]
    assert carte["description"].startswith("Estime l'effort")
    assert "Propriétaire : Synthèse des issues" in carte["description"]
    # Forçage explicite d'agent : preferer() impose l'agent choisi.
    faux.reponse = _confier("principal", "Corriger")
    r = client.post(
        f"/api/conversations/{ident}/messages",
        json={"texte": "Corrige le bug", "agent": "codeur"},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    tache_forcee = r.json()["echanges"][-1]
    assert tache_forcee["agent"] == "codeur" and tache_forcee["donnees"]["decideur"] == "impose"
    # En repli sans modèle exploitable, l'agent précédent est conservé.
    faux.reponse = {}
    r = client.post(
        f"/api/conversations/{ident}/messages", json={"texte": "Continue"}, headers=ECRITURE
    )
    assert r.status_code == 200, r.text
    assert r.json()["echanges"][-1]["agent"] == "codeur"
    # @nom l'emporte sur la suite.
    faux.reponse = _confier("principal", "Relire")
    r = client.post(
        f"/api/conversations/{ident}/messages", json={"texte": "@principal relis tout"},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.json()["echanges"][-1]["agent"] == "principal"


def test_changer_d_agent_avant_le_debut(
    client: TestClient, faux: Faux, contexte: ContexteApi
) -> None:
    faux.reponse = _confier("codeur", "Synthèse")
    d = _ouvrir(client, "Synthèse des issues")
    ident, tache = d["conversation"]["id"], d["echanges"][-1]
    r = client.post(
        f"/api/conversations/{ident}/taches/{tache['id']}/agent", json={"agent": "principal"},
        headers=ECRITURE,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    nouvelle = r.json()["echanges"][-1]
    assert nouvelle["agent"] == "principal" and nouvelle["carte"] != tache["carte"]
    assert nouvelle["donnees"]["remplace"] == {"agent": "codeur", "carte": tache["carte"]}
    ancienne = asyncio.run(contexte.kanban("codeur").lire(tache["carte"]))
    assert ancienne.etat is EtatCarte.ANNULE
    assert asyncio.run(contexte.kanban("principal").lire(nouvelle["carte"])).titre == "Synthèse"


def test_actions_proposees_puis_faites(client: TestClient, faux: Faux) -> None:
    faux.reponse = {"reponse": "Je note.", "actions": [
        {"action": "noter_bible", "parametres": {"agent": "principal", "projet": "estran",
                                                 "enonce": "On garde SQLite."}},
    ]}  # fmt: skip
    d = _ouvrir(client, "Note qu'on garde SQLite")
    reponse = d["echanges"][-1]
    assert reponse["nature"] == "reponse" and len(reponse["donnees"]["actions"]) == 1
    ident = d["conversation"]["id"]
    corps = {"echange": reponse["id"], "actions": [
        {"action": a["action"], "parametres": a["parametres"]}
        for a in reponse["donnees"]["actions"]]}  # fmt: skip
    r = client.post(f"/api/conversations/{ident}/actions", json=corps, headers=ECRITURE)
    assert r.status_code == 200, r.text
    bilan = r.json()["echanges"][-1]
    assert bilan["nature"] == "bilan" and bilan["donnees"]["resultats"][0]["ok"], bilan
    # Une seconde fois : refusé.
    r = client.post(f"/api/conversations/{ident}/actions", json=corps, headers=ECRITURE)
    assert r.status_code == 409


def test_cartes_creees_ailleurs_rattachees(client: TestClient, contexte: ContexteApi) -> None:
    tableau = contexte.kanban("principal")
    id_kanban = asyncio.run(tableau.creer(Carte(projet="p", titre="Depuis le kanban")))
    asyncio.run(tableau.creer(Carte(projet="p", titre="Revue", auteur="declencheur:revue")))
    asyncio.run(tableau.creer(Carte(projet="p", titre="Revue 2", auteur="declencheur:revue")))
    asyncio.run(tableau.creer(Carte(projet="p", titre="Sous-tâche", auteur="codeur")))
    liste = client.get("/api/conversations").json()["conversations"]
    titres = sorted(c["titre"] for c in liste)
    assert titres == ["Depuis le kanban", "Tâche planifiée : revue"]
    planifiee = next(c for c in liste if c["origine"] == "planification")
    assert planifiee["taches"] == 2
    # Idempotent, et le kanban retrouve sa conversation.
    assert len(client.get("/api/conversations").json()["conversations"]) == 2
    r = client.get(f"/api/conversations/de-carte/principal/{id_kanban}")
    assert r.status_code == 200
    assert (
        client.get(f"/api/conversations/{r.json()['id']}").json()["echanges"][0]["tache"]["carte"][
            "titre"
        ]
        == "Depuis le kanban"
    )


def test_recherche_renommer_archiver(client: TestClient, faux: Faux) -> None:
    faux.reponse = {"reponse": "Bonjour.", "actions": []}
    a = _ouvrir(client, "Parle-moi de la marée")["conversation"]["id"]
    _ouvrir(client, "Comparer Qwen et Gemini")
    trouvees = client.get("/api/conversations", params={"recherche": "MARÉE"}).json()
    assert [c["id"] for c in trouvees["conversations"]] == [a]
    trouvees = client.get("/api/conversations", params={"recherche": "bonjour"}).json()
    assert len(trouvees["conversations"]) == 2  # la recherche lit aussi les réponses
    r = client.patch(f"/api/conversations/{a}", json={"titre": "Marées"}, headers=ECRITURE)
    assert r.json()["conversation"]["titre"] == "Marées"
    client.patch(f"/api/conversations/{a}", json={"archivee": True}, headers=ECRITURE)
    assert [c["titre"] for c in client.get("/api/conversations").json()["conversations"]] == [
        "Comparer Qwen et Gemini"
    ]


def test_erreur_gardee_dans_le_fil(tmp_path: Path) -> None:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [])
    c = ContexteApi(d, tmp_path / "interface.yaml")
    client = TestClient(creer_application(c), base_url=BASE)
    r = client.post("/api/conversations", json={"texte": "Bonjour"}, headers=ECRITURE)
    assert r.status_code == 201, r.text
    dernier = r.json()["echanges"][-1]
    assert dernier["nature"] == "reponse" and dernier["donnees"]["erreur"]
    assert "Aucun agent" in dernier["texte"]
    c.fermer()


def test_contexte_de_conversation() -> None:
    from datetime import UTC, datetime

    le = datetime(2026, 12, 12, tzinfo=UTC)
    conv = Conversation(id="c", titre="Issues", origine="demande", cree_le=le, modifie_le=le)
    echanges = [
        Echange(id="1", conversation="c", rang=1, auteur="proprietaire", nature="texte",
                texte="Synthèse", cree_le=le),
        Echange(id="2", conversation="c", rang=2, auteur="estran", nature="tache", agent="codeur",
                carte="K", donnees={"titre": "Synthèse"}, cree_le=le),
        Echange(id="3", conversation="c", rang=3, auteur="estran", nature="tache", agent="codeur",
                carte="K2", donnees={"titre": "Autre"}, cree_le=le),
        Echange(id="4", conversation="c", rang=4, auteur="estran", nature="bilan",
                texte="1 action faite sur 1.", cree_le=le),
    ]  # fmt: skip
    texte = contexte_conversation(conv, echanges, {"K": "Trois issues hautes."})
    assert "« Issues »" in texte
    assert "- Propriétaire : Synthèse" in texte
    assert "Résultat de « Synthèse » (codeur) :\nTrois issues hautes." in texte
    assert "- Tâche confiée à codeur : « Autre » (sans livrable final)" in texte
    assert "- Actions exécutées : 1 action faite sur 1." in texte
    # Plafond longueur_max : conserve les échanges les plus récents.
    borne = contexte_conversation(conv, echanges, {"K": "Trois issues hautes."}, longueur_max=140)
    assert "Actions exécutées" in borne and "Trois issues hautes." not in borne
    assert contexte_conversation(conv, [], {}) == ""


def test_agent_inconnu_ne_cree_pas_de_conversation_orpheline(client: TestClient) -> None:
    r = client.post(
        "/api/conversations",
        json={"texte": "Bonjour", "agent": "fantome"},
        headers=ECRITURE,
    )
    assert r.status_code == 404
    assert client.get("/api/conversations").json()["conversations"] == []


def test_actions_refuse_action_non_proposee(client: TestClient, faux: Faux) -> None:
    faux.reponse = {
        "reponse": "Je note.",
        "actions": [
            {
                "action": "noter_bible",
                "parametres": {
                    "agent": "principal",
                    "projet": "estran",
                    "enonce": "On garde SQLite.",
                },
            }
        ],
    }
    d = _ouvrir(client, "Note qu'on garde SQLite")
    reponse = d["echanges"][-1]
    ident = d["conversation"]["id"]
    # Action modifiée ou étrangère refusée avec 422.
    r = client.post(
        f"/api/conversations/{ident}/actions",
        json={
            "echange": reponse["id"],
            "actions": [
                {
                    "action": "noter_bible",
                    "parametres": {
                        "agent": "principal",
                        "projet": "estran",
                        "enonce": "Paramètre forgé",
                    },
                }
            ],
        },
        headers=ECRITURE,
    )
    assert r.status_code == 422

"""Tout faire par une demande : actions proposées, vérifiées, puis exécutées (ADR 0073)."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.pilotage import ETATS, Refus, _poser, preferer
from estran.core.appel_modeles import ResultatAppel
from estran.core.pilotage import lire_pilotage
from estran.core.planification import charger_planification
from estran.core.registre_modeles import Role
from estran.core.repartition import Candidat, CarteProposee, PropositionRepartition
from estran.interfaces.types import Acteur, Carte, EtatCarte, MessageModele, ReponseModele
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
CONFIG = Path(__file__).resolve().parents[2] / "config"


class Faux:
    """Modèle de pilotage simulé : rend la réponse préparée et garde les consignes reçues."""

    def __init__(self) -> None:
        self.reponse: dict[str, Any] = {}
        self.consignes = ""

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele], outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None, agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        assert role is Role.REPARTITION
        self.consignes = messages[0].contenu
        return ResultatAppel(
            reponse=ReponseModele(contenu=json.dumps(self.reponse), cout=0.01), modele="m"
        )


@pytest.fixture
def faux() -> Faux:
    return Faux()


@pytest.fixture
def config(tmp_path: Path) -> Path:
    dossier = tmp_path / "config"
    dossier.mkdir()
    for nom in ("planification.yaml", "budgets.yaml"):
        shutil.copy(CONFIG / nom, dossier / nom)
    return dossier


@pytest.fixture
def client(tmp_path: Path, config: Path, faux: Faux) -> Iterator[TestClient]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "codeur"])
    c = ContexteApi(d, config / "interface.yaml", repartition=lambda: faux)
    yield TestClient(creer_application(c), base_url=BASE)
    c.fermer()


def _demander(client: TestClient, texte: str) -> dict[str, Any]:
    r = client.post("/api/demandes", json={"texte": texte}, headers=ECRITURE)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_question_sans_action_et_etat_fourni_au_modele(client: TestClient, faux: Faux) -> None:
    faux.reponse = {"reponse": "La revue du matin est désactivée.", "actions": []}
    r = _demander(client, "Que fait la revue du matin ?")
    assert r["reponse"] == "La revue du matin est désactivée."
    assert r["proposition"] is None and r["actions"] == []
    assert "revue-du-matin (désactivée)" in faux.consignes
    assert "creer_tache_planifiee" in faux.consignes


def test_creer_une_tache_planifiee_par_demande(
    client: TestClient, faux: Faux, config: Path
) -> None:
    declencheur = {
        "type": "cron", "cron": "0 18 * * fri", "fuseau": "Europe/Paris", "agent": "principal",
        "carte": {"projet": "suivi", "titre": "Bilan de la semaine", "description": "Résumer."},
    }  # fmt: skip
    faux.reponse = {
        "reponse": "Je propose une tâche chaque vendredi à 18 h.",
        "actions": [{"action": "creer_tache_planifiee",
                     "parametres": {"nom": "bilan-hebdo", "declencheur": declencheur}}],
    }  # fmt: skip
    r = _demander(client, "Chaque vendredi à 18 h, fais le bilan de la semaine")
    action = r["actions"][0]
    assert "bilan-hebdo" in action["description"] and "erreur" not in action
    # Rien n'est écrit avant la validation.
    assert "bilan-hebdo" not in charger_planification(config / "planification.yaml").declencheurs
    e = client.post("/api/demandes/executer", json={"actions": [
        {"action": a["action"], "parametres": a["parametres"]} for a in r["actions"]]},
        headers=ECRITURE)  # fmt: skip
    assert e.json()["resultats"] == [
        {"action": "creer_tache_planifiee", "ok": True, "message": "Tâche « bilan-hebdo » créée."}
    ]
    assert "bilan-hebdo" in charger_planification(config / "planification.yaml").declencheurs


def test_action_impossible_signalee_avant_execution(client: TestClient, faux: Faux) -> None:
    faux.reponse = {"actions": [
        {"action": "activer_tache_planifiee", "parametres": {"nom": "inconnue", "actif": True}},
        {"action": "modifier_reglage", "parametres": {"fichier": "budgets",
                                                     "chemin": "global.jour.cout", "valeur": -3}},
        {"action": "creer_agent", "parametres": {"nom": "veille"}},
        {"action": "inventee", "parametres": {}},
    ]}  # fmt: skip
    actions = _demander(client, "Plusieurs choses")["actions"]
    assert [a["action"] for a in actions] == ["activer_tache_planifiee", "modifier_reglage",
                                              "creer_agent"]  # fmt: skip
    assert "inconnue" in actions[0]["erreur"]
    assert actions[1]["sensible"] and "Réglage refusé" in actions[1]["erreur"]
    assert "superviseur" in actions[2]["erreur"]


def test_reglage_modifie_et_garde_les_commentaires(
    client: TestClient, faux: Faux, config: Path
) -> None:
    action = {
        "action": "modifier_reglage",
        "parametres": {"fichier": "budgets", "chemin": "global.jour.cout", "valeur": 3},
    }
    faux.reponse = {"actions": [action]}  # fmt: skip
    prevue = _demander(client, "Monte le budget du jour à 3")["actions"][0]
    assert "régler global.jour.cout sur 3" in prevue["description"]
    r = client.post("/api/demandes/executer", json={"actions": [action]}, headers=ECRITURE)
    assert r.json()["resultats"][0]["ok"], r.text
    texte = (config / "budgets.yaml").read_text("utf-8")
    assert "#" in texte and "cout: 3" in texte


def test_confier_et_bible(client: TestClient, faux: Faux) -> None:
    faux.reponse = {"actions": [
        {"action": "confier", "parametres": {"agent": "codeur", "titre": "Corriger la CI",
                                             "projet": "estran", "priorite": 2}},
        {"action": "noter_bible", "parametres": {"agent": "principal", "projet": "estran",
                                                 "enonce": "On garde SQLite."}},
    ]}  # fmt: skip
    r = _demander(client, "La CI est rouge ; et note qu'on garde SQLite")
    p = r["proposition"]
    assert (p["agent"], p["carte"]["titre"], p["decideur"]) == (
        "codeur",
        "Corriger la CI",
        "modele",
    )
    assert p["carte"]["description"] == "La CI est rouge ; et note qu'on garde SQLite"
    e = client.post("/api/demandes/executer", json={"actions": [r["actions"][0]]}, headers=ECRITURE)
    assert e.json()["resultats"][0]["ok"]
    bible = client.get("/api/bible", params={"agent": "principal"}).json()
    assert "On garde SQLite." in json.dumps(bible, ensure_ascii=False)


def test_reponse_illisible_repli_sur_l_agent(client: TestClient, faux: Faux) -> None:
    faux.reponse = {}
    r = _demander(client, "Bonjour")
    assert r["proposition"]["agent"] == "principal" and r["actions"] == []


def test_lecture_robuste() -> None:
    assert lire_pilotage("rien", ["a"]) is None
    lu = lire_pilotage(
        '{"actions": [{"action": "a", "parametres": {}}, {"action": "b"}, 3]}', ["a"]
    )
    assert lu is not None and [a.action for a in lu.actions] == ["a"]


def test_etats_et_agent_proprietaire_dans_resume_etat(
    tmp_path: Path, config: Path, faux: Faux
) -> None:
    assert "en_attente_approbation" in ETATS and "en_validation" in ETATS
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "codeur"])
    ctx = ContexteApi(d, config / "interface.yaml", repartition=lambda: faux)
    try:
        kanban = ctx.kanban("codeur")

        async def preparer_cartes() -> None:
            id2 = await kanban.creer(Carte(projet="p", titre="Carte approbation"))
            await kanban.prendre_prochaine("codeur", bail_s=60)
            await kanban.transitionner(
                id2, EtatCarte.EN_ATTENTE_APPROBATION, acteur=Acteur.AGENT, agent="codeur"
            )
            id3 = await kanban.creer(Carte(projet="p", titre="Carte validation"))
            await kanban.prendre_prochaine("codeur", bail_s=60)
            await kanban.transitionner(
                id3, EtatCarte.EN_VALIDATION, acteur=Acteur.AGENT, agent="codeur"
            )
            await kanban.creer(Carte(projet="p", titre="Carte à faire"))

        asyncio.run(preparer_cartes())
        client = TestClient(creer_application(ctx), base_url=BASE)
        faux.reponse = {"reponse": "OK", "actions": []}
        _demander(client, "État ?")
        assert "(codeur, À faire) : Carte à faire" in faux.consignes
        assert "En attente d'approbation) : Carte approbation" in faux.consignes
        assert "En validation) : Carte validation" in faux.consignes
        assert "(?, " not in faux.consignes
        assert ", None)" not in faux.consignes
    finally:
        ctx.fermer()


def test_mention_ignore_adresse_email() -> None:
    candidats = [Candidat(nom="principal"), Candidat(nom="dev")]
    prop = PropositionRepartition(
        agent="principal",
        decideur="modele",
        motif="m",
        confiance=0.8,
        carte=CarteProposee(projet="p", titre="t", description="d"),
        candidats=candidats,
    )
    # contact@dev.fr n'est pas une mention @dev : preferer() doit donc s'appliquer.
    preferer(prop, "Écris à contact@dev.fr", candidats, "dev", impose=True)
    assert prop.agent == "dev" and prop.decideur == "impose"


def test_poser_indice_hors_bornes_leve_refus() -> None:
    with pytest.raises(Refus, match="hors bornes"):
        _poser({"items": ["a"]}, "items.5", "b")
    with pytest.raises(Refus, match="hors bornes"):
        _poser({"items": [{"nom": "a"}]}, "items.3.nom", "b")

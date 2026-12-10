"""Lot 5 : relevés de la machine et API du monitoring (EF-VIS-05, EF-VIS-11, ET-OBS-05)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.monitoring import couts, serie_machine
from estran.core.alertes import ConfigAlertes, MoteurAlertes
from estran.core.budgets import ConfigBudgets, GardienBudgets
from estran.core.proactif import PREFIXE_MOTIF_PROPOSITION
from estran.interfaces.systeme import MesureMachine
from estran.interfaces.types import Acteur, Alerte, Carte, Consommation, EtatCarte
from estran.modules.controle import RegistreAlertesSQLite, RegistreConsommationSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme.mesures import mesurer, temperature
from estran.modules.telemetrie import ReleveurMachine
from estran.persistance import DossierDonnees, initialiser

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


def test_et_obs_05_mesure_reelle_de_la_machine(tmp_path: Path) -> None:
    mesure = PlateformeLocale().mesurer_machine(tmp_path / "pas" / "encore" / "cree")
    assert 0 <= mesure.cpu_pourcent <= 100
    assert 0 < mesure.ram_pourcent <= 100 and mesure.ram_totale_mo > 0
    assert 0 < mesure.disque_pourcent <= 100 and mesure.disque_libre_go >= 0
    assert mesure.temperature_c is None or 0 < mesure.temperature_c < 150
    assert mesurer(tmp_path).instant.tzinfo is not None
    t = temperature()
    assert t is None or isinstance(t, float)


def _mesure(instant: datetime, cpu: float = 20.0, disque: float = 40.0) -> MesureMachine:
    return MesureMachine(instant, cpu, 50.0, 2000.0, 4000.0, disque, 12.5, None)


def test_ef_vis_11_releveur_serie_et_purge(dossier: DossierDonnees) -> None:
    maintenant = datetime.now(UTC)
    recents = [maintenant - timedelta(seconds=10 * i) for i in range(30, 0, -1)]
    instants = iter([maintenant - timedelta(days=40), *recents])
    releveur = ReleveurMachine(
        dossier.telemetrie_db, lambda: _mesure(next(instants), cpu=30.0), retention_jours=30
    )
    # Pas de purge automatique pendant l'essai : elle dépend de l'horloge monotone de la
    # machine (démarrée depuis plus ou moins d'une heure).
    releveur._derniere_purge = float("inf")
    for _ in range(31):
        releveur.relever()
    assert releveur.derniere is not None and releveur.derniere.cpu_pourcent == 30.0
    serie = serie_machine(dossier.telemetrie_db, 60)
    assert serie["tranche_s"] == 10
    assert 25 <= len(serie["points"]) <= 31
    assert serie["points"][0]["cpu"] == 30.0
    assert serie["dernier"]["disque_libre_go"] == 12.5
    assert serie["dernier"]["instant"].endswith("+00:00")
    assert releveur.purger() == 1  # le relevé de 40 jours
    # Une semaine : 360 points au plus, quelle que soit la densité.
    assert serie_machine(dossier.telemetrie_db, 7 * 24 * 60)["tranche_s"] == 1680
    releveur.fermer()


def test_releveur_ne_leve_jamais(dossier: DossierDonnees) -> None:
    def panne() -> MesureMachine:
        raise OSError("capteur absent")

    releveur = ReleveurMachine(dossier.telemetrie_db, panne, intervalle_s=1)
    assert releveur.relever() is None and releveur.echecs == 1

    async def deux_tours() -> None:
        arret = asyncio.Event()
        tache = asyncio.create_task(releveur.executer(arret))
        await asyncio.sleep(0.05)
        arret.set()
        await tache

    asyncio.run(deux_tours())
    assert releveur.echecs >= 2
    releveur.fermer()


def _consommer(dossier: DossierDonnees) -> None:
    registre = RegistreConsommationSQLite(dossier.commun_db)
    aujourd_hui = datetime.now(UTC)
    lignes = [
        (aujourd_hui, "principal", "site", "claude", 0.30),
        (aujourd_hui, "principal", None, "qwen-local", 0.0),
        (aujourd_hui - timedelta(days=1), "veille", "site", "claude", 0.10),
        (aujourd_hui - timedelta(days=30), "veille", "site", "claude", 9.0),  # hors fenêtre
    ]
    for date, agent, projet, modele, cout in lignes:
        asyncio.run(registre.enregistrer(Consommation(
            date=date, agent=agent, projet=projet, modele=modele, tokens_entree=100,
            tokens_sortie=50, cout=cout,
        )))  # fmt: skip
    registre.fermer()


def test_ef_vis_05_couts_par_jour_modele_agent_projet(dossier: DossierDonnees) -> None:
    _consommer(dossier)
    donnees = couts(dossier.commun_db, 7)
    assert (
        len(donnees["jours"]) == 7 and donnees["jours"][-1] == datetime.now(UTC).date().isoformat()
    )
    assert donnees["total"] == pytest.approx(0.40)
    assert donnees["tokens"] == 450
    claude = next(s for s in donnees["series"] if s["nom"] == "claude")
    assert claude["valeurs"][-1] == pytest.approx(0.30) and claude["valeurs"][-2] == pytest.approx(
        0.10
    )
    assert [a["nom"] for a in donnees["par_agent"]] == ["principal", "veille"]
    assert {p["nom"] for p in donnees["par_projet"]} == {"site", "—"}
    assert couts(dossier.racine / "absente.db", 3)["series"] == []


@pytest.fixture
def client_superviseur(dossier: DossierDonnees, tmp_path: Path) -> Iterator[tuple[TestClient, Any]]:
    registre = RegistreAlertesSQLite(dossier.commun_db)

    class Sondes:
        def etats_agents(self) -> dict[str, Any]:
            return {}

        def taux_erreurs(self, depuis: datetime) -> list[tuple[str, int, int]]:
            return []

        def machine(self) -> None:
            return None

        async def approbations_en_attente(self) -> list[Any]:
            return []

    moteur = MoteurAlertes(ConfigAlertes(), registre, Sondes())
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    gardien = GardienBudgets(
        ConfigBudgets.model_validate({"global": {"jour": {"cout": 1.0}}}), consommation
    )
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml", alertes=moteur, budgets=gardien)
    yield TestClient(creer_application(contexte), base_url=BASE), registre
    contexte.fermer()
    registre.fermer()
    consommation.fermer()


def test_api_alertes_et_acquittement(client_superviseur: tuple[TestClient, Any]) -> None:
    client, registre = client_superviseur
    alerte, _ = asyncio.run(registre.constater(
        Alerte(regle="sans_progres", cle="principal:C1", titre="Boucle sans progrès"),
        datetime.now(UTC),
    ))  # fmt: skip
    donnees = client.get("/api/alertes").json()
    assert donnees["acquittement_disponible"] is True
    assert [a["id"] for a in donnees["actives"]] == [alerte.id]
    assert client.post(f"/api/alertes/{alerte.id}/acquitter").status_code == 403  # sans en-tête
    reponse = client.post(f"/api/alertes/{alerte.id}/acquitter", headers=ECRITURE)
    assert reponse.status_code == 200 and reponse.json()["active"] is False
    assert client.post("/api/alertes/inconnue/acquitter", headers=ECRITURE).status_code == 404
    assert client.get("/api/alertes").json()["actives"] == []


def test_api_couts_avec_jauges_de_budget(
    client_superviseur: tuple[TestClient, Any], dossier: DossierDonnees
) -> None:
    client, _ = client_superviseur
    _consommer(dossier)
    donnees = client.get("/api/couts?jours=3").json()
    assert len(donnees["jours"]) == 3
    (jauge,) = donnees["budgets"]
    assert jauge["portee"] == "global" and jauge["periode"] == "jour"
    assert 0 < jauge["fraction"] <= 0.5
    assert client.get("/api/couts?jours=0").status_code == 422


def test_api_sans_superviseur(dossier: DossierDonnees, tmp_path: Path) -> None:
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml")
    client = TestClient(creer_application(contexte), base_url=BASE)
    assert client.get("/api/alertes").json()["acquittement_disponible"] is False
    assert client.post("/api/alertes/x/acquitter", headers=ECRITURE).status_code == 503
    assert client.get("/api/couts").json()["budgets"] is None
    assert client.get("/api/machine?minutes=60").json() == {
        "tranche_s": 10, "points": [], "dernier": None,
    }  # fmt: skip
    contexte.fermer()


def test_api_propositions_de_la_recherche_proactive(
    dossier: DossierDonnees, tmp_path: Path
) -> None:
    kanban = KanbanSQLite(dossier.agent_db("principal"))

    async def preparer() -> str:
        rapport = await kanban.creer(Carte(projet="site", titre="Veille sur les polices"))
        proposition = await kanban.creer(
            Carte(projet="site", titre="Ajouter Luciole", parent=rapport)
        )
        autre = await kanban.creer(Carte(projet="site", titre="Bloquée pour autre chose"))
        for id_carte, motif in ((proposition, f"{PREFIXE_MOTIF_PROPOSITION} utile"),
                                (autre, "attente d'une clé")):  # fmt: skip
            await kanban.transitionner(id_carte, EtatCarte.BLOQUE, acteur=Acteur.PROPRIETAIRE,
                                       motif=motif)  # fmt: skip
        return proposition

    proposition = asyncio.run(preparer())
    kanban.fermer()
    contexte = ContexteApi(dossier, tmp_path / "interface.yaml")
    client = TestClient(creer_application(contexte), base_url=BASE)
    (carte,) = client.get("/api/propositions").json()["propositions"]
    assert carte["id"] == proposition and carte["agent"] == "principal"
    assert carte["rapport"] == "Veille sur les polices"
    assert carte["transitions"] == ["a_faire", "annule"]
    reponse = client.post(
        f"/api/agents/principal/cartes/{proposition}/transition",
        json={"vers": "a_faire", "motif": "Proposition acceptée."}, headers=ECRITURE,
    )  # fmt: skip
    assert reponse.status_code == 200
    assert client.get("/api/propositions").json()["propositions"] == []
    contexte.fermer()

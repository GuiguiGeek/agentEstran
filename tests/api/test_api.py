"""Étape 1.8 : API locale de l'interface minimale (ET-UI-01, ET-SEC-06, ET-THM-06)."""

from __future__ import annotations

import asyncio
import json
import socket
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application, ouvrir_socket, verifier_hote
from estran.api.application import suivre
from estran.api.donnees import transitions_proprietaire
from estran.core.liaison import TypeMessage
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.types import Carte, EtatCarte, Evenement, StatutEvenement
from estran.modules.telemetrie import PuitsSQLite
from estran.persistance import DossierDonnees, initialiser
from estran.themes.polices import POLICES, regles_font_face

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def contexte(dossier: DossierDonnees, tmp_path: Path) -> Iterator[ContexteApi]:
    c = ContexteApi(dossier, tmp_path / "interface.yaml")
    yield c
    c.fermer()


@pytest.fixture
def client(contexte: ContexteApi) -> TestClient:
    return TestClient(creer_application(contexte), base_url=BASE)


def _spans(dossier: DossierDonnees, n: int = 3) -> None:
    puits = PuitsSQLite(dossier.telemetrie_db, demarrer=False)
    debut = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
    for i in range(n):
        puits.recevoir(
            Evenement(
                module="boucle",
                nom="boucle.tour",
                debut=debut + timedelta(seconds=i),
                fin=debut + timedelta(seconds=i, milliseconds=30),
                statut=StatutEvenement.ERREUR if i == 0 else StatutEvenement.OK,
                attributs={"agent": "principal", "tour": f"t{i}"},
            )
        )
    puits.vider_maintenant()
    puits.fermer()


# --- Sécurité --------------------------------------------------------------------------


def test_hote_etranger_refuse(client: TestClient) -> None:
    reponse = client.get("/api/etat", headers={"Host": "attaquant.example:8765"})
    assert reponse.status_code == 421


def test_ecriture_sans_en_tete_refusee(client: TestClient) -> None:
    reponse = client.post("/api/agents/principal/cartes", json={"projet": "p", "titre": "t"})
    assert reponse.status_code == 403


def test_ecriture_depuis_origine_etrangere_refusee(client: TestClient) -> None:
    reponse = client.post(
        "/api/agents/principal/cartes",
        json={"projet": "p", "titre": "t"},
        headers={**ECRITURE, "Origin": "https://attaquant.example"},
    )
    assert reponse.status_code == 403


def test_en_tetes_de_securite(client: TestClient) -> None:
    reponse = client.get("/api/etat")
    assert "frame-ancestors 'none'" in reponse.headers["content-security-policy"]
    assert reponse.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("hote", ["127.0.0.1", "::1", "localhost"])
def test_hotes_de_bouclage_acceptes(hote: str) -> None:
    verifier_hote(hote)


@pytest.mark.parametrize("hote", ["0.0.0.0", "192.168.1.10", "estran.local"])
def test_hotes_reseau_refuses(hote: str) -> None:
    with pytest.raises(ErreurConfiguration, match="ET-SEC-06"):
        verifier_hote(hote)


def test_port_occupe_remplace_par_un_port_libre() -> None:
    occupant = socket.socket()
    occupant.bind(("127.0.0.1", 0))
    occupant.listen(1)
    port = occupant.getsockname()[1]
    try:
        sock = ouvrir_socket("127.0.0.1", port)
        try:
            assert sock.getsockname()[1] not in (port, 0)
        finally:
            sock.close()
    finally:
        occupant.close()


# --- État ------------------------------------------------------------------------------


def test_etat_sans_superviseur(client: TestClient) -> None:
    donnees = client.get("/api/etat").json()
    assert donnees["superviseur"]["en_marche"] is False
    assert donnees["commandes_disponibles"] is False
    assert [a["nom"] for a in donnees["agents"]] == ["principal"]


def test_etat_fourni_par_le_superviseur(dossier: DossierDonnees, tmp_path: Path) -> None:
    etat = {
        "pid": 42,
        "agents": {"principal": {"nom": "principal", "etat": "actif", "redemarrages": 1}},
    }
    contexte = ContexteApi(dossier, tmp_path / "i.yaml", etat_superviseur=lambda: etat)
    donnees = TestClient(creer_application(contexte), base_url=BASE).get("/api/etat").json()
    assert donnees["superviseur"] | {"en_marche": True, "pid": 42} == donnees["superviseur"]
    assert donnees["agents"][0]["etat"] == "actif"


# --- Kanban ----------------------------------------------------------------------------


def test_creer_puis_lister_une_carte(client: TestClient) -> None:
    creee = client.post(
        "/api/agents/principal/cartes",
        json={"projet": "Estran", "titre": "Écrire l'ADR", "priorite": 2, "criteres": ["", "ok"]},
        headers=ECRITURE,
    )
    assert creee.status_code == 201, creee.text
    carte = creee.json()
    assert carte["etat"] == "a_faire"
    assert carte["criteres"] == ["ok"]
    assert carte["transitions"] == ["bloque", "annule"]
    tableau = client.get("/api/agents/principal/kanban").json()
    assert tableau["projets"] == ["Estran"]
    assert [c["titre"] for c in tableau["cartes"]] == ["Écrire l'ADR"]
    assert tableau["etats"][0] == {"id": "a_faire", "libelle": "À faire"}
    # Borne visible des tentatives (ADR 0057) : la première plus les escalades permises.
    assert isinstance(tableau["tentatives_max"], int) and tableau["tentatives_max"] >= 1
    assert "livrable" not in tableau["cartes"][0]  # rien de livré tant qu'aucune boucle n'est close


def test_transition_du_proprietaire(client: TestClient) -> None:
    carte = client.post(
        "/api/agents/principal/cartes", json={"projet": "p", "titre": "t"}, headers=ECRITURE
    ).json()
    url = f"/api/agents/principal/cartes/{carte['id']}/transition"
    bloquee = client.post(url, json={"vers": "bloque", "motif": "attente"}, headers=ECRITURE)
    assert bloquee.json()["etat"] == "bloque"
    # Démarrer une carte est réservé à l'agent : refus lisible.
    refus = client.post(url, json={"vers": "en_cours"}, headers=ECRITURE)
    assert refus.status_code == 409
    assert "Bloqué" in refus.json()["detail"]


def test_agent_inconnu(client: TestClient) -> None:
    assert client.get("/api/agents/inconnu/kanban").status_code == 404
    assert client.get("/api/agents/..%2Fx/kanban").status_code == 404


def test_transitions_proprietaire() -> None:
    assert transitions_proprietaire(EtatCarte.TERMINE) == []
    assert EtatCarte.EN_COURS not in transitions_proprietaire(EtatCarte.A_FAIRE)
    assert transitions_proprietaire(EtatCarte.BLOQUE) == [EtatCarte.A_FAIRE, EtatCarte.ANNULE]


# --- Commandes -------------------------------------------------------------------------


def test_commandes_sans_superviseur(client: TestClient) -> None:
    reponse = client.post(
        "/api/agents/principal/commandes", json={"action": "suspendre"}, headers=ECRITURE
    )
    assert reponse.status_code == 503


def test_commandes_transmises(dossier: DossierDonnees, tmp_path: Path) -> None:
    recues: list[tuple[str, TypeMessage, Mapping[str, Any]]] = []

    async def commander(agent: str, type_: TypeMessage, champs: Mapping[str, Any]) -> bool:
        recues.append((agent, type_, champs))
        return True

    contexte = ContexteApi(dossier, tmp_path / "i.yaml", commander=commander)
    client = TestClient(creer_application(contexte), base_url=BASE)
    url = "/api/agents/principal/commandes"
    assert client.post(url, json={"action": "message"}, headers=ECRITURE).status_code == 422
    ok = client.post(url, json={"action": "message", "texte": " Bonjour "}, headers=ECRITURE)
    assert ok.status_code == 202
    assert recues == [("principal", TypeMessage.MESSAGE, {"texte": "Bonjour"})]


# --- Journal ---------------------------------------------------------------------------


def test_journal_du_plus_recent_au_plus_ancien(client: TestClient, dossier: DossierDonnees) -> None:
    _spans(dossier)
    spans = client.get("/api/journal").json()["spans"]
    assert [s["attributs"]["tour"] for s in spans] == ["t2", "t1", "t0"]
    assert spans[0]["agent"] == "principal"
    assert spans[0]["debut"].endswith("+00:00")
    erreurs = client.get("/api/journal", params={"statut": "erreur"}).json()["spans"]
    assert [s["attributs"]["tour"] for s in erreurs] == ["t0"]


def test_flux_signale_etat_kanban_et_journal(contexte: ContexteApi) -> None:
    async def scenario() -> list[str]:
        noms: list[str] = []
        flux = suivre(contexte, intervalle=0.01)
        noms.append((await anext(flux))[0])
        _spans(contexte.dossier, 1)
        await contexte.kanban("principal").creer(Carte(projet="p", titre="t"))
        for _ in range(2):
            noms.append((await anext(flux))[0])
        await flux.aclose()
        return noms

    assert asyncio.run(scenario()) == ["etat", "journal", "kanban"]


def test_spans_suivants_sans_perte_en_rafale(contexte: ContexteApi) -> None:
    """Issue 115 : au-delà d'une page, rien n'est sauté, ni deux spans au même instant, ni
    un span long écrit après un plus récent."""
    depart = contexte.curseur_journal()
    puits = PuitsSQLite(contexte.dossier.telemetrie_db, demarrer=False)
    instant = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
    for i in range(250):
        puits.recevoir(
            Evenement(
                module="boucle",
                nom="boucle.tour",
                debut=instant,
                fin=instant,
                attributs={"agent": "principal", "tour": f"t{i}"},
            )
        )
    long = instant - timedelta(minutes=5)
    puits.recevoir(
        Evenement(module="boucle", nom="long", debut=long, fin=instant, attributs={"tour": "long"})
    )
    puits.vider_maintenant()
    puits.fermer()
    vus: list[str] = []
    curseur = depart
    while True:
        page, curseur = contexte.spans_suivants(curseur, limite=100)
        if not page:
            break
        vus += [s["attributs"]["tour"] for s in page]
    assert vus == [f"t{i}" for i in range(250)] + ["long"]
    assert contexte.spans_suivants(curseur) == ([], curseur)
    # Table vidée : les rowid repartent de 1, le curseur aussi.
    with closing(sqlite3.connect(contexte.dossier.telemetrie_db)) as cnx, cnx:
        cnx.execute("DELETE FROM span")
    _spans(contexte.dossier, 1)
    page, _ = contexte.spans_suivants(curseur)
    assert [s["attributs"]["tour"] for s in page] == ["t0"]


def test_flux_envoie_toute_la_rafale(contexte: ContexteApi) -> None:
    async def scenario() -> list[str]:
        flux = suivre(contexte, intervalle=0.01)
        assert (await anext(flux))[0] == "etat"
        _spans(contexte.dossier, 450)
        tours: list[str] = []
        while len(tours) < 450:
            nom, donnees = await anext(flux)
            if nom == "journal":
                tours += [s["attributs"]["tour"] for s in reversed(donnees["spans"])]
        await flux.aclose()
        return tours

    assert asyncio.run(scenario()) == [f"t{i}" for i in range(450)]


def test_signature_kanban_voit_creation_et_suppression(contexte: ContexteApi) -> None:
    kanban = contexte.kanban("principal")
    id_carte = asyncio.run(kanban.creer(Carte(projet="p", titre="a")))
    avant = contexte.signature_kanban("principal")
    with closing(sqlite3.connect(contexte.dossier.agent_db("principal"))) as cnx, cnx:
        cnx.execute("DELETE FROM transition_carte WHERE carte_id = ?", (id_carte,))
        cnx.execute("DELETE FROM carte WHERE id = ?", (id_carte,))
    asyncio.run(kanban.creer(Carte(projet="p", titre="b")))
    apres = contexte.signature_kanban("principal")
    assert apres[0] == avant[0]
    assert apres != avant


# --- Apparence et polices --------------------------------------------------------------


def test_interface_lecture_et_enregistrement(client: TestClient, contexte: ContexteApi) -> None:
    lu = client.get("/api/interface").json()
    assert lu["config"]["theme"] == "systeme"
    assert "neon-nocturne" in [t["id"] for t in lu["themes"]]
    config = lu["config"] | {"theme": "neon-nocturne"}
    config["reglages"] = config["reglages"] | {"police": "dyslexie", "taille_texte": 150}
    assert client.put("/api/interface", json=config, headers=ECRITURE).status_code == 200
    relu = contexte.config_interface()
    assert relu.theme == "neon-nocturne"
    assert relu.reglages.police == "dyslexie"
    inconnu = config | {"theme": "absent"}
    assert client.put("/api/interface", json=inconnu, headers=ECRITURE).status_code == 422


def test_theme_css_avec_polices(client: TestClient) -> None:
    css = client.get("/api/theme.css", params={"theme": "borne-arcade", "police": "dyslexie"})
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert '@font-face {\n  font-family: "OpenDyslexic"' in css.text
    ligne = next(x for x in css.text.splitlines() if "--estran-typographie-police-texte" in x)
    assert "OpenDyslexic" in ligne
    assert client.get("/api/theme.css", params={"theme": "absent"}).status_code == 422


def test_polices_embarquees_servies(client: TestClient) -> None:
    for police in POLICES:
        for _, nom in police.presents():
            reponse = client.get(f"/polices/{police.dossier}/{nom}")
            assert reponse.status_code == 200
            assert len(reponse.content) > 10_000


def test_polices_obligatoires_presentes() -> None:
    """ET-THM-06 : une police basse vision et une police dyslexie, avec leur licence."""
    presentes = {p.famille: p for p in POLICES if len(p.presents()) == 4}
    assert "OpenDyslexic" in presentes
    assert {"Luciole", "Atkinson Hyperlegible"} & set(presentes)
    css = regles_font_face("/polices")
    for famille in presentes:
        assert f'font-family: "{famille}"' in css


def test_luciole_utilisee_des_que_ses_fichiers_sont_la() -> None:
    luciole = next(p for p in POLICES if p.famille == "Luciole")
    css = regles_font_face()
    assert ('"Luciole"' in css) == bool(luciole.presents())


def test_page_d_accueil(client: TestClient) -> None:
    reponse = client.get("/")
    assert reponse.status_code in (200, 503)
    assert '<html lang="fr"' in reponse.text


def test_route_api_inconnue(client: TestClient) -> None:
    assert client.get("/api/nimporte").status_code == 404


def test_openapi_publie(client: TestClient) -> None:
    schema = client.get("/api/openapi.json").json()
    assert "/api/agents/{agent}/kanban" in schema["paths"]
    json.dumps(schema)


def test_cli_interface_refuse_une_adresse_reseau(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from estran.cli import main

    code = main(["interface", "--racine", str(tmp_path / "d"), "--hote", "0.0.0.0"])
    assert code == 1
    assert "ET-SEC-06" in capsys.readouterr().err


# --- Requête d'essai du RAG (EF-RAG-12) --------------------------------------------------


def test_ef_rag_12_requete_d_essai_et_contribution_de_chaque_niveau(
    contexte: ContexteApi, client: TestClient, tmp_path: Path
) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rag"))
    from test_pipeline import FauxEmbedder, ecrire

    from estran.modules.rag.connecteurs import ConnecteurDossier
    from estran.modules.rag.pipeline import MoteurRag

    essai = {"agent": "principal", "requete": "marée Douarnenez"}
    assert client.post("/api/rag/essai", json=essai, headers=ECRITURE).status_code == 409
    ecrire(tmp_path / "docs", "marees.md", "# Estran\n\nLa marée découvre l'estran à Douarnenez.")
    ecrire(tmp_path / "docs", "phare.md", "# Phare\n\nLe phare de Kerbel est rouge.")
    moteur = MoteurRag(tmp_path / "rag.db", FauxEmbedder())
    asyncio.run(moteur.indexer("docs", ConnecteurDossier(tmp_path / "docs")))
    contexte.moteur_rag = lambda agent: moteur

    reponse = client.post("/api/rag/essai", json=essai, headers=ECRITURE)
    assert reponse.status_code == 200
    donnees = reponse.json()
    premier = donnees["resultats"][0]
    assert (premier["rang"], premier["chemin"]) == (1, "marees.md")
    assert set(premier["niveaux"]) >= {"vectoriel", "texte"}
    contributions = {c["niveau"]: c["resultats"] for c in donnees["contributions"]}
    assert set(contributions) == {"vectoriel", "hashtags", "texte"}
    assert contributions["texte"] >= 1 and donnees["duree_ms"] >= 0
    inconnu = {**essai, "agent": "fantome"}
    assert client.post("/api/rag/essai", json=inconnu, headers=ECRITURE).status_code == 404


def test_erreur_de_l_interface_mise_au_journal(client: TestClient) -> None:
    """ADR 0053 : une page plantée laisse une trace exploitable dans le Journal."""
    from estran.core.evenements import BusEvenements, bus, definir_bus

    recus: list[Evenement] = []

    class Puits:
        def recevoir(self, e: Evenement) -> None:
            recus.append(e)

        async def vider(self) -> None:
            return None

    ancien = definir_bus(BusEvenements())
    bus().brancher(Puits())
    try:
        corps = {"message": "TypeError: x is undefined", "page": "#/machine", "pile": "a\nb"}
        assert client.post("/api/erreurs-interface", json=corps).status_code == 403
        reponse = client.post("/api/erreurs-interface", json=corps, headers=ECRITURE)
        assert reponse.status_code == 204
    finally:
        definir_bus(ancien)
    assert [(e.nom, e.statut, e.attributs["page"]) for e in recus] == [
        ("interface.erreur", StatutEvenement.ERREUR, "#/machine")
    ]


def test_erreur_inattendue_expliquee(contexte: ContexteApi) -> None:
    application = creer_application(contexte)

    @application.get("/api/essai-panne")
    async def panne() -> None:
        raise RuntimeError("base verrouillée")

    # Avant la route de repli de l'application monopage.
    application.router.routes.insert(0, application.router.routes.pop())
    client = TestClient(application, base_url=BASE, raise_server_exceptions=False)
    reponse = client.get("/api/essai-panne")
    assert reponse.status_code == 500
    detail = reponse.json()["detail"]
    assert "RuntimeError" in detail["message"] and detail["causes"]
    assert "base verrouillée" in detail["detail"]


def test_modules_javascript_servis_comme_tels() -> None:
    import mimetypes

    import estran.api.application  # noqa: F401  (règle les types au chargement)

    assert mimetypes.guess_type("Graphique-abc.js")[0] == "text/javascript"


def test_nouvelle_carte_reglages_avances_et_sources(client: TestClient) -> None:
    """Fenêtre « Nouvelle carte » repensée (ADR 0063) : réglages avancés et sources."""
    reponse = client.post(
        "/api/agents/principal/cartes",
        json={
            "projet": "site",
            "titre": "Comparer les hébergeurs",
            "description": "Trois offres gratuites.",
            "echeance": "4h",
            "niveau": "standard",
            "budget": 0.5,
            "mode_validation": "humain",
            "sources": ["https://exemple.org/offres", " "],
        },
        headers=ECRITURE,
    )
    assert reponse.status_code == 201, reponse.text
    carte = reponse.json()
    assert carte["niveau"] == "standard" and carte["budget"] == 0.5
    assert carte["mode_validation"] == "humain" and carte["echeance"]
    assert carte["description"].endswith("Sources à consulter :\n- https://exemple.org/offres")


def test_menu_recents_et_budget_du_mois(client: TestClient) -> None:
    """Barre latérale (ADR 0064) : dernières demandes d'abord, budget du mois s'il existe."""
    for titre in ("Première demande", "Seconde demande"):
        reponse = client.post(
            "/api/agents/principal/cartes",
            json={"projet": "site", "titre": titre},
            headers=ECRITURE,
        )
        assert reponse.status_code == 201, reponse.text
    menu = client.get("/api/menu", params={"limite": 1}).json()
    assert [r["titre"] for r in menu["recents"]] == ["Seconde demande"]
    assert menu["recents"][0]["agent"] == "principal"
    budget = menu["budget_mois"]
    assert budget is None or (budget["limite"] > 0 and budget["consomme"] >= 0)
    # Équipage (ADR 0083) : cartes à faire seulement, l'agent est au repos.
    assert {"agent": "principal", "etat": "repos", "carte": None, "action": "Au repos",
            "depuis": None, "actives": 0} in menu["equipage"]  # fmt: skip


def test_nouvelle_carte_echeance_illisible_refusee(client: TestClient) -> None:
    reponse = client.post(
        "/api/agents/principal/cartes",
        json={"projet": "p", "titre": "t", "echeance": "bientôt"},
        headers=ECRITURE,
    )
    assert reponse.status_code == 422


def test_diffuseur_sse_mutualise_deux_clients(
    contexte: ContexteApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    from estran.api import application as mod_app

    appels_suivre = 0

    async def faux_suivre(ctx: ContexteApi, intervalle: float) -> Any:
        nonlocal appels_suivre
        appels_suivre += 1
        yield "etat", {"v": 1}
        await asyncio.sleep(0.02)
        yield "kanban", {"agent": "principal"}
        await asyncio.Event().wait()

    monkeypatch.setattr(mod_app, "suivre", faux_suivre)
    diffuseur = mod_app.DiffuseurFlux(contexte)

    async def scenario() -> tuple[list[Any], list[Any]]:
        g1 = diffuseur.ecouter(1.0)
        g2 = diffuseur.ecouter(1.0)
        try:
            e1 = [await asyncio.wait_for(anext(g1), 2)]
            e2 = [await asyncio.wait_for(anext(g2), 2)]
            e1.append(await asyncio.wait_for(anext(g1), 2))
            e2.append(await asyncio.wait_for(anext(g2), 2))
            return e1, e2
        finally:
            await g1.aclose()
            await g2.aclose()

    e1, e2 = asyncio.run(scenario())
    assert appels_suivre == 1
    assert e1 == [("etat", {"v": 1}), ("kanban", {"agent": "principal"})]
    assert e2 == [("etat", {"v": 1}), ("kanban", {"agent": "principal"})]
    assert diffuseur._tache is None


def test_diffuseur_sse_reprend_apres_une_erreur(
    contexte: ContexteApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Issue 115 : une exception de ``suivre()`` ne laisse plus les clients sans nouvelles."""
    from estran.api import application as mod_app

    appels = 0

    async def faux_suivre(ctx: ContexteApi, intervalle: float) -> Any:
        nonlocal appels
        appels += 1
        if appels == 1:
            raise sqlite3.OperationalError("database is locked")
        yield "etat", {"v": appels}
        await asyncio.Event().wait()

    monkeypatch.setattr(mod_app, "suivre", faux_suivre)
    monkeypatch.setattr(mod_app.DiffuseurFlux, "PAUSE_MIN", 0.01)
    diffuseur = mod_app.DiffuseurFlux(contexte)

    async def scenario() -> list[Any]:
        g = diffuseur.ecouter(1.0)
        try:
            return [await asyncio.wait_for(anext(g), 2) for _ in range(2)]
        finally:
            await g.aclose()

    with caplog.at_level("ERROR", logger="estran.api"):
        recus = asyncio.run(scenario())
    assert recus == [("battement", {}), ("etat", {"v": 2})]
    assert "Flux en direct interrompu" in caplog.text
    assert diffuseur._tache is None


def test_contexte_api_fermer_ferme_moteurs_rag_et_callbacks(tmp_path: Path) -> None:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    ctx = ContexteApi(d, tmp_path / "interface.yaml")
    fermes: list[str] = []

    class FausseBase:
        def fermer(self) -> None:
            fermes.append("rag")

    class FauxMoteur:
        base = FausseBase()

    ctx._moteurs_rag["principal"] = FauxMoteur()
    ctx.inscrire_fermeture(lambda: fermes.append("ressources"))
    ctx.fermer()
    assert fermes == ["rag", "ressources"]
    assert ctx._moteurs_rag == {}


def test_caches_du_contexte_un_seul_moteur_par_base(contexte: ContexteApi) -> None:
    """Issue 123 : ouverts depuis plusieurs fils à la fois, kanban et magasins sont uniques."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as fils:
        kanbans = list(fils.map(lambda _: contexte.kanban("principal"), range(32)))
        magasins = list(fils.map(lambda _: contexte.magasin("competences"), range(32)))
    assert len({id(k) for k in kanbans}) == 1
    assert len({id(m) for m in magasins}) == 1

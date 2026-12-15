"""Lot 5, partie 2 : vues détaillées du monitoring (EF-VIS-01 à 10, EF-TDB-03, 04, 06)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application, vues
from estran.interfaces.types import (
    Carte,
    EtatCarte,
    Evenement,
    Recu,
    StatutBoucle,
    StatutEvenement,
)
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.telemetrie import PuitsSQLite
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.identifiants import nouvel_ulid

MAINTENANT = datetime.now(UTC).replace(microsecond=0)
BASE = "http://127.0.0.1:8765"


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "veilleur"])
    return d


def _ev(
    nom: str, il_y_a_s: float, duree_ms: float = 20, *, trace: str = "t" * 32,
    parent: str | None = None, ident: str | None = None, erreur: bool = False,
    **attributs: object,
) -> Evenement:  # fmt: skip
    debut = MAINTENANT - timedelta(seconds=il_y_a_s)
    champs: dict[str, object] = {}
    if ident:
        champs["id_span"] = ident
    return Evenement(
        id_trace=trace, id_parent=parent, module=nom.split(".")[0], nom=nom, debut=debut,
        fin=debut + timedelta(milliseconds=duree_ms), attributs={"agent": "principal", **attributs},
        statut=StatutEvenement.ERREUR if erreur else StatutEvenement.OK, **champs,
    )  # fmt: skip


def _ecrire(dossier: DossierDonnees, evenements: list[Evenement]) -> None:
    puits = PuitsSQLite(dossier.telemetrie_db, demarrer=False)
    for e in evenements:
        puits.recevoir(e)
    puits.vider_maintenant()
    puits.fermer()


def _f(**k: object) -> vues.Filtres:
    return vues.Filtres(maintenant=MAINTENANT, **k)  # type: ignore[arg-type]


def test_ef_vis_01_carte_des_composants(dossier: DossierDonnees) -> None:
    _ecrire(dossier, [
        _ev("boucle.executer", 30, 500, ident="a" * 16, carte="C1"),
        _ev("boucle.tour", 29, 300, ident="b" * 16, parent="a" * 16, carte="C1"),
        _ev("modeles.appel", 28, 200, parent="b" * 16, carte="C1"),
        _ev("modeles.appel", 20, 200, parent="b" * 16, carte="C1"),
        _ev("rag.rechercher", 600, 80, erreur=True),
        _ev("superviseur.demarrage", 900, agent=None),
    ])  # fmt: skip
    carte = vues.carte_composants(
        dossier.telemetrie_db, {"principal": {"etat": "actif"}}, _f(minutes=60)
    )
    modules = {(m["agent"], m["module"]): m for m in carte["modules"]}
    assert modules[("principal", "modeles")]["etat"] == "actif"
    assert modules[("principal", "modeles")]["spans"] == 2
    assert modules[("principal", "rag")]["etat"] == "erreur"
    assert modules[("", "superviseur")]["etat"] == "inactif"
    flux = {(f["de"], f["vers"]): f["nombre"] for f in carte["flux"]}
    assert flux == {("boucle", "modeles"): 2}
    agents = {a["cle"]: a["etat"] for a in carte["agents"]}
    assert agents == {"": "superviseur", "principal": "actif"}
    filtre = vues.carte_composants(dossier.telemetrie_db, {}, _f(minutes=60, module="rag"))
    assert [m["module"] for m in filtre["modules"]] == ["rag"]


def test_ef_vis_02_chronologie_filtree_et_tronquee(dossier: DossierDonnees) -> None:
    _ecrire(dossier, [
        _ev("boucle.tour", 60 * i + 5, carte="C1" if i % 2 else "C2") for i in range(50)
    ])  # fmt: skip
    tout = vues.chronologie(dossier.telemetrie_db, _f(minutes=60))
    assert tout["total"] == 50
    assert not tout["tronque"]
    debuts = [s["debut"] for s in tout["spans"]]
    assert debuts == sorted(debuts)  # ordre chronologique
    court = vues.chronologie(dossier.telemetrie_db, _f(minutes=60), limite=10)
    assert court["tronque"] and len(court["spans"]) == 10
    assert court["spans"][-1]["debut"] == debuts[-1]  # les plus récents gardés
    c1 = vues.chronologie(dossier.telemetrie_db, _f(minutes=60, carte="C1"))
    assert {s["carte"] for s in c1["spans"]} == {"C1"}
    assert vues.chronologie(dossier.telemetrie_db, _f(agent="autre"))["spans"] == []


def test_ef_vis_03_cascade_d_une_trace(dossier: DossierDonnees) -> None:
    _ecrire(dossier, [
        _ev("boucle.executer", 30, 500, ident="a" * 16, trace="1" * 32),
        _ev("boucle.tour", 29, 300, ident="b" * 16, parent="a" * 16, trace="1" * 32),
        _ev("modeles.appel", 28, 200, parent="b" * 16, trace="1" * 32, modele="standard"),
        _ev("outils.lire", 27, 10, parent="z" * 16, trace="1" * 32),
    ])  # fmt: skip
    t = vues.trace(dossier.telemetrie_db, "1" * 32)
    assert t is not None
    spans = {s["nom"]: s for s in t["spans"]}
    assert spans["boucle.tour"]["parent"] == "a" * 16
    assert spans["modeles.appel"]["attributs"]["modele"] == "standard"
    assert spans["outils.lire"]["parent"] is None  # parent inconnu : rattaché à la racine
    assert vues.trace(dossier.telemetrie_db, "inconnue") is None


def test_ef_vis_04_06_08_contexte_routage_rag(dossier: DossierDonnees) -> None:
    _ecrire(dossier, [
        _ev("boucle.tour", 50, tokens_contexte=12_000, carte="C1"),
        _ev("compaction.journal", 45, tokens_avant=95_000, tokens_apres=40_000,
            seuil=80_000, etapes=["micro"], retires=12, carte="C1"),
        _ev("boucle.tour", 40, tokens_contexte=40_500, carte="C1"),
        _ev("boucle.routage", 100, trace="r1" * 16, niveau="leger", carte="C1"),
        _ev("routage.escalade", 90, trace="r1" * 16, niveau="standard", carte="C1"),
        _ev("boucle.executer", 80, trace="r1" * 16, statut_boucle="echouee", carte="C1"),
        _ev("boucle.routage", 70, trace="r2" * 16, niveau="standard", carte="C1"),
        _ev("boucle.executer", 60, trace="r2" * 16, statut_boucle="terminee", carte="C1"),
        _ev("boucle.routage", 50, trace="r3" * 16, niveau="leger", carte="C2"),
        _ev("boucle.executer", 40, trace="r3" * 16, statut_boucle="terminee", carte="C2"),
        _ev("rag.rechercher", 30, 40, candidats_vecteurs=30, candidats_flou=4),
        _ev("rag.rechercher", 20, 1500, candidats_vecteurs=10, candidats_hashtags=2),
        _ev("rag.indexer", 10, 900, source="depot", documents=12, nouvelles=40, supprimees=1),
    ])  # fmt: skip
    ctx = vues.vue_contexte(dossier.telemetrie_db, _f())
    assert [t["tokens"] for t in ctx["tours"]] == [12_000, 40_500]
    assert ctx["seuil"] == 80_000
    assert ctx["compactions"][0]["avant"] == 95_000 and ctx["compactions"][0]["apres"] == 40_000
    routage = vues.vue_routage(dossier.telemetrie_db, _f())
    niveaux = {n["niveau"]: n for n in routage["niveaux"]}
    assert niveaux["leger"]["boucles"] == 2 and niveaux["leger"]["taux_reussite"] == 0.5
    assert niveaux["standard"]["taux_reussite"] == 1.0
    assert routage["escalades"] == 1
    assert {(f["initial"], f["final"]): f["cartes"] for f in routage["flux"]} == {
        ("leger", "standard"): 1, ("leger", "leger"): 1,
    }  # fmt: skip
    rag = vues.vue_rag(dossier.telemetrie_db, _f())
    assert rag["requetes"] == 2
    assert {c["niveau"]: c["candidats"] for c in rag["contributions"]} == {
        "vecteurs": 40, "flou": 4, "hashtags": 2,
    }  # fmt: skip
    assert sum(t["requetes"] for t in rag["latences"]) == 2
    assert rag["latences"][-2] == {"tranche": "≤ 2000 ms", "requetes": 1}
    assert rag["sources"][0]["source"] == "depot" and rag["sources"][0]["nouvelles"] == 40


def _inserer(chemin: Path, table: str, **colonnes: object) -> None:
    horodatage = (MAINTENANT - timedelta(hours=1)).strftime(vues.FORMAT)
    valeurs = {"id": nouvel_ulid(), "cree_le": horodatage, "modifie_le": horodatage,
               "version_schema": 5, **colonnes}  # fmt: skip
    with closing(sqlite3.connect(chemin)) as cnx, cnx:
        cnx.execute(
            f"INSERT INTO {table} ({', '.join(f'"{c}"' for c in valeurs)}) VALUES "
            f"({', '.join('?' for _ in valeurs)})",
            [json.dumps(v) if isinstance(v, dict | list) else v for v in valeurs.values()],
        )


def test_ef_vis_07_memoire(dossier: DossierDonnees) -> None:
    base = dossier.agent_db("principal")
    for cible in ("souvenir", "souvenir", "bible"):
        _inserer(base, "ecriture_curation", cible=cible, id_cible="x", operation="ecrit",
                 annulee=False)  # fmt: skip
    _inserer(base, "ecriture_curation", cible="bible", id_cible="x", operation="ecrit",
             annulee=True)  # fmt: skip
    _inserer(base, "demande_validation", motif="conflit", statut="en_attente",
             element={"contenu": "Le projet utilise Python 3.12."}, concernees=[])  # fmt: skip
    memoire = vues.vue_memoire(dossier, _f(minutes=7 * 1440))
    assert len(memoire["jours"]) == 7
    ecritures = {e["cible"]: sum(e["valeurs"]) for e in memoire["ecritures"]}
    assert ecritures == {"souvenir": 2, "bible": 1}  # l'écriture annulée ne compte pas
    assert memoire["file_validation"][0]["resume"] == "Le projet utilise Python 3.12."
    assert vues.vue_memoire(dossier, _f(agent="veilleur"))["file_validation"] == []


def test_ef_vis_09_kanban_et_ef_tdb_06_recus(dossier: DossierDonnees) -> None:
    async def preparer() -> str:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        journal = JournalBoucleSQLite(dossier.agent_db("principal"), dossier.objets)
        try:
            carte = await kanban.creer(Carte(projet="Estran", titre="Faire"))
            await kanban.creer(Carte(projet="Maison", titre="Autre"))
            id_boucle = await journal.ouvrir_boucle(carte, "standard")
            await journal.cloturer_boucle(id_boucle, StatutBoucle.TERMINEE, Recu(
                carte=carte, boucle=id_boucle, statut=StatutBoucle.TERMINEE, debut=MAINTENANT,
                fin=MAINTENANT, tours=3, cout=0.12,
            ))  # fmt: skip
            return carte
        finally:
            kanban.fermer()
            journal.fermer()

    carte = asyncio.run(preparer())
    with closing(sqlite3.connect(dossier.agent_db("principal"))) as cnx, cnx:
        cnx.execute("UPDATE carte SET etat = ? WHERE id = ?", (EtatCarte.TERMINE.value, carte))
    k = vues.vue_kanban(dossier, _f(minutes=7 * 1440))
    assert {e["etat"]: e["cartes"] for e in k["par_etat"]} == {"a_faire": 1, "termine": 1}
    assert k["flux_cumule"]["creees"][-1] == 2 and k["flux_cumule"]["terminees"][-1] == 1
    # État changé hors du kanban : le dernier jour suit quand même l'état réel.
    fin = {e["etat"]: e["valeurs"][-1] for e in k["flux_par_etat"]}
    assert fin == {"a_faire": 1, "termine": 1}
    assert sum(k["debit"]) == 1 and k["temps_cycle_h"]["cartes"] == 1
    assert vues.vue_kanban(dossier, _f(projet="Maison"))["flux_cumule"]["terminees"] == [0]
    recus = vues.recus_carte(dossier, "principal", carte)
    assert len(recus) == 1 and recus[0]["recu"]["tours"] == 3


def test_ef_vis_09_flux_cumule_par_etat(dossier: DossierDonnees) -> None:
    """Nombre de cartes dans chaque état à la fin de chaque jour (ADR 0048)."""
    jours = [(MAINTENANT - timedelta(days=n)).replace(hour=12) for n in (2, 1, 0)]
    horloge = iter([jours[0], jours[0]])

    async def preparer() -> None:
        kanban = KanbanSQLite(
            dossier.agent_db("principal"), horloge=lambda: next(horloge, jours[1])
        )
        try:
            await kanban.creer(Carte(projet="Estran", titre="Une"))
            await kanban.creer(Carte(projet="Estran", titre="Deux"))
            prise = await kanban.prendre_prochaine("principal", 3600 * 72)
            assert prise is not None
        finally:
            kanban.fermer()

    asyncio.run(preparer())
    with closing(sqlite3.connect(dossier.agent_db("principal"))) as cnx, cnx:
        # Carte d'avant l'historique : comptée dans son état actuel depuis sa création.
        cnx.execute(
            "INSERT INTO carte (id, projet_id, titre, description, priorite, etat, criteres, "
            "mode_validation, auteur, rang, nb_escalades, revision, cree_le, modifie_le, "
            "version_schema) SELECT 'ANCIENNE', projet_id, 't', '', 3, 'bloque', '[]', "
            "'auto_evaluation', 'proprietaire', 0, 0, 0, ?, ?, 5 FROM carte LIMIT 1",
            (jours[1].strftime(vues.FORMAT),) * 2,
        )
    k = vues.vue_kanban(dossier, _f(minutes=3 * 1440))
    flux = {e["etat"]: e["valeurs"] for e in k["flux_par_etat"]}
    assert flux == {"a_faire": [2, 1, 1], "en_cours": [0, 1, 1], "bloque": [0, 1, 1]}
    assert [e["etat"] for e in k["flux_par_etat"]] == ["a_faire", "en_cours", "bloque"]


def test_ef_vis_10_inter_agents(dossier: DossierDonnees) -> None:
    for auteur, espace, canal, destinataires, fil in (
        ("principal", "direct", "principal-veilleur", ["veilleur"], "F1"),
        ("veilleur", "direct", "principal-veilleur", ["principal"], "F1"),
        ("principal", "direct", "principal-veilleur", ["veilleur"], "F1"),
        ("veilleur", "forum", "general", [], "F2"),
    ):
        _inserer(dossier.commun_db, "message", auteur=auteur, espace=espace, canal=canal,
                 destinataires=destinataires, fil=fil, type="information", contenu="Bonjour",
                 rang=int(nouvel_ulid()[-6:], 36), version=1, priorite=3,
                 references=[], mots_cles=[], meta={}, epingle=False,
                 version_schema=7)  # fmt: skip
    v = vues.vue_inter_agents(dossier.commun_db, _f(minutes=180))
    liens = {(lien["de"], lien["vers"]): lien["messages"] for lien in v["liens"]}
    assert liens == {("principal", "veilleur"): 2, ("veilleur", "principal"): 1,
                     ("veilleur", "#general"): 1}  # fmt: skip
    assert {f["fil"]: f["messages"] for f in v["fils"]} == {"F1": 3, "F2": 1}
    assert v["forum"][0]["canal"] == "general"


def test_api_vues_et_filtres(dossier: DossierDonnees) -> None:
    _ecrire(dossier, [_ev("boucle.tour", 30, trace="9" * 32, tokens_contexte=100)])
    client = TestClient(
        creer_application(ContexteApi(dossier, dossier.racine / "interface.yaml")), base_url=BASE
    )
    for chemin in ("carte", "chronologie", "contexte", "routage", "memoire", "rag", "kanban",
                   "inter-agents"):  # fmt: skip
        r = client.get(f"/api/vues/{chemin}", params={"minutes": 120, "agent": "principal"})
        assert r.status_code == 200, (chemin, r.text)
    assert client.get("/api/vues/chronologie").json()["spans"][0]["trace"] == "9" * 32
    assert client.get("/api/traces/" + "9" * 32).json()["spans"][0]["nom"] == "boucle.tour"
    assert client.get("/api/traces/absente").status_code == 404
    assert client.get("/api/vues/carte", params={"minutes": 0}).status_code == 422
    assert client.get("/api/agents/principal/cartes/X/recus").json() == {"recus": []}
    assert client.get("/api/agents/inconnu/cartes/X/recus").status_code == 404


def test_vues_sans_bases() -> None:
    absent = DossierDonnees(Path("/nulle/part/estran"))
    assert vues.chronologie(absent.telemetrie_db, _f())["spans"] == []
    assert vues.vue_inter_agents(absent.commun_db, _f())["liens"] == []
    assert vues.vue_kanban(absent, _f())["par_etat"] == []


def test_livrable_visible_dans_le_recu_et_sur_la_carte(dossier: DossierDonnees) -> None:
    """ADR 0057 : le résultat d'une carte se lit dans l'interface, même pour un reçu ancien
    qui ne le gardait pas (relu dans le dernier tour)."""
    haiku = "Mer qui se retire\nle sable garde les pas\nl'estran respire"

    async def preparer() -> tuple[str, str]:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        journal = JournalBoucleSQLite(dossier.agent_db("principal"), dossier.objets)
        try:
            ancienne = await kanban.creer(Carte(projet="Estran", titre="test 02"))
            neuve = await kanban.creer(Carte(projet="Estran", titre="test 03"))
            id_boucle = await journal.ouvrir_boucle(ancienne, "standard")
            await journal.enregistrer_tour(
                id_boucle, 1,
                [{"role": "assistant", "contenu": "Je lis.", "appels_outils": [
                    {"id": "a", "nom": "lire", "arguments": {"chemin": "x"}}]},
                 {"role": "tool", "contenu": "ok", "id_appel": "a"}],
                [{"id": "a", "nom": "lire", "arguments": {"chemin": "x"}}],
            )  # fmt: skip
            await journal.enregistrer_tour(
                id_boucle, 2, [{"role": "assistant", "contenu": haiku}], []
            )
            await journal.cloturer_boucle(id_boucle, StatutBoucle.TERMINEE, Recu(
                carte=ancienne, boucle=id_boucle, statut=StatutBoucle.TERMINEE,
                debut=MAINTENANT, fin=MAINTENANT, tours=2,
            ))  # fmt: skip
            autre = await journal.ouvrir_boucle(neuve, "standard")
            await journal.cloturer_boucle(autre, StatutBoucle.TERMINEE, Recu(
                carte=neuve, boucle=autre, statut=StatutBoucle.TERMINEE, debut=MAINTENANT,
                fin=MAINTENANT, resultat="Livrable gardé dans le reçu.",
            ))  # fmt: skip
            return ancienne, neuve
        finally:
            kanban.fermer()
            journal.fermer()

    ancienne, neuve = asyncio.run(preparer())
    recus = vues.recus_carte(dossier, "principal", ancienne)
    assert recus[0]["recu"]["resultat"] == haiku
    tours = recus[0]["tours"]
    assert [t["rang"] for t in tours] == [1, 2]
    appels = tours[0]["messages"][0]["appels_outils"]
    assert appels == [{"nom": "lire", "arguments": {"chemin": "x"}}]
    assert tours[0]["messages"][1] == {"role": "tool", "contenu": "ok", "appels_outils": []}
    livrables = vues.livrables_cartes(dossier, "principal", [ancienne, neuve, "inconnue"])
    assert livrables == {ancienne: haiku, neuve: "Livrable gardé dans le reçu."}
    assert vues.livrables_cartes(dossier, "principal", [neuve], longueur=8) == {neuve: "Livrable …"}


def test_detail_d_une_carte_tout_ce_qu_elle_a_produit(dossier: DossierDonnees) -> None:
    """ADR 0060 : fichiers écrits, notifications, approbations et tentatives d'une carte,
    consultables depuis l'interface ; seul un fichier écrit par la carte est servi."""
    from estran.interfaces.types import DemandeApprobation, StatutAction
    from estran.modules.controle import RegistreApprobationsSQLite

    travail = dossier.dossier_agent("principal") / "travail" / "Estran"
    travail.mkdir(parents=True)
    (travail / "haiku.md").write_text("Mer qui se retire", encoding="utf-8")
    (travail / "secret.txt").write_text("pas pour l'interface", encoding="utf-8")

    async def preparer() -> str:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        journal = JournalBoucleSQLite(dossier.agent_db("principal"), dossier.objets)
        registre = RegistreApprobationsSQLite(dossier.commun_db)
        try:
            carte = await kanban.creer(Carte(projet="Estran", titre="test 04"))
            boucle = await journal.ouvrir_boucle(carte, "standard")
            for rang, (outil, parametres, statut) in enumerate((
                ("ecrire_fichier", {"chemin": "haiku.md", "contenu": "x"}, StatutAction.FAITE),
                ("ecrire_fichier", {"chemin": "brouillon.md"}, StatutAction.FAITE),
                ("supprimer_fichier", {"chemin": "brouillon.md"}, StatutAction.FAITE),
                ("ecrire_fichier", {"chemin": "rate.md"}, StatutAction.ECHOUEE),
                ("notifier_proprietaire", {"texte": "Bloqué sur le comptage."},
                 StatutAction.FAITE),
            )):  # fmt: skip
                action = await journal.prevoir_action(boucle, outil, parametres, f"c-{rang}")
                await journal.marquer_action(action.id, StatutAction.EN_COURS)
                await journal.marquer_action(action.id, statut, "ok")
            await registre.creer(DemandeApprobation(
                agent="principal", projet="Estran", carte=carte, boucle=boucle, cle="c-0",
                outil="ecrire_fichier", parametres={"chemin": "haiku.md"}, raison="Écriture.",
            ))  # fmt: skip
            await registre.creer(DemandeApprobation(
                agent="principal", projet="Estran", carte="AUTRE", boucle=boucle, cle="c-9",
            ))  # fmt: skip
            return carte
        finally:
            kanban.fermer()
            journal.fermer()
            registre.fermer()

    id_carte = asyncio.run(preparer())
    detail = vues.detail_carte(dossier, "principal", id_carte)
    assert [(f["chemin"], f["operation"]) for f in detail["fichiers"]] == [
        ("haiku.md", "ecrit"), ("brouillon.md", "supprime"),
    ]  # fmt: skip
    assert [n["texte"] for n in detail["notifications"]] == ["Bloqué sur le comptage."]
    assert [(d["outil"], d["raison"], d["reponse"]) for d in detail["approbations"]] == [
        ("ecrire_fichier", "Écriture.", None)
    ]
    assert detail["approbations"][0]["parametres"] == {"chemin": "haiku.md"}
    assert len(detail["actions"]) == 5 and detail["actions"][0]["resultat"] == "ok"
    assert len(detail["boucles"]) == 1

    client = TestClient(
        creer_application(ContexteApi(dossier, dossier.racine / "interface.yaml")), base_url=BASE
    )
    url = f"/api/agents/principal/cartes/{id_carte}"
    assert client.get(f"{url}/detail").json()["carte"]["titre"] == "test 04"
    assert client.get("/api/agents/principal/cartes/INCONNUE/detail").status_code == 404
    lu = client.get(f"{url}/fichier", params={"chemin": "haiku.md"})
    assert lu.status_code == 200, lu.text
    assert lu.json() == {"chemin": "haiku.md", "taille": 17, "tronque": False,
                         "binaire": False, "contenu": "Mer qui se retire"}  # fmt: skip
    # Seuls les fichiers écrits par la carte : ni un autre fichier, ni un chemin détourné.
    for chemin, statut in (("secret.txt", 404), ("../../agent.db", 404), ("rate.md", 404),
                           ("brouillon.md", 410)):  # fmt: skip
        assert client.get(f"{url}/fichier", params={"chemin": chemin}).status_code == statut


def test_fichiers_produits_telecharges_et_ouverts(
    dossier: DossierDonnees, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0084 : un fichier produit se télécharge (image affichée, le reste en pièce
    jointe, jamais interprété) et s'ouvre sur la machine ; mêmes refus que l'aperçu."""
    from estran.interfaces.types import StatutAction
    from estran.modules.plateforme import emplacement as em

    travail = dossier.dossier_agent("principal") / "travail" / "Estran"
    travail.mkdir(parents=True)
    (travail / "rapport.md").write_text("# Rapport", encoding="utf-8")
    (travail / "vague.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (travail / "secret.txt").write_text("non", encoding="utf-8")

    async def preparer() -> str:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        journal = JournalBoucleSQLite(dossier.agent_db("principal"), dossier.objets)
        try:
            carte = await kanban.creer(Carte(projet="Estran", titre="rapport"))
            boucle = await journal.ouvrir_boucle(carte, "standard")
            for rang, chemin in enumerate(("rapport.md", "vague.png")):
                action = await journal.prevoir_action(
                    boucle, "ecrire_fichier", {"chemin": chemin}, f"c-{rang}"
                )
                await journal.marquer_action(action.id, StatutAction.EN_COURS)
                await journal.marquer_action(action.id, StatutAction.FAITE, "ok")
            return carte
        finally:
            kanban.fermer()
            journal.fermer()

    id_carte = asyncio.run(preparer())
    client = TestClient(
        creer_application(ContexteApi(dossier, dossier.racine / "interface.yaml")), base_url=BASE
    )
    url = f"/api/agents/principal/cartes/{id_carte}/fichier"
    md = client.get(f"{url}/brut", params={"chemin": "rapport.md"})
    assert md.status_code == 200 and md.content == b"# Rapport"
    assert md.headers["content-type"] == "application/octet-stream"
    assert md.headers["content-disposition"].startswith("attachment")
    assert md.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in md.headers["content-security-policy"]
    png = client.get(f"{url}/brut", params={"chemin": "vague.png"})
    assert png.headers["content-type"] == "image/png"
    assert png.headers["content-disposition"].startswith("inline")

    ouverts: list[tuple[str, str]] = []
    monkeypatch.setattr(em, "ouvrir_fichier", lambda c, s: ouverts.append(("app", c.name)))
    monkeypatch.setattr(em, "montrer_fichier", lambda c, s: ouverts.append(("dossier", c.name)))
    ecriture = {"X-Estran": "1"}
    r = client.post(f"{url}/ouvrir", json={"chemin": "rapport.md"}, headers=ecriture)
    assert r.status_code == 200, r.text
    r = client.post(
        f"{url}/ouvrir", json={"chemin": "vague.png", "mode": "dossier"}, headers=ecriture
    )
    assert r.status_code == 200, r.text
    assert ouverts == [("app", "rapport.md"), ("dossier", "vague.png")]
    for chemin in ("secret.txt", "../../agent.db"):
        assert client.get(f"{url}/brut", params={"chemin": chemin}).status_code == 404
        refus = client.post(f"{url}/ouvrir", json={"chemin": chemin}, headers=ecriture)
        assert refus.status_code == 404
    assert ouverts == [("app", "rapport.md"), ("dossier", "vague.png")]

    # Carte kanban simplifiée (ADR 0083) : ligne d'action, fichiers d'une carte terminée.
    from estran.interfaces.types import EtatCarte

    planche = client.get("/api/agents/principal/kanban").json()["cartes"]
    lue = next(c for c in planche if c["id"] == id_carte)
    assert lue["resume"] == "Pas encore commencée" and lue["conversation"] is True

    async def lire() -> Carte:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        try:
            return await kanban.lire(id_carte)
        finally:
            kanban.fermer()

    carte = asyncio.run(lire())
    terminee = carte.model_copy(update={"etat": EtatCarte.TERMINE})
    en_cours = carte.model_copy(update={"etat": EtatCarte.EN_COURS})
    assert vues.resumes_cartes(dossier, "principal", [terminee])[id_carte] == {
        "resume": "Résultat livré", "fichiers": ["rapport.md", "vague.png"],
    }  # fmt: skip
    assert vues.resumes_cartes(dossier, "principal", [en_cours])[id_carte]["resume"] == (
        "Écrit vague.png"
    )


def test_phrases_d_action_en_langage_courant() -> None:
    """ADR 0083 : ce que fait un agent, lisible sans connaître les noms d'outils."""
    assert vues.phrase_action("ecrire_fichier", {"chemin": "docs/a.md"}) == "Écrit docs/a.md"
    assert vues.phrase_action("chercher_web", {"requete": "marées"}) == (
        "Cherche sur le web « marées »"
    )
    assert vues.phrase_action("lire_page", {"url": "https://exemple.org/x?y"}) == (
        "Lit une page de exemple.org"
    )
    assert vues.phrase_action("mcp_meteo", {}) == "Utilise l'outil mcp_meteo"
    long = vues.phrase_action("executer_commande", {"commande": "x" * 200})
    assert len(long) < 80 and long.endswith("… »")


def test_equipage_ce_que_fait_chaque_agent(dossier: DossierDonnees) -> None:
    """ADR 0083 : ce qui attend le propriétaire passe d'abord, puis la carte en cours avec
    sa dernière action ; sans carte active, l'agent est au repos."""
    from estran.interfaces.types import DemandeApprobation, EtatCarte, StatutAction
    from estran.modules.controle import RegistreApprobationsSQLite

    async def preparer() -> tuple[str, str]:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        journal = JournalBoucleSQLite(dossier.agent_db("principal"), dossier.objets)
        registre = RegistreApprobationsSQLite(dossier.commun_db)
        try:
            en_cours = await kanban.creer(Carte(projet="Estran", titre="Rédiger l'ADR"))
            boucle = await journal.ouvrir_boucle(en_cours, "standard")
            action = await journal.prevoir_action(
                boucle, "ecrire_fichier", {"chemin": "docs/adr/0083.md"}, "c-0"
            )
            await journal.marquer_action(action.id, StatutAction.EN_COURS)
            attente = await kanban.creer(Carte(projet="Estran", titre="Publier la 0.7"))
            await registre.creer(DemandeApprobation(
                agent="principal", projet="Estran", carte=attente, boucle=boucle, cle="c-1",
                outil="git_publier", parametres={"titre": "Version 0.7"},
            ))  # fmt: skip
            return en_cours, attente
        finally:
            kanban.fermer()
            journal.fermer()
            registre.fermer()

    en_cours, attente = asyncio.run(preparer())

    async def lister() -> list[Carte]:
        kanban = KanbanSQLite(dossier.agent_db("principal"))
        try:
            return await kanban.lister()
        finally:
            kanban.fermer()

    # La vue ne fait que lire : les états sont posés sur les cartes lues.
    etats = {en_cours: EtatCarte.EN_COURS, attente: EtatCarte.EN_ATTENTE_APPROBATION}
    cartes = [c.model_copy(update={"etat": etats[c.id]}) for c in asyncio.run(lister())]
    membre = vues.equipier(dossier, "principal", cartes)
    assert membre["etat"] == "attend" and membre["actives"] == 2
    assert membre["carte"] == {"id": attente, "titre": "Publier la 0.7", "conversation": True}
    assert membre["action"] == "Attend votre accord : publie « Version 0.7 »"
    seule = [c for c in cartes if c.id == en_cours]
    membre = vues.equipier(dossier, "principal", seule)
    assert membre["etat"] == "travaille" and membre["action"] == "Écrit docs/adr/0083.md"
    assert membre["depuis"]
    assert vues.equipier(dossier, "principal", [])["etat"] == "repos"


def test_vue_inter_agents_filtre_destinataires_exact_et_dates_sans_microsecondes(
    dossier: DossierDonnees,
) -> None:
    # Un filtre agent="ia" ne doit pas matcher ["specialiste-ia"].
    _inserer(
        dossier.commun_db,
        "message",
        auteur="principal",
        espace="direct",
        canal="c1",
        destinataires=["specialiste-ia"],
        fil="F1",
        type="information",
        contenu="x",
        rang=1,
        version=1,
        priorite=3,
        references=[],
        mots_cles=[],
        meta={},
        epingle=False,
        version_schema=7,
    )
    _inserer(
        dossier.commun_db,
        "message",
        auteur="principal",
        espace="direct",
        canal="c2",
        destinataires=["ia"],
        fil="F2",
        type="information",
        contenu="y",
        rang=2,
        version=1,
        priorite=3,
        references=[],
        mots_cles=[],
        meta={},
        epingle=False,
        version_schema=7,
    )
    vue_ia = vues.vue_inter_agents(dossier.commun_db, _f(minutes=180, agent="ia"))
    assert {(lien["de"], lien["vers"]) for lien in vue_ia["liens"]} == {("principal", "ia")}

    # Dates sans microsecondes dans span et carte : pas d'erreur 500.
    sans_us = (MAINTENANT - timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with closing(sqlite3.connect(dossier.telemetrie_db)) as cnx, cnx:
        cnx.execute(
            "INSERT INTO span (id_span, id_trace, id_parent, module, nom, debut, fin, "
            "duree_ms, statut, agent, attributs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "s1",
                "t1",
                None,
                "boucle",
                "boucle.tour",
                sans_us,
                sans_us,
                1.0,
                "ok",
                "principal",
                "{}",
            ),
        )
    carte = vues.carte_composants(dossier.telemetrie_db, {"principal": {"etat": "actif"}}, _f())
    assert any(n["module"] == "boucle" and n["etat"] == "actif" for n in carte["modules"])

    with closing(sqlite3.connect(dossier.agent_db("principal"))) as cnx, cnx:
        cnx.execute(
            "INSERT OR IGNORE INTO projet (id, nom, cree_le, modifie_le, version_schema) "
            "VALUES ('P1', 'Estran', ?, ?, 5)",
            (sans_us, sans_us),
        )
        cnx.execute(
            "INSERT INTO carte (id, projet_id, titre, description, priorite, etat, criteres, "
            "mode_validation, auteur, rang, nb_escalades, revision, cree_le, modifie_le, "
            "version_schema) VALUES ('C_NO_US', 'P1', 'Sans us', '', 3, 'termine', '[]', "
            "'auto_evaluation', 'proprietaire', 0, 0, 0, ?, ?, 5)",
            (sans_us, sans_us),
        )
    k = vues.vue_kanban(dossier, _f(minutes=7 * 1440))
    assert k["temps_cycle_h"]["cartes"] >= 1

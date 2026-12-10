"""Prototype de mesures de performance du lot 1 (étape 1.10, spécifications techniques 13.3).

Mesure, sur la machine où il tourne, les six objectifs de la section 13.3 et les compare aux
cibles « PC ou serveur » et « Raspberry Pi 5 ». Les cibles sont initiales : ce prototype sert
à les confirmer ou à les corriger.

    uv run python evals/performance/mesurer.py                 # tout, 100 000 portions RAG
    uv run python evals/performance/mesurer.py --portions 20000 --json resultats.json
    uv run python evals/performance/mesurer.py --seulement tour rag

Aucun appel réseau, aucun coût : le modèle de langage est simulé (réponse instantanée) pour
isoler le surcoût du harnais, et l'index RAG est rempli de portions synthétiques. L'embedding
n'est mesuré que si le modèle a été téléchargé (« estran rag modele telecharger »).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import platform
import random
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CONFIG = RACINE_DEPOT / "config"
TEXTE_MOTS = """estran marée sable rocher varech bigorneau goéland phare digue chenal vasière
laisse courant houle écume coquillage crabe salicorne ponton bouée balise jusant flot rapport
carte agent modèle mémoire contexte budget sauvegarde kanban validation"""
MOTS = TEXTE_MOTS.split()


@dataclass
class Mesure:
    nom: str
    valeur: float | None
    unite: str
    cible_pc: float
    cible_pi: float
    plus_grand_est_mieux: bool = False
    note: str = ""

    def verdict(self, cible: float) -> str:
        if self.valeur is None:
            return "non mesuré"
        ok = self.valeur >= cible if self.plus_grand_est_mieux else self.valeur <= cible
        return "atteint" if ok else "manqué"


# --- Outils ----------------------------------------------------------------------------------


def rss_mo(pid: int) -> float | None:
    """Mémoire résidente d'un processus, en Mo, sans dépendance (Linux, macOS, Windows)."""
    statut = Path(f"/proc/{pid}/status")
    if statut.is_file():
        for ligne in statut.read_text().splitlines():
            if ligne.startswith("VmRSS:"):
                return int(ligne.split()[1]) / 1024
    if sys.platform == "win32":
        sortie = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        champs = sortie.strip().split('","')
        if len(champs) >= 5:
            return int("".join(c for c in champs[4] if c.isdigit())) / 1024
        return None
    sortie = subprocess.run(
        ["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()
    return int(sortie) / 1024 if sortie.isdigit() else None


def attendre(condition: Callable[[], Any], delai: float = 90) -> Any:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        with contextlib.suppress(Exception):
            valeur = condition()
            if valeur:
                return valeur
        time.sleep(0.05)
    raise TimeoutError("condition jamais atteinte")


def texte_synthetique(generateur: random.Random, mots: int = 60) -> str:
    return " ".join(generateur.choice(MOTS) for _ in range(mots))


# --- 1 et 6 : démarrage jusqu'au tableau de bord, RAM du cœur pour 2 agents ------------------


def mesurer_demarrage_et_ram(dossier: Path) -> list[Mesure]:
    from estran.persistance import DossierDonnees, initialiser

    racine = dossier / "donnees"
    initialiser(DossierDonnees(racine), ["alpha", "beta"])
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "ESTRAN_API__PORT": "0",
        "ESTRAN_TELEMETRIE__ACTIF": "true",
        # La page d'accueil et /api/etat sans mot de passe, comme dans l'outil d'endurance.
        "ESTRAN_API__AUTHENTIFICATION": "false",
    }
    commande = [
        sys.executable,
        "-m",
        "estran",
        "superviseur",
        "--racine",
        str(racine),
        "--fichier",
        str(CONFIG / "estran.yaml"),
        "--modeles",
        str(CONFIG / "modeles.yaml"),
        "--roles",
        str(CONFIG / "roles.yaml"),
    ]
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    debut = time.perf_counter()
    processus = subprocess.Popen(
        commande,
        cwd=RACINE_DEPOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **options,
    )
    try:
        adresse = racine / "interface.json"

        def tableau_de_bord_pret() -> bool:
            url = json.loads(adresse.read_text("utf-8"))["url"]
            with urllib.request.urlopen(url + "api/etat", timeout=2) as reponse:
                return (
                    reponse.status == 200
                    and b"<html" in urllib.request.urlopen(url, timeout=2).read(2000).lower()
                )

        attendre(tableau_de_bord_pret)
        demarrage = time.perf_counter() - debut

        def agents_prets() -> dict[str, Any] | None:
            etat = json.loads((racine / "superviseur.json").read_text("utf-8"))
            agents = etat.get("agents", {})
            prets = [a for a in agents.values() if a.get("etat") == "inactif" and a.get("pid")]
            return agents if len(prets) == 2 else None

        agents = attendre(agents_prets)
        time.sleep(3)  # laisse retomber les allocations du démarrage
        pids = [processus.pid] + [int(a["pid"]) for a in agents.values()]
        memoires = [rss_mo(p) for p in pids]
        ram = None if None in memoires else sum(m for m in memoires if m is not None)
        detail = ", ".join(
            f"{n} {m:.0f} Mo"
            for n, m in zip(["superviseur", *agents], memoires, strict=True)
            if m is not None
        )
    finally:
        if sys.platform == "win32":
            processus.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            processus.send_signal(signal.SIGTERM)
        try:
            processus.wait(60)
        except subprocess.TimeoutExpired:
            processus.kill()
    return [
        Mesure(
            "Démarrage jusqu'au tableau de bord",
            round(demarrage, 2),
            "s",
            5,
            15,
            note="superviseur, 2 agents, API et page servies",
        ),
        Mesure(
            "RAM du cœur hors modèles, 2 agents",
            None if ram is None else round(ram),
            "Mo",
            600,
            1024,
            note=detail,
        ),
    ]


# --- 2 : surcoût du harnais par tour ---------------------------------------------------------


def mesurer_tour(dossier: Path, cartes: int = 20, tours_par_carte: int = 5) -> list[Mesure]:
    from estran.core.appel_modeles import ResultatAppel
    from estran.core.boucle import BoucleAgentique
    from estran.core.config import ConfigBoucle
    from estran.interfaces.types import Carte, ModeValidation, ReponseModele, Verdict
    from estran.modules.journal_boucle import JournalBoucleSQLite
    from estran.modules.kanban import KanbanSQLite
    from estran.persistance import DossierDonnees, initialiser

    donnees = DossierDonnees(dossier / "tour")
    initialiser(donnees, ["principal"])

    class Modele:
        async def generer_pour_niveau(
            self,
            niveau: Any,
            messages: Sequence[Any],
            outils: Any = (),
            parametres: Any = None,
            agent: Any = None,
        ) -> ResultatAppel:
            faits = sum(1 for m in messages if m.role == "tool")
            if faits >= tours_par_carte - 1:
                reponse = ReponseModele(contenu="Fini.", tokens_entree=1000, tokens_sortie=50)
            else:
                appel = {"id": f"a{faits}", "nom": "lire", "arguments": {"page": faits}}
                reponse = ReponseModele(
                    contenu="", appels_outils=[appel], tokens_entree=1000, tokens_sortie=20
                )
            return ResultatAppel(reponse=reponse, modele="simule")

    class Lire:
        def decrire(self) -> dict[str, Any]:
            return {
                "nom": "lire",
                "description": "Lit une page",
                "risque": "lecture",
                "parametres": {"type": "object", "properties": {}},
            }

        async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
            return {"texte": "contenu " * 50}

    class Validateur:
        async def valider(self, carte: Any, resultat: str) -> Verdict:
            return Verdict(valide=True, score=1.0, motif="ok")

    async def scenario() -> float:
        kanban = KanbanSQLite(donnees.agent_db("principal"))
        journal = JournalBoucleSQLite(donnees.agent_db("principal"), donnees.objets)
        try:
            for i in range(cartes):
                await kanban.creer(
                    Carte(
                        projet="Perf",
                        titre=f"Carte {i}",
                        niveau="standard",
                        mode_validation=ModeValidation.AUTO_EVALUATION,
                    )
                )
            boucle = BoucleAgentique(
                agent="principal",
                kanban=kanban,
                journal=journal,
                generateur=Modele(),
                validateur=Validateur(),
                outils=[Lire()],
                config=ConfigBoucle(),
            )
            debut = time.perf_counter()
            while await boucle.executer_une_carte() is not None:
                pass
            return time.perf_counter() - debut
        finally:
            kanban.fermer()
            journal.fermer()

    duree = asyncio.run(scenario())
    par_tour = duree / (cartes * tours_par_carte) * 1000
    return [
        Mesure(
            "Surcoût du harnais par tour (hors modèle)",
            round(par_tour, 1),
            "ms",
            100,
            300,
            note=f"{cartes} cartes de {tours_par_carte} tours, validation et reçu compris, "
            "SQLite réel, modèle simulé",
        )
    ]


# --- 3 : recherche RAG ----------------------------------------------------------------------


def mesurer_rag(dossier: Path, portions: int) -> list[Mesure]:
    from estran.modules.rag import IndexTexteSQLite, IndexVectorielSQLite
    from estran.modules.rag.stockage import BaseRag

    generateur = random.Random(13)
    base = BaseRag(dossier / "rag.db")
    vectoriel = IndexVectorielSQLite(base, "synthetique", 384)
    texte = IndexTexteSQLite(base)

    def vecteur() -> list[float]:
        v = [generateur.gauss(0, 1) for _ in range(384)]
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    debut = time.perf_counter()
    lot = 2000
    for depart in range(0, portions, lot):
        with base.transaction():
            elements = []
            for i in range(depart, min(depart + lot, portions)):
                pid = f"p{i:07d}"
                texte.inserer_sync(pid, texte_synthetique(generateur))
                elements.append((pid, vecteur(), f"source{i % 50}"))
            vectoriel.inserer_lot_sync(elements)
    remplissage = time.perf_counter() - debut

    durees_vec, durees_txt, durees_tot = [], [], []
    for _ in range(15):
        requete_v = vecteur()
        requete_t = " ".join(generateur.choice(MOTS) for _ in range(3))
        t0 = time.perf_counter()
        vectoriel.chercher_sync(requete_v, 20)
        t1 = time.perf_counter()
        texte.chercher_sync(requete_t, 20)
        t2 = time.perf_counter()
        durees_vec.append(t1 - t0)
        durees_txt.append(t2 - t1)
        durees_tot.append(t2 - t0)
    base.fermer()
    mediane = statistics.median(durees_tot) * 1000
    return [
        Mesure(
            f"Recherche RAG, {portions} portions, hors reranking",
            round(mediane),
            "ms",
            500,
            2000,
            note=f"médiane de 15 requêtes : vectoriel {statistics.median(durees_vec) * 1000:.0f}"
            f" ms + plein texte flou {statistics.median(durees_txt) * 1000:.0f} ms ; "
            f"remplissage {remplissage:.0f} s",
        )
    ]


# --- 4 : embedding --------------------------------------------------------------------------


def mesurer_embedding(racine: Path | None) -> list[Mesure]:
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        EmbedderONNX,
        dossier_modele,
        modele_present,
    )

    dossier = dossier_modele(racine) if racine else None
    if dossier is not None and not modele_present(E5_SMALL_INT8, dossier):
        dossier = None
    if dossier is None:
        return [
            Mesure(
                "Embedding",
                None,
                "portions/s",
                100,
                10,
                plus_grand_est_mieux=True,
                note="modèle absent : « estran rag modele telecharger » puis --racine",
            )
        ]
    generateur = random.Random(7)
    textes = [texte_synthetique(generateur, 120) for _ in range(256)]
    onnx = EmbedderONNX(dossier)
    onnx.vectoriser_sync(textes[:8])  # chargement et préchauffage
    debut = time.perf_counter()
    onnx.vectoriser_sync(textes)
    debit = len(textes) / (time.perf_counter() - debut)
    return [
        Mesure(
            "Embedding",
            round(debit),
            "portions/s",
            100,
            10,
            plus_grand_est_mieux=True,
            note="multilingual-e5-small int8, portions d'environ 120 mots",
        )
    ]


# --- 5 : pause d'un point de sauvegarde ------------------------------------------------------


def mesurer_sauvegarde(dossier: Path, cartes: int = 2000) -> list[Mesure]:
    from estran.interfaces.types import Carte
    from estran.modules.kanban import KanbanSQLite
    from estran.persistance import DossierDonnees, initialiser
    from estran.persistance.sauvegarde import PointsSauvegarde

    donnees = DossierDonnees(dossier / "sauvegarde")
    initialiser(donnees, ["alpha", "beta"])

    async def remplir(debut: int, nombre: int) -> None:
        for agent in ("alpha", "beta"):
            kanban = KanbanSQLite(donnees.agent_db(agent))
            try:
                for i in range(debut, debut + nombre):
                    await kanban.creer(
                        Carte(projet="Perf", titre=f"Carte {i}", description="x" * 400)
                    )
            finally:
                kanban.fermer()

    asyncio.run(remplir(0, cartes // 2))
    points = PointsSauvegarde(donnees, dossier / "etat-estran")
    premier = points.creer("initial", complet=True)
    asyncio.run(remplir(cartes // 2, 100))
    suivant = points.creer("incremental")
    return [
        Mesure(
            "Point de sauvegarde (hors assets), pause",
            round(suivant.duree_pause_ms / 1000, 2),
            "s",
            5,
            15,
            note=f"incrémental après 200 cartes ; premier point complet de {cartes} cartes :"
            f" pause {premier.duree_pause_ms / 1000:.2f} s, total "
            f"{premier.duree_totale_ms / 1000:.1f} s",
        )
    ]


# --- Rapport ---------------------------------------------------------------------------------


def rapport(mesures: list[Mesure]) -> str:
    lignes = [
        f"Machine : {platform.system()} {platform.release()} {platform.machine()}, "
        f"{os.cpu_count()} cœurs, Python {platform.python_version()}",
        "",
        "| Mesure | Valeur | Cible PC | Cible Pi 5 | Note |",
        "| --- | --- | --- | --- | --- |",
    ]
    for m in mesures:
        valeur = "—" if m.valeur is None else f"{m.valeur:g} {m.unite}"
        signe = ">" if m.plus_grand_est_mieux else "<"
        lignes.append(
            f"| {m.nom} | {valeur} | {signe} {m.cible_pc:g} : {m.verdict(m.cible_pc)} | "
            f"{signe} {m.cible_pi:g} : {m.verdict(m.cible_pi)} | {m.note} |"
        )
    return "\n".join(lignes)


MESURES = ("demarrage", "tour", "rag", "embedding", "sauvegarde")


def main(arguments: Sequence[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parseur.add_argument("--portions", type=int, default=100_000)
    parseur.add_argument("--racine", type=Path, help="Dossier de données (modèle d'embedding)")
    parseur.add_argument("--seulement", nargs="+", choices=MESURES)
    parseur.add_argument("--json", type=Path, help="Écrit aussi les résultats en JSON")
    options = parseur.parse_args(arguments)
    choix = options.seulement or MESURES

    mesures: list[Mesure] = []
    dossier = Path(tempfile.mkdtemp(prefix="estran-perf-"))
    try:
        if "demarrage" in choix:
            mesures += mesurer_demarrage_et_ram(dossier)
        if "tour" in choix:
            mesures += mesurer_tour(dossier)
        if "rag" in choix:
            mesures += mesurer_rag(dossier, options.portions)
        if "embedding" in choix:
            mesures += mesurer_embedding(options.racine)
        if "sauvegarde" in choix:
            mesures += mesurer_sauvegarde(dossier)
    finally:
        shutil.rmtree(dossier, ignore_errors=True)

    print(rapport(mesures))
    if options.json:
        options.json.write_text(
            json.dumps([asdict(m) for m in mesures], ensure_ascii=False, indent=2), "utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

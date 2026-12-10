"""Endurance et charge d'Estran, pour le Raspberry Pi 5 ou un serveur (EF-QUA-02, ADR 0051).

Lance un vrai superviseur et ses agents dans une installation neuve, leur donne du travail,
relève la mémoire, le processeur, les descripteurs et le disque de tous les processus
d'Estran, provoque des pannes si on le demande, et rend un rapport JSON et un résumé ::

    # Endurance : 72 h, 2 agents, une carte par agent toutes les 5 minutes, un crash
    # d'agent toutes les 6 heures (sur le Pi : laisser tourner, relevé chaque minute)
    uv run python evals/endurance/endurance.py endurance --duree 72h --agents 2 \\
        --cadence 5m --crash 6h --rapport endurance.json

    # Charge : 200 cartes d'un coup sur 2 agents, débit et latences
    uv run python evals/endurance/endurance.py charge --cartes 200 --agents 2 \\
        --rapport charge.json

Modèles : simulés par défaut, par un petit serveur compatible OpenAI lancé ici même (aucun
coût, aucun réseau ; ``--latence-modele`` imite un modèle lent). Avec ``--reel``, ce sont les
modèles de ``--config`` (clés du coffre) : le travail donné reste le même.

Ce que l'outil vérifie, avec les cibles du Pi (ET-PLT-03, EF-QUA-02) :

- RAM d'Estran hors modèles (superviseur, agents, sous-processus) : moins de 1 024 Mo pour
  2 agents ;
- fuite : pente de la mémoire après la première heure (ou le premier tiers du passage),
  moins de 5 Mo par heure ;
- reprise après crash : chaque agent tué est relancé par le superviseur ;
- aucune action en double : chaque carte de travail a une seule sous-carte ;
- cartes terminées, bloquées, en attente (une action interrompue par un crash attend la
  réponse du propriétaire : c'est le comportement attendu, compté à part).

Le passage de 72 h et les mesures sur le Pi se font sur le matériel du propriétaire : la CI
ne lance qu'un passage court, pour vérifier l'outil lui-même.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import random
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psutil
import yaml

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CONFIG = RACINE_DEPOT / "config"
PROJET = "endurance"
MARQUE = "Endurance n°"
SUITE = "Suite de "
RAM_MAX_PI_MO = 1024.0
FUITE_MAX_MO_H = 5.0


# --- Modèles simulés --------------------------------------------------------------------------


class ModeleSimule(ThreadingHTTPServer):
    """Serveur compatible OpenAI (``/v1/chat/completions``) qui joue tous les rôles.

    L'exécutant d'une carte « Endurance n°N » écrit un fichier et crée une sous-carte
    « Suite de … », puis conclut ; une sous-carte est conclue tout de suite. Les autres rôles
    (classement, contrôle, validation, curateur) répondent dans leur format.
    """

    daemon_threads = True

    def __init__(self, latence_s: float = 0.0) -> None:
        super().__init__(("127.0.0.1", 0), _Requete)
        self.latence_s = latence_s
        self.appels = 0
        self.verrou = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def demarrer(self) -> ModeleSimule:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


def _texte(message: dict[str, Any]) -> str:
    contenu = message.get("content") or ""
    if isinstance(contenu, list):
        return " ".join(str(p.get("text", "")) for p in contenu if isinstance(p, dict))
    return str(contenu)


def repondre(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Réponse simulée : texte et appels d'outils (format OpenAI)."""
    systeme = _texte(messages[0]) if messages and messages[0].get("role") == "system" else ""
    if systeme.startswith("Tu valides"):
        return json.dumps({"valide": True, "score": 1.0, "motif": "Simulé."}), []
    if systeme.startswith("Tu classes"):
        return json.dumps({"niveau": "leger", "confiance": 0.9, "motif": "Simulé."}), []
    if systeme.startswith("Tu es le contrôleur"):
        return json.dumps({"avis": "conforme", "motif": "Simulé."}), []
    if systeme.startswith("Tu es le curateur"):
        return "[]", []
    tout = "\n".join(_texte(m) for m in messages if m.get("role") in ("system", "user"))
    if re.search(rf"{SUITE}{MARQUE}\d+", tout):
        return "Suite prise en compte.", []
    numero = re.search(rf"{MARQUE}(\d+)", tout)
    if numero is None or any(m.get("role") == "tool" for m in messages):
        return "Travail terminé.", []
    n = numero.group(1)
    appels = [
        {"nom": "ecrire_fichier",
         "arguments": {"chemin": f"travail-{n}.md", "contenu": f"Carte {n}.\n" * 20}},
        {"nom": "creer_carte", "arguments": {"titre": f"{SUITE}{MARQUE}{n}"}},
    ]  # fmt: skip
    return "", [
        {"id": f"appel-{n}-{i}", "type": "function",
         "function": {"name": a["nom"], "arguments": json.dumps(a["arguments"])}}
        for i, a in enumerate(appels)
    ]  # fmt: skip


class _Requete(BaseHTTPRequestHandler):
    server: ModeleSimule

    def log_message(self, *_: Any) -> None:  # silence
        return

    def do_POST(self) -> None:  # nom imposé par http.server
        longueur = int(self.headers.get("Content-Length", "0"))
        demande = json.loads(self.rfile.read(longueur) or b"{}")
        if self.server.latence_s:
            time.sleep(self.server.latence_s)
        messages = demande.get("messages", [])
        texte, appels = repondre(messages)
        with self.server.verrou:
            self.server.appels += 1
        entree = sum(len(_texte(m)) for m in messages) // 3 + 4 * len(messages)
        corps = json.dumps({
            "id": f"sim-{time.monotonic_ns()}", "object": "chat.completion",
            "created": int(time.time()), "model": demande.get("model", "simule"),
            "choices": [{
                "index": 0, "finish_reason": "tool_calls" if appels else "stop",
                "message": {"role": "assistant", "content": texte or None,
                            **({"tool_calls": appels} if appels else {})},
            }],
            "usage": {"prompt_tokens": entree, "completion_tokens": 20,
                      "total_tokens": entree + 20},
        }).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


# --- Installation -----------------------------------------------------------------------------


def preparer(racine: Path, source: Path, agents: Sequence[str], url_modele: str | None) -> Path:
    """Copie la configuration ; en simulé, tous les modèles pointent vers le serveur local."""
    from estran.persistance import DossierDonnees, initialiser

    config = racine / "config"
    config.mkdir(parents=True, exist_ok=True)
    for fichier in source.glob("*.yaml"):
        shutil.copy2(fichier, config / fichier.name)
    if url_modele is not None:
        registre = yaml.safe_load((source / "modeles.yaml").read_text(encoding="utf-8"))
        registre["modeles"] = [
            {"nom": m["nom"], "fournisseur": "compatible-openai", "identifiant": "simule",
             "point_acces": url_modele, "fenetre": 32768, "sortie_max": 4096,
             "prix": {"entree": 0, "sortie": 0}, "capacites": ["outils", "sortie_structuree"],
             "tokenizer": "estimation", "parametres": {"delai_s": 60}}
            for m in registre["modeles"]
        ]  # fmt: skip
        (config / "modeles.yaml").write_text(yaml.safe_dump(registre), encoding="utf-8")
    initialiser(DossierDonnees(racine / "donnees"), list(agents))
    return config


@dataclass
class Superviseur:
    racine: Path
    config: Path
    processus: subprocess.Popen[bytes] | None = None

    def lancer(self) -> None:
        commande = [sys.executable, "-m", "estran", "superviseur", "--racine",
                    str(self.racine / "donnees")]  # fmt: skip
        for option in ("fichier", "modeles", "roles", "politique", "budgets", "outils",
                       "routage", "agents", "proactif", "planification", "alertes"):  # fmt: skip
            nom = "estran" if option == "fichier" else option
            commande += [f"--{option}", str(self.config / f"{nom}.yaml")]
        env = {**os.environ, "PYTHONUTF8": "1", "ESTRAN_API__PORT": "0",
               "ESTRAN_API__AUTHENTIFICATION": "false"}  # fmt: skip
        options: dict[str, Any] = {}
        if sys.platform == "win32":
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.processus = subprocess.Popen(
            commande, cwd=self.racine, env=env, stdout=subprocess.DEVNULL,
            stderr=(self.racine / "superviseur.log").open("wb"), **options,
        )  # fmt: skip

    def etat(self) -> dict[str, Any]:
        with contextlib.suppress(OSError, ValueError):
            donnees: dict[str, Any] = json.loads(
                (self.racine / "donnees/superviseur.json").read_text("utf-8")
            )
            return donnees
        return {}

    def pids_agents(self) -> dict[str, int]:
        return {nom: int(a["pid"]) for nom, a in self.etat().get("agents", {}).items()
                if a.get("pid")}  # fmt: skip

    def url_api(self) -> str | None:
        with contextlib.suppress(OSError, ValueError, KeyError):
            return str(json.loads((self.racine / "donnees/interface.json").read_text())["url"])
        return None

    def arreter(self) -> None:
        if self.processus is None:
            return
        if sys.platform == "win32":
            self.processus.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            self.processus.send_signal(signal.SIGTERM)
        try:
            self.processus.wait(60)
        except subprocess.TimeoutExpired:
            self.processus.kill()


def attendre(condition: Callable[[], Any], delai: float = 120, pas: float = 0.5) -> Any:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        with contextlib.suppress(Exception):
            resultat = condition()
            if resultat:
                return resultat
        time.sleep(pas)
    raise TimeoutError("condition non remplie à temps")


# --- Travail et relevés -----------------------------------------------------------------------


def creer_cartes(racine: Path, agent: str, numeros: Sequence[int]) -> None:
    import asyncio

    from estran.interfaces.types import Carte
    from estran.modules.kanban import KanbanSQLite
    from estran.persistance import DossierDonnees

    kanban = KanbanSQLite(DossierDonnees(racine / "donnees").agent_db(agent))

    async def creer() -> None:
        for n in numeros:
            await kanban.creer(Carte(projet=PROJET, titre=f"{MARQUE}{n}",
                                     description="Écris le fichier de travail, puis crée la "
                                     "sous-tâche de suite.", niveau="leger"))  # fmt: skip

    try:
        asyncio.run(creer())
    finally:
        kanban.fermer()


def _lire_base(chemin: Path, requete: str) -> list[tuple[Any, ...]]:
    connexion = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True, timeout=10)
    try:
        return connexion.execute(requete).fetchall()
    finally:
        connexion.close()


def bilan_cartes(racine: Path, agents: Sequence[str]) -> dict[str, Any]:
    """États des cartes, latences de bout en bout et actions en double, tous agents."""
    etats: dict[str, int] = {}
    latences: list[float] = []
    doubles = 0
    inconnues = 0
    for agent in agents:
        base = racine / "donnees/agents" / agent / "agent.db"
        for etat, nombre in _lire_base(
            base,
            f"""
            SELECT c.etat, count(*) FROM carte c JOIN projet p ON p.id = c.projet_id
            WHERE p.nom = '{PROJET}' AND c.parent_id IS NULL GROUP BY c.etat""",
        ):
            etats[etat] = etats.get(etat, 0) + nombre
        for (secondes,) in _lire_base(
            base,
            f"""
            SELECT (julianday(fin.le) - julianday(debut.le)) * 86400
            FROM carte c JOIN projet p ON p.id = c.projet_id
            JOIN transition_carte debut ON debut.carte_id = c.id AND debut.de IS NULL
            JOIN transition_carte fin ON fin.carte_id = c.id AND fin.vers = 'termine'
            WHERE p.nom = '{PROJET}' AND c.parent_id IS NULL""",
        ):
            latences.append(float(secondes))
        # Une carte de travail ne crée qu'une sous-carte : deux, c'est une action rejouée.
        doubles += sum(
            n - 1
            for (n,) in _lire_base(
                base,
                """
            SELECT count(*) FROM carte WHERE parent_id IS NOT NULL
            GROUP BY parent_id HAVING count(*) > 1""",
            )
        )
        inconnues += _lire_base(base, "SELECT count(*) FROM action WHERE statut = 'inconnue'")[0][0]
    return {"etats": etats, "latences_s": latences, "actions_en_double": doubles,
            "actions_inconnues": inconnues}  # fmt: skip


@dataclass
class Releve:
    t_s: float
    ram_mo: float
    cpu_pct: float
    processus: int
    descripteurs: int
    fils: int
    disque_mo: float
    terminees: int
    api_ms: float | None
    #: Mémoire par processus : superviseur, chaque agent, autres sous-processus.
    par_processus: dict[str, float] = field(default_factory=dict)


def _taille_mo(dossier: Path) -> float:
    total = 0
    for chemin in dossier.rglob("*"):
        with contextlib.suppress(OSError):
            if chemin.is_file():
                total += chemin.stat().st_size
    return total / 1e6


class Releveur:
    """Mémoire, processeur, descripteurs et fils de tous les processus d'Estran."""

    def __init__(self, superviseur: Superviseur) -> None:
        self.superviseur = superviseur
        self._suivis: dict[int, psutil.Process] = {}

    def processus(self) -> list[psutil.Process]:
        assert self.superviseur.processus is not None
        with contextlib.suppress(psutil.Error):
            racine = psutil.Process(self.superviseur.processus.pid)
            tous = [racine, *racine.children(recursive=True)]
            for p in tous:  # garder le même objet : cpu_percent compare à l'appel précédent
                self._suivis.setdefault(p.pid, p)
            return [self._suivis[p.pid] for p in tous]
        return []

    def relever(self, debut: float, agents: Sequence[str]) -> Releve:
        ram = cpu = 0.0
        descripteurs = fils = 0
        vivants = self.processus()
        detail: dict[str, float] = {}
        for p in vivants:
            with contextlib.suppress(psutil.Error):
                rss = p.memory_info().rss / 1e6
                nom = _nom_processus(p, self.superviseur)
                detail[nom] = round(detail.get(nom, 0.0) + rss, 1)
                ram += rss
                cpu += p.cpu_percent(None)
                fils += p.num_threads()
                descripteurs += _descripteurs(p)
        api_ms = None
        url = self.superviseur.url_api()
        if url:
            with contextlib.suppress(OSError):
                t = time.perf_counter()
                urllib.request.urlopen(url + "api/etat", timeout=10).read()
                api_ms = round((time.perf_counter() - t) * 1000, 1)
        bilan = bilan_cartes(self.superviseur.racine, agents)
        return Releve(
            t_s=round(time.monotonic() - debut, 1), ram_mo=round(ram, 1), cpu_pct=round(cpu, 1),
            processus=len(vivants), descripteurs=descripteurs, fils=fils,
            disque_mo=round(_taille_mo(self.superviseur.racine / "donnees"), 2),
            terminees=bilan["etats"].get("termine", 0), api_ms=api_ms, par_processus=detail,
        )  # fmt: skip


def _descripteurs(p: psutil.Process) -> int:
    """Descripteurs ouverts (POSIX) ou handles (Windows)."""
    compter = getattr(p, "num_fds", None) or getattr(p, "num_handles", None)
    return int(compter()) if compter is not None else 0


def _nom_processus(p: psutil.Process, superviseur: Superviseur) -> str:
    if superviseur.processus is not None and p.pid == superviseur.processus.pid:
        return "superviseur"
    ligne = p.cmdline()
    if "estran.modules.modeles.passerelle" in ligne:
        return "passerelle"
    if "agent" in ligne and ligne.index("agent") + 1 < len(ligne):
        return f"agent {ligne[ligne.index('agent') + 1]}"
    return "autres"


def pente_par_heure(points: Sequence[tuple[float, float]]) -> float | None:
    """Pente (unités par heure) de la régression linéaire des points (secondes, valeur)."""
    if len(points) < 3:
        return None
    xs = [x / 3600 for x, _ in points]
    ys = [y for _, y in points]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    variance = sum((x - mx) ** 2 for x in xs)
    if variance == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / variance


def centile(valeurs: Sequence[float], q: float) -> float | None:
    if not valeurs:
        return None
    ordonnees = sorted(valeurs)
    return round(ordonnees[min(len(ordonnees) - 1, round(q * (len(ordonnees) - 1)))], 2)


def arrondi(valeur: float | None, chiffres: int = 2) -> float | None:
    return None if valeur is None else round(valeur, chiffres)


# --- Passages ---------------------------------------------------------------------------------


@dataclass
class Rapport:
    mode: str
    modeles: str
    machine: dict[str, Any]
    parametres: dict[str, Any]
    debut: str
    duree_s: float = 0.0
    releves: list[Releve] = field(default_factory=list)
    crashs: list[dict[str, Any]] = field(default_factory=list)
    cartes: dict[str, Any] = field(default_factory=dict)
    #: Erreurs du journal du superviseur (dont points de sauvegarde automatiques manqués).
    journal: dict[str, Any] = field(default_factory=dict)
    synthese: dict[str, Any] = field(default_factory=dict)
    verdicts: dict[str, bool] = field(default_factory=dict)

    def vers_dict(self) -> dict[str, Any]:
        return asdict(self)


def machine() -> dict[str, Any]:
    modele = Path("/proc/device-tree/model")
    return {
        "systeme": platform.platform(), "python": platform.python_version(),
        "processeurs": os.cpu_count(), "ram_mo": round(psutil.virtual_memory().total / 1e6),
        "modele": modele.read_text(errors="replace").strip("\0 \n") if modele.is_file() else "",
    }  # fmt: skip


def synthese(rapport: Rapport, agents: int, echauffement_s: float) -> None:
    rams = [r.ram_mo for r in rapport.releves]
    stables = [(r.t_s, r.ram_mo) for r in rapport.releves if r.t_s >= echauffement_s]
    descripteurs = [(r.t_s, float(r.descripteurs)) for r in rapport.releves
                    if r.t_s >= echauffement_s]  # fmt: skip
    api = [r.api_ms for r in rapport.releves if r.api_ms is not None]
    latences = rapport.cartes.pop("latences_s", [])
    terminees = rapport.cartes["etats"].get("termine", 0)
    rapport.synthese = {
        "ram_max_mo": max(rams, default=None), "ram_mediane_mo": statistics.median(rams)
        if rams else None,
        "pente_ram_mo_h": arrondi(pente_par_heure(stables)),
        "pente_descripteurs_h": arrondi(pente_par_heure(descripteurs)),
        "cpu_moyen_pct": arrondi(statistics.fmean(r.cpu_pct for r in rapport.releves))
        if rapport.releves else None,
        "disque_final_mo": rapport.releves[-1].disque_mo if rapport.releves else None,
        "cartes_terminees": terminees,
        "debit_cartes_min": round(terminees / (rapport.duree_s / 60), 2) if rapport.duree_s
        else None,
        "latence_carte_p50_s": centile(latences, 0.5),
        "latence_carte_p95_s": centile(latences, 0.95),
        "api_p95_ms": centile(api, 0.95),
    }  # fmt: skip
    ram_max = rapport.synthese["ram_max_mo"]
    pente = rapport.synthese["pente_ram_mo_h"]
    rapport.verdicts = {
        "aucune_action_en_double": rapport.cartes["actions_en_double"] == 0,
        "crashs_repris": all(c["repris"] for c in rapport.crashs),
        "aucune_carte_bloquee": rapport.cartes["etats"].get("bloque", 0) == 0,
        "points_de_sauvegarde_crees": rapport.journal.get("sauvegardes_manquees", 0) == 0,
    }
    if ram_max is not None and agents <= 2:
        rapport.verdicts["ram_sous_1_go_pour_2_agents"] = ram_max < RAM_MAX_PI_MO
    # La pente n'a de sens que sur un passage long (au moins une heure après l'échauffement).
    if pente is not None and rapport.duree_s - echauffement_s >= 3600:
        rapport.verdicts["pas_de_fuite_memoire"] = pente < FUITE_MAX_MO_H


def passage(args: argparse.Namespace) -> Rapport:
    agents = [f"agent{i + 1}" for i in range(args.agents)]
    modele = None if args.reel else ModeleSimule(args.latence_modele).demarrer()
    dossier = Path(args.dossier) if args.dossier else Path(tempfile.mkdtemp(prefix="estran-"))
    config = preparer(dossier, args.config, agents, None if modele is None else modele.url)
    superviseur = Superviseur(dossier, config)
    rapport = Rapport(
        mode=args.mode, modeles="reels" if args.reel else "simules", machine=machine(),
        parametres={k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()
                    if k != "fonction"},
        debut=datetime.now(UTC).isoformat(timespec="seconds"),
    )  # fmt: skip
    hasard = random.Random(args.graine)
    superviseur.lancer()
    try:
        attendre(lambda: len(superviseur.pids_agents()) == len(agents), delai=180)
        releveur = Releveur(superviseur)
        releveur.processus()  # amorce les compteurs de processeur
        debut = time.monotonic()
        numero = 0
        prochaine_carte = prochain_releve = prochain_crash = debut
        if args.mode == "charge":
            for i, agent in enumerate(agents):
                creer_cartes(dossier, agent, range(i + 1, args.cartes + 1, len(agents)))
            numero = args.cartes
        elif args.crash:
            prochain_crash = debut + args.crash
        fin = debut + args.duree
        while True:
            maintenant = time.monotonic()
            if args.mode == "endurance" and maintenant >= prochaine_carte and maintenant < fin:
                for agent in agents:
                    numero += 1
                    creer_cartes(dossier, agent, [numero])
                prochaine_carte = maintenant + args.cadence
            if args.mode == "endurance" and args.crash and maintenant >= prochain_crash:
                rapport.crashs.append(provoquer_crash(superviseur, hasard, debut))
                prochain_crash = maintenant + args.crash
            if maintenant >= prochain_releve:
                rapport.releves.append(releveur.relever(debut, agents))
                prochain_releve = maintenant + args.intervalle
            if args.mode == "charge":
                bilan = bilan_cartes(dossier, agents)["etats"]
                if sum(bilan.get(e, 0) for e in ("termine", "bloque", "annule")) >= numero:
                    break
                if maintenant >= fin:
                    break
            elif maintenant >= fin:
                break
            time.sleep(min(1.0, args.intervalle))
        if args.mode == "endurance":  # laisser finir le travail en cours
            with contextlib.suppress(TimeoutError):
                attendre(lambda: sum(bilan_cartes(dossier, agents)["etats"].get(e, 0)
                                     for e in ("termine", "bloque", "annule",
                                               "en_attente_approbation")) >= numero,
                         delai=args.attente)  # fmt: skip
        rapport.releves.append(releveur.relever(debut, agents))
        rapport.duree_s = round(time.monotonic() - debut, 1)
        rapport.cartes = {"creees": numero, **bilan_cartes(dossier, agents)}
        for c in rapport.crashs:  # un agent relancé a un nouveau processus
            c["repris"] = bool(c.get("repris")) or _repris(superviseur, c)
    finally:
        superviseur.arreter()
        rapport.journal = analyser_journal(dossier / "superviseur.log")
        if modele is not None:
            rapport.parametres["appels_modele"] = modele.appels
            modele.shutdown()
        if not args.dossier and not args.garder:
            shutil.rmtree(dossier, ignore_errors=True)
    synthese(rapport, len(agents), min(3600.0, args.duree / 3))
    return rapport


def analyser_journal(chemin: Path) -> dict[str, Any]:
    """Erreurs du superviseur : nombre, premières lignes, points de sauvegarde manqués."""
    if not chemin.is_file():
        return {}
    erreurs = [ligne for ligne in chemin.read_text(encoding="utf-8", errors="replace")
               .splitlines() if " ERROR " in ligne or " CRITICAL " in ligne]  # fmt: skip
    return {
        "erreurs": len(erreurs),
        "sauvegardes_manquees": sum("Point de sauvegarde" in e for e in erreurs),
        "exemples": erreurs[:10],
    }


def provoquer_crash(
    superviseur: Superviseur, hasard: random.Random, debut: float
) -> dict[str, Any]:
    """Tue un agent sans prévenir (SIGKILL) et attend que le superviseur le relance."""
    pids = superviseur.pids_agents()
    agent = hasard.choice(sorted(pids))
    pid = pids[agent]
    with contextlib.suppress(psutil.Error):
        psutil.Process(pid).kill()
    crash = {"t_s": round(time.monotonic() - debut, 1), "agent": agent, "pid": pid,
             "repris": False}  # fmt: skip
    with contextlib.suppress(TimeoutError):
        t = time.monotonic()
        attendre(lambda: superviseur.pids_agents().get(agent) not in (None, pid), delai=120)
        crash.update(repris=True, reprise_s=round(time.monotonic() - t, 1))
    return crash


def _repris(superviseur: Superviseur, crash: dict[str, Any]) -> bool:
    return superviseur.pids_agents().get(crash["agent"]) not in (None, crash["pid"])


# --- Ligne de commande ------------------------------------------------------------------------


def duree(texte: str) -> float:
    """``90``, ``90s``, ``5m``, ``6h``, ``3j`` ou ``3d`` en secondes."""
    trouve = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhjd]?)\s*", texte)
    if trouve is None:
        raise argparse.ArgumentTypeError(f"durée illisible : {texte!r}")
    facteur = {"": 1, "s": 1, "m": 60, "h": 3600, "j": 86400, "d": 86400}[trouve.group(2)]
    return float(trouve.group(1)) * facteur


VERDICTS = {
    "aucune_action_en_double": "aucune action en double",
    "crashs_repris": "chaque agent tué a été relancé",
    "aucune_carte_bloquee": "aucune carte bloquée",
    "points_de_sauvegarde_crees": "points de sauvegarde automatiques créés",
    "ram_sous_1_go_pour_2_agents": f"RAM sous {RAM_MAX_PI_MO:.0f} Mo pour 2 agents (EF-QUA-02)",
    "pas_de_fuite_memoire": f"pas de fuite mémoire (pente sous {FUITE_MAX_MO_H:g} Mo/h)",
}


def resume(rapport: Rapport) -> str:
    s = rapport.synthese
    lignes = [
        f"Estran, {rapport.mode} ({rapport.modeles}), {rapport.duree_s / 3600:.2f} h sur "
        f"{rapport.machine['modele'] or rapport.machine['systeme']}",
        f"Cartes : {rapport.cartes['creees']} créées, {s['cartes_terminees']} terminées, "
        f"états {rapport.cartes['etats']}, débit {s['debit_cartes_min']} par minute",
        f"Latence d'une carte : p50 {s['latence_carte_p50_s']} s, p95 {s['latence_carte_p95_s']} s"
        f" ; API p95 {s['api_p95_ms']} ms",
        f"RAM d'Estran : max {s['ram_max_mo']} Mo, médiane {s['ram_mediane_mo']} Mo, pente "
        f"{s['pente_ram_mo_h']} Mo/h ; processeur moyen {s['cpu_moyen_pct']} %",
        f"Crashs provoqués : {len(rapport.crashs)}, actions en double : "
        f"{rapport.cartes['actions_en_double']}, actions à trancher : "
        f"{rapport.cartes['actions_inconnues']}, erreurs du superviseur : "
        f"{rapport.journal.get('erreurs', 0)}",
    ]
    lignes += [f"{'✓' if ok else '✗'} {VERDICTS.get(nom, nom)}" for nom, ok in
               rapport.verdicts.items()]  # fmt: skip
    return "\n".join(lignes)


def main(arguments: Sequence[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sous = analyseur.add_subparsers(dest="mode", required=True)
    endurance = sous.add_parser("endurance", help="Travail régulier sur une longue durée")
    endurance.add_argument("--duree", type=duree, default=duree("72h"))
    endurance.add_argument(
        "--cadence", type=duree, default=duree("5m"), help="Une carte par agent à chaque cadence"
    )
    endurance.add_argument(
        "--crash",
        type=duree,
        default=0.0,
        help="Tuer un agent au hasard à cet intervalle (0 : jamais)",
    )
    endurance.add_argument(
        "--intervalle", type=duree, default=duree("60s"), help="Intervalle des relevés"
    )
    endurance.add_argument(
        "--attente",
        type=duree,
        default=duree("5m"),
        help="À la fin, délai laissé au travail en cours",
    )
    charge = sous.add_parser("charge", help="Beaucoup de cartes d'un coup")
    charge.add_argument("--cartes", type=int, default=200)
    charge.add_argument("--duree", type=duree, default=duree("2h"), help="Délai maximal")
    charge.add_argument("--intervalle", type=duree, default=duree("5s"))
    for commande in (endurance, charge):
        commande.add_argument("--agents", type=int, default=2)
        commande.add_argument(
            "--reel", action="store_true", help="Modèles de --config (clés du coffre), pas simulés"
        )
        commande.add_argument("--config", type=Path, default=CONFIG)
        commande.add_argument(
            "--latence-modele",
            type=float,
            default=0.2,
            help="Latence du modèle simulé, en secondes",
        )
        commande.add_argument("--dossier", help="Installation de test (sinon temporaire)")
        commande.add_argument(
            "--garder", action="store_true", help="Garder l'installation temporaire"
        )
        commande.add_argument("--graine", type=int, default=0)
        commande.add_argument("--rapport", type=Path, help="Rapport JSON complet")
    args = analyseur.parse_args(arguments)
    rapport = passage(args)
    if args.rapport:
        args.rapport.write_text(json.dumps(rapport.vers_dict(), indent=2, ensure_ascii=False)
                                + "\n", encoding="utf-8")  # fmt: skip
    print(resume(rapport))
    return 0 if all(rapport.verdicts.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

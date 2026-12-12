"""Modèles locaux proposés selon la machine détectée (ADR 0055).

Le catalogue (``catalogue_locaux.yaml``, remplaçable par ``config/modeles_locaux.yaml``)
décrit des modèles gratuits servis par Ollama. Pour chacun, la règle estime :

- où il tournerait : carte graphique dédiée si sa mémoire vidéo suffit, mémoire unifiée
  d'une puce Apple, sinon processeur et mémoire vive ;
- s'il tient : mémoire occupée en marche contre la mémoire laissée par le système et
  Estran ;
- sa vitesse : la génération est bornée par le débit mémoire, environ
  ``débit / taille des poids actifs`` tokens par seconde. Les débits sont des ordres de
  grandeur volontairement prudents, mesurés sur du matériel courant.

Le modèle conseillé est le meilleur qui tient et génère au moins ``SEUIL_CORRECT`` tokens
par seconde ; le plus petit est toujours proposé, même sur une machine très modeste, pour
qu'un agent puisse tourner sans aucun fournisseur en ligne.

Aucun outil n'est installé par Estran : Ollama (gratuit) s'installe à part ; Estran sait
ensuite demander à Ollama de télécharger le modèle choisi (``POST /api/pull``) et l'ajoute
au registre comme modèle « compatible-openai » appelé par LiteLLM.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
import yaml

from estran.modules.assistant.machine import Machine

__all__ = [
    "OLLAMA_LOCAL",
    "ModeleLocal",
    "Recommandation",
    "aide_installation",
    "charger_catalogue",
    "detecter_serveurs",
    "entree_registre",
    "nom_registre",
    "racine_ollama",
    "recommander",
    "telecharger",
]

OLLAMA_LOCAL = "http://127.0.0.1:11434/v1"
#: Serveurs compatibles OpenAI cherchés sur cette machine : nom, adresse, liste des modèles.
SERVEURS_CONNUS = (
    ("Ollama", "http://127.0.0.1:11434/v1"),
    ("LM Studio", "http://127.0.0.1:1234/v1"),
    ("llama.cpp", "http://127.0.0.1:8080/v1"),
)
#: Débit mémoire utile à la génération, en Go/s (ordres de grandeur prudents).
DEBIT_GPU = 250.0
DEBIT_APPLE = 60.0
DEBIT_PI = 6.0
DEBIT_ARM = 12.0
DEBIT_X86 = 28.0
#: Mémoire prise par Estran lui-même (superviseur, passerelle, un agent ; ADR 0052).
MEMOIRE_ESTRAN_GO = 1.0
SEUIL_RAPIDE = 15.0
SEUIL_CORRECT = 6.0
SEUIL_LENT = 2.5
LIBELLES_VITESSE = {
    "rapide": "rapide",
    "correcte": "correcte",
    "lente": "lente : réponses de plusieurs dizaines de secondes",
    "trop_lente": "trop lente pour un usage courant",
}


@dataclass(frozen=True)
class ModeleLocal:
    identifiant: str
    libelle: str
    parametres: float
    taille_go: float
    memoire_go: float
    fenetre: int
    qualite: int
    usage: str
    licence: str
    capacites: tuple[str, ...] = ()
    niveaux: tuple[str, ...] = ()
    actifs: float | None = None

    @property
    def poids_actifs_go(self) -> float:
        """Poids lus pour chaque token généré (une fraction seulement pour un modèle à experts)."""
        actifs = self.actifs or self.parametres
        return self.taille_go * min(1.0, actifs / self.parametres)


@dataclass(frozen=True)
class Recommandation:
    modele: ModeleLocal
    #: « gpu », « unifiee » ou « cpu ».
    materiel: str
    tient: bool
    vitesse_tps: float
    vitesse: str
    conseille: bool = False
    plus_petit: bool = False
    raison: str = ""
    installe: bool = False

    def en_dict(self) -> dict[str, Any]:
        donnees = asdict(self.modele)
        donnees["capacites"] = list(self.modele.capacites)
        donnees["niveaux"] = list(self.modele.niveaux)
        donnees.update(
            materiel=self.materiel,
            tient=self.tient,
            vitesse_tps=round(self.vitesse_tps, 1),
            vitesse=self.vitesse,
            vitesse_libelle=LIBELLES_VITESSE[self.vitesse],
            conseille=self.conseille,
            plus_petit=self.plus_petit,
            raison=self.raison,
            installe=self.installe,
            nom_registre=nom_registre(self.modele.identifiant),
            commande=f"ollama pull {self.modele.identifiant}",
        )
        return donnees


@dataclass
class ServeurDetecte:
    nom: str
    point_acces: str
    modeles: list[str] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


# --- catalogue -----------------------------------------------------------------------------


def charger_catalogue(dossier_config: Path | None = None) -> list[ModeleLocal]:
    """Catalogue livré, ou ``<config>/modeles_locaux.yaml`` s'il existe."""
    surcharge = dossier_config / "modeles_locaux.yaml" if dossier_config else None
    if surcharge is not None and surcharge.is_file():
        texte = surcharge.read_text(encoding="utf-8")
    else:
        texte = (
            resources.files("estran.modules.assistant")
            .joinpath("catalogue_locaux.yaml")
            .read_text(encoding="utf-8")
        )
    donnees = yaml.safe_load(texte) or {}
    catalogue = []
    for brut in donnees.get("modeles", []):
        catalogue.append(
            ModeleLocal(
                identifiant=str(brut["identifiant"]),
                libelle=str(brut.get("libelle") or brut["identifiant"]),
                parametres=float(brut["parametres"]),
                taille_go=float(brut["taille_go"]),
                memoire_go=float(brut["memoire_go"]),
                fenetre=int(brut["fenetre"]),
                qualite=int(brut.get("qualite", 0)),
                usage=str(brut.get("usage", "")),
                licence=str(brut.get("licence", "")),
                capacites=tuple(brut.get("capacites", [])),
                niveaux=tuple(brut.get("niveaux", [])),
                actifs=float(brut["actifs"]) if brut.get("actifs") else None,
            )
        )
    return sorted(catalogue, key=lambda m: (m.qualite, m.memoire_go))


# --- règle de choix ------------------------------------------------------------------------


def memoire_disponible_go(machine: Machine) -> float:
    """Mémoire vive laissée à un modèle : le système, les autres logiciels et Estran déduits."""
    bureau = machine.systeme in {"windows", "macos"}
    if bureau or (machine.ecran and machine.systeme != "raspberrypi"):
        reserve = max(3.0, machine.ram_go * 0.3)
    else:
        reserve = max(0.8, machine.ram_go * 0.2)
    return max(0.0, machine.ram_go - reserve - MEMOIRE_ESTRAN_GO)


def _debit_processeur(machine: Machine) -> float:
    if machine.systeme == "raspberrypi":
        return DEBIT_PI
    architecture = machine.architecture.lower()
    if architecture.startswith(("arm", "aarch")):
        return DEBIT_ARM
    return DEBIT_X86


def _classe(vitesse: float) -> str:
    if vitesse >= SEUIL_RAPIDE:
        return "rapide"
    if vitesse >= SEUIL_CORRECT:
        return "correcte"
    if vitesse >= SEUIL_LENT:
        return "lente"
    return "trop_lente"


def _evaluer(modele: ModeleLocal, machine: Machine) -> Recommandation:
    vram = max((g.memoire_go or 0.0 for g in machine.gpus if g.type == "dediee"), default=0.0)
    unifiee = any(g.type == "unifiee" for g in machine.gpus)
    if vram and modele.memoire_go <= vram * 0.95:
        materiel, debit, tient = "gpu", DEBIT_GPU, True
    elif unifiee:
        # macOS laisse environ 70 % de la mémoire unifiée à la carte graphique.
        budget = machine.ram_go * 0.7 - MEMOIRE_ESTRAN_GO
        materiel, debit, tient = "unifiee", DEBIT_APPLE, modele.memoire_go <= budget
    else:
        budget = memoire_disponible_go(machine)
        materiel, debit, tient = "cpu", _debit_processeur(machine), modele.memoire_go <= budget
    vitesse = debit / max(modele.poids_actifs_go, 0.1)
    return Recommandation(modele, materiel, tient, vitesse, _classe(vitesse))


def _raison(reco: Recommandation, machine: Machine) -> str:
    ou = {
        "gpu": "sur la carte graphique",
        "unifiee": "sur la puce Apple",
        "cpu": "sur le processeur",
    }[reco.materiel]
    vitesse = f"environ {reco.vitesse_tps:.0f} tokens par seconde {ou}"
    if not reco.tient:
        if reco.materiel == "cpu":
            dispo = memoire_disponible_go(machine)
            return (
                f"Demande {reco.modele.memoire_go:g} Go de mémoire, il en reste environ "
                f"{dispo:.1f} Go une fois le système et Estran servis."
            )
        return f"Demande {reco.modele.memoire_go:g} Go de mémoire, trop pour cette machine."
    return f"Tient en mémoire ({reco.modele.memoire_go:g} Go), {vitesse}."


def recommander(
    machine: Machine,
    catalogue: list[ModeleLocal],
    installes: set[str] | None = None,
) -> list[Recommandation]:
    """Tout le catalogue évalué, du plus léger au plus capable ; un seul « conseillé »."""
    installes = installes or set()
    evalues = [_evaluer(m, machine) for m in catalogue]
    if not evalues:
        return []
    utilisables = [r for r in evalues if r.tient and r.vitesse_tps >= SEUIL_CORRECT]
    conseille = max(utilisables, key=lambda r: r.modele.qualite, default=None)
    plus_petit = min(evalues, key=lambda r: r.modele.memoire_go)
    if conseille is None:
        # Même une machine très modeste fait tourner le plus petit, lentement.
        conseille = plus_petit
    resultat = []
    for reco in evalues:
        raison = _raison(reco, machine)
        if reco is plus_petit and not reco.tient:
            raison += " C'est le plus petit proposé : il peut tourner, au prix d'échanges disque."
        resultat.append(
            Recommandation(
                modele=reco.modele,
                materiel=reco.materiel,
                tient=reco.tient,
                vitesse_tps=reco.vitesse_tps,
                vitesse=reco.vitesse,
                conseille=reco is conseille,
                plus_petit=reco is plus_petit,
                raison=raison,
                installe=_installe(reco.modele.identifiant, installes),
            )
        )
    return resultat


def _installe(identifiant: str, installes: set[str]) -> bool:
    if identifiant in installes:
        return True
    # Ollama nomme « modele:latest » ce qu'on a demandé sans étiquette.
    return ":" not in identifiant and f"{identifiant}:latest" in installes


# --- registre ------------------------------------------------------------------------------


def nom_registre(identifiant: str) -> str:
    """Nom local du registre : ``qwen3.5:4b-q4_K_M`` → ``local-qwen3.5-4b-q4_k_m``."""
    corps = re.sub(r"[^a-z0-9._-]+", "-", identifiant.lower()).strip("-.")
    return f"local-{corps}"[:64].rstrip("-.")


def entree_registre(modele: ModeleLocal, point_acces: str) -> dict[str, Any]:
    """Entrée de ``modeles.yaml`` pour ce modèle servi par ``point_acces``."""
    capacites = [c for c in modele.capacites if c in {"outils", "vision", "sortie_structuree"}]
    return {
        "nom": nom_registre(modele.identifiant),
        "fournisseur": "compatible-openai",
        "identifiant": modele.identifiant,
        "point_acces": point_acces.strip().rstrip("/"),
        "fenetre": modele.fenetre,
        # Un gros fichier en une réponse dépasse vite 4096 tokens ; le délai reste le garde-fou
        # sur une machine lente, et une réponse coupée est poursuivie (ADR 0076).
        "sortie_max": min(16384, modele.fenetre // 4),
        "prix": {"entree": 0, "sortie": 0, "cache_lu": 0, "cache_ecrit": 0},
        "capacites": capacites,
        "tokenizer": "estimation",
        # Premier chargement en mémoire et génération sur processeur : délais généreux.
        "parametres": {"delai_s": 600},
    }


# --- Ollama --------------------------------------------------------------------------------


def racine_ollama(point_acces: str) -> str:
    """``http://hote:11434/v1`` → ``http://hote:11434`` (API native d'Ollama)."""
    racine = point_acces.strip().rstrip("/")
    return racine[: -len("/v1")] if racine.endswith("/v1") else racine


def aide_installation(systeme: str) -> dict[str, Any]:
    """Comment installer Ollama ici (gratuit), en étapes simples."""
    if systeme == "windows":
        etapes = [
            "Téléchargez l'installateur gratuit d'Ollama pour Windows et lancez-le.",
            "Ollama démarre tout seul et reste dans la zone de notification.",
            "Revenez ici et cliquez sur « Chercher à nouveau ».",
        ]
        lien = "https://ollama.com/download/windows"
    elif systeme == "macos":
        etapes = [
            "Téléchargez Ollama pour macOS, ouvrez le fichier et glissez Ollama dans Applications.",
            "Lancez Ollama une fois : il reste ensuite dans la barre des menus.",
            "Revenez ici et cliquez sur « Chercher à nouveau ».",
        ]
        lien = "https://ollama.com/download/mac"
    else:
        etapes = [
            "Dans un terminal : curl -fsSL https://ollama.com/install.sh | sh",
            "Le service ollama démarre seul (vérifiez avec : systemctl status ollama).",
            "Revenez ici et cliquez sur « Chercher à nouveau ».",
        ]
        if systeme == "raspberrypi":
            etapes.insert(0, "Il faut Raspberry Pi OS en 64 bits (uname -m doit afficher aarch64).")
        lien = "https://ollama.com/download/linux"
    return {"lien": lien, "etapes": etapes}


async def _lister(client: httpx.AsyncClient, nom: str, point_acces: str) -> ServeurDetecte | None:
    try:
        if nom == "Ollama":
            reponse = await client.get(f"{racine_ollama(point_acces)}/api/tags")
            cle, champ = "models", "name"
        else:
            reponse = await client.get(f"{point_acces}/models")
            cle, champ = "data", "id"
    except httpx.HTTPError:
        return None
    if reponse.status_code != 200:
        return None
    try:
        modeles = [str(m[champ]) for m in reponse.json().get(cle, []) if m.get(champ)]
    except (ValueError, AttributeError, TypeError):
        return None
    return ServeurDetecte(nom, point_acces, modeles[:100])


async def detecter_serveurs(
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    supplementaires: tuple[tuple[str, str], ...] = (),
) -> list[ServeurDetecte]:
    """Serveurs de modèles qui répondent sur cette machine (une seconde au plus chacun)."""
    trouves: list[ServeurDetecte] = []
    vus: set[str] = set()
    async with httpx.AsyncClient(timeout=httpx.Timeout(1.0), transport=transport) as client:
        for nom, point_acces in (*SERVEURS_CONNUS, *supplementaires):
            if point_acces in vus:
                continue
            vus.add(point_acces)
            serveur = await _lister(client, nom, point_acces)
            if serveur is not None:
                trouves.append(serveur)
    return trouves


async def telecharger(
    point_acces: str,
    identifiant: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Demande à Ollama de télécharger ``identifiant`` ; rend l'avancement au fil de l'eau.

    Chaque élément : ``{"statut": str, "fait": int | None, "total": int | None}``. Une erreur
    d'Ollama lève ``RuntimeError`` avec son message.
    """
    url = f"{racine_ollama(point_acces)}/api/pull"
    delais = httpx.Timeout(30.0, read=600.0)
    async with (
        httpx.AsyncClient(timeout=delais, transport=transport) as client,
        client.stream("POST", url, json={"model": identifiant, "stream": True}) as reponse,
    ):
        if reponse.status_code != 200:
            await reponse.aread()
            raise RuntimeError(
                f"Ollama a refusé le téléchargement (code {reponse.status_code}) : "
                f"{reponse.text[:200]}"
            )
        async for ligne in reponse.aiter_lines():
            if not ligne.strip():
                continue
            try:
                message = json.loads(ligne)
            except ValueError:
                continue
            if message.get("error"):
                raise RuntimeError(str(message["error"]))
            yield {
                "statut": str(message.get("status", "")),
                "fait": message.get("completed"),
                "total": message.get("total"),
            }

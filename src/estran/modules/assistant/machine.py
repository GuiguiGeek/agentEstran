"""Détection de la machine et profil matériel proposé (EF-INS-05, ADR 0043).

La détection ne lance aucun outil lourd : psutil pour le processeur, la mémoire et le
réseau ; ``nvidia-smi`` s'il est présent pour une carte NVIDIA ; le modèle de puce sur
macOS (mémoire unifiée des puces Apple). Elle rend aussi ce qui ne pourra pas tourner ici,
en clair, pour que le choix des fournisseurs de modèles se fasse en connaissance de cause.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import platform
import shutil
import socket
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psutil

from estran.core.config import ProfilMateriel
from estran.modules.plateforme import detecter_systeme

__all__ = ["Gpu", "Machine", "Proposition", "adresses_reseau", "detecter", "proposer"]

GO = 1024**3
LIBELLES_SYSTEMES = {
    "windows": "Windows",
    "macos": "macOS",
    "linux": "Linux",
    "raspberrypi": "Raspberry Pi OS",
}
LIBELLES_PROFILS = {
    ProfilMateriel.PC: "Ordinateur personnel",
    ProfilMateriel.SERVEUR: "Serveur (VPS ou machine du réseau)",
    ProfilMateriel.RASPBERRYPI: "Raspberry Pi",
}
#: Agents conseillés par profil (décisions validées du 8 décembre).
AGENTS_CONSEILLES = {
    ProfilMateriel.PC: "1 à 3",
    ProfilMateriel.SERVEUR: "3 à 5",
    ProfilMateriel.RASPBERRYPI: "1 ou 2",
}
#: Mémoire vidéo minimale pour un modèle de langage local utile (8 milliards de paramètres
#: quantifiés sur 4 bits, avec un contexte confortable).
VRAM_MODELE_LOCAL_GO = 8.0
RAM_MINIMALE_GO = 2.0


@dataclass(frozen=True)
class Gpu:
    nom: str
    memoire_go: float | None
    #: « dediee » (NVIDIA), « unifiee » (puce Apple : partage la mémoire vive).
    type: str


@dataclass(frozen=True)
class Machine:
    systeme: str
    systeme_libelle: str
    version_systeme: str
    architecture: str
    processeur: str
    coeurs_physiques: int | None
    coeurs_logiques: int | None
    ram_go: float
    gpus: tuple[Gpu, ...]
    adresses: tuple[str, ...]
    ecran: bool
    nom_hote: str

    def en_dict(self) -> dict[str, Any]:
        donnees = asdict(self)
        donnees["gpus"] = [asdict(g) for g in self.gpus]
        donnees["adresses"] = list(self.adresses)
        return donnees


@dataclass(frozen=True)
class Proposition:
    profil: ProfilMateriel
    libelle: str
    agents_conseilles: str
    raisons: list[str] = field(default_factory=list)
    #: Ce qui ne pourra pas tourner localement, et l'alternative.
    limites: list[str] = field(default_factory=list)
    modele_local_possible: bool = False

    def en_dict(self) -> dict[str, Any]:
        return {
            "profil": self.profil.value,
            "libelle": self.libelle,
            "agents_conseilles": self.agents_conseilles,
            "raisons": list(self.raisons),
            "limites": list(self.limites),
            "modele_local_possible": self.modele_local_possible,
        }


def _processeur() -> str:
    nom = ""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        with contextlib.suppress(OSError), cpuinfo.open(encoding="utf-8") as f:
            for ligne in f:
                cle, _, valeur = ligne.partition(":")
                if cle.strip() in {"model name", "Model", "Hardware"} and valeur.strip():
                    nom = valeur.strip()
                    if cle.strip() == "model name":
                        break
    if not nom and detecter_systeme() == "macos":
        nom = _commande(["sysctl", "-n", "machdep.cpu.brand_string"]) or ""
    return nom or platform.processor() or platform.machine() or "inconnu"


def _commande(arguments: list[str], delai: float = 3.0) -> str | None:
    if shutil.which(arguments[0]) is None:
        return None
    try:
        resultat = subprocess.run(
            arguments, capture_output=True, text=True, timeout=delai, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return resultat.stdout.strip() if resultat.returncode == 0 else None


def _gpus(systeme: str, processeur: str, ram_go: float) -> tuple[Gpu, ...]:
    trouves: list[Gpu] = []
    sortie = _commande(
        ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    )
    for ligne in (sortie or "").splitlines():
        nom, _, memoire = ligne.partition(",")
        try:
            go = round(float(memoire.strip()) / 1024, 1)
        except ValueError:
            go = None
        if nom.strip():
            trouves.append(Gpu(nom.strip(), go, "dediee"))
    if systeme == "macos" and platform.machine() == "arm64":
        trouves.append(Gpu(processeur or "Puce Apple", ram_go, "unifiee"))
    return tuple(trouves)


def adresses_reseau() -> tuple[str, ...]:
    """Adresses IP de la machine joignables depuis le réseau local (hors bouclage)."""
    adresses: list[str] = []
    with contextlib.suppress(Exception):
        for liste in psutil.net_if_addrs().values():
            for adresse in liste:
                if adresse.family not in (socket.AF_INET, socket.AF_INET6):
                    continue
                texte = adresse.address.split("%", 1)[0]
                try:
                    ip = ipaddress.ip_address(texte)
                except ValueError:
                    continue
                if ip.is_loopback or ip.is_link_local or ip.is_multicast:
                    continue
                if texte not in adresses:
                    adresses.append(texte)
    # IPv4 d'abord : plus simple à saisir sur un autre appareil.
    return tuple(sorted(adresses, key=lambda a: (":" in a, a)))


def _ecran(systeme: str) -> bool:
    if systeme in {"windows", "macos"}:
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def detecter() -> Machine:
    systeme = detecter_systeme()
    ram_go = round(psutil.virtual_memory().total / GO, 1)
    processeur = _processeur()
    return Machine(
        systeme=systeme,
        systeme_libelle=LIBELLES_SYSTEMES.get(systeme, systeme),
        version_systeme=platform.release(),
        architecture=platform.machine(),
        processeur=processeur,
        coeurs_physiques=psutil.cpu_count(logical=False),
        coeurs_logiques=psutil.cpu_count(logical=True),
        ram_go=ram_go,
        gpus=_gpus(systeme, processeur, ram_go),
        adresses=adresses_reseau(),
        ecran=_ecran(systeme),
        nom_hote=socket.gethostname(),
    )


def proposer(machine: Machine) -> Proposition:
    """Profil conseillé, avec ses raisons et ce qui ne tournera pas localement."""
    raisons: list[str] = []
    limites: list[str] = []
    if machine.systeme == "raspberrypi":
        profil = ProfilMateriel.RASPBERRYPI
        raisons.append("Raspberry Pi détecté.")
    elif machine.systeme == "linux" and not machine.ecran:
        profil = ProfilMateriel.SERVEUR
        raisons.append("Linux sans écran : machine utilisée comme serveur.")
    else:
        profil = ProfilMateriel.PC
        raisons.append(f"{machine.systeme_libelle} avec écran : ordinateur personnel.")

    vram = max((g.memoire_go or 0 for g in machine.gpus if g.type == "dediee"), default=0.0)
    unifiee = any(g.type == "unifiee" for g in machine.gpus)
    modele_local = vram >= VRAM_MODELE_LOCAL_GO or (unifiee and machine.ram_go >= 16)
    if modele_local:
        raisons.append(
            "Carte graphique suffisante pour un modèle de langage local (Ollama, par exemple)."
        )
    else:
        detail = (
            f"carte graphique de {vram:g} Go, il en faut {VRAM_MODELE_LOCAL_GO:g}"
            if vram
            else "pas de carte graphique adaptée détectée"
        )
        limites.append(
            f"Modèle de langage local : seuls de petits modèles tourneront ici, sur le "
            f"processeur ({detail}). L'étape suivante en propose, adaptés à cette machine ; "
            "pour les tâches longues, ajoutez un fournisseur en ligne ou un serveur de modèles "
            "sur une autre machine du réseau."
        )
    if machine.systeme == "macos" and machine.architecture == "x86_64":
        limites.append(
            "Recherche dans les documents (RAG) : le modèle d'embedding local n'existe pas pour "
            "les Mac Intel ; il passe par un serveur d'embedding du réseau."
        )
    elif profil is ProfilMateriel.RASPBERRYPI or machine.ram_go < 4:
        limites.append(
            "Recherche dans les documents (RAG) : l'indexation tourne ici mais lentement ; "
            "commencez par un petit dossier."
        )
    if machine.ram_go < RAM_MINIMALE_GO:
        limites.append(
            f"Mémoire : {machine.ram_go:g} Go, en dessous des {RAM_MINIMALE_GO:g} Go conseillés ; "
            "un seul agent, sans indexation de documents."
        )
    if not machine.adresses:
        limites.append(
            "Réseau : aucune adresse réseau détectée ; les fournisseurs en ligne et Telegram "
            "seront injoignables tant que la machine n'est pas connectée."
        )
    return Proposition(
        profil=profil,
        libelle=LIBELLES_PROFILS[profil],
        agents_conseilles=AGENTS_CONSEILLES[profil],
        raisons=raisons,
        limites=limites,
        modele_local_possible=modele_local,
    )

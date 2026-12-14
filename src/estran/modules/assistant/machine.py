"""Détection de la machine et profil matériel proposé (EF-INS-05, ADR 0043).

La détection ne lance aucun outil lourd : psutil pour le processeur, la mémoire et le
réseau ; ``nvidia-smi`` s'il est présent pour une carte NVIDIA ; le modèle de puce sur
macOS (mémoire unifiée des puces Apple). Elle rend aussi ce qui ne pourra pas tourner ici,
en clair, pour que le choix des fournisseurs de modèles se fasse en connaissance de cause.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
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


_ADAPTATEURS_VIRTUELS = (
    "microsoft",
    "basic display",
    "virtual",
    "vmware",
    "virtualbox",
    "qxl",
    "hyper-v",
    "parsec",
    "citrix",
    "remote",
    "mirror",
)
_MARQUEURS_AMD_DEDIES = ("rx ", "pro ", "vega", "instinct", "firepro", "r9 ", "r7 ")


def _gpus_amd_linux(racine_drm: Path = Path("/sys/class/drm")) -> list[Gpu]:
    trouves: list[Gpu] = []
    sortie = _commande(["rocm-smi", "--showproductname", "--showmeminfo", "vram", "--json"])
    if sortie:
        with contextlib.suppress(ValueError):
            donnees = json.loads(sortie)
            if isinstance(donnees, dict):
                for info in donnees.values():
                    if not isinstance(info, dict):
                        continue
                    nom = next(
                        (
                            str(info[cle]).strip()
                            for cle in (
                                "Card Series",
                                "Card Model",
                                "Card model",
                                "Marketing Name",
                                "Device Name",
                            )
                            if info.get(cle)
                        ),
                        "GPU AMD",
                    )
                    brut_vram = info.get("VRAM Total Memory (B)") or info.get(
                        "vram Total Memory (B)"
                    )
                    go: float | None = None
                    if brut_vram is not None:
                        with contextlib.suppress(TypeError, ValueError):
                            go = round(int(brut_vram) / GO, 1)
                    if go is None or go >= 2.0:
                        trouves.append(Gpu(nom, go, "dediee"))
                if trouves:
                    return trouves
    if not racine_drm.is_dir():
        return trouves
    for fichier in sorted(racine_drm.glob("card*/device/mem_info_vram_total")):
        dossier_dev = fichier.parent
        vendeur_f = dossier_dev / "vendor"
        if vendeur_f.is_file():
            with contextlib.suppress(OSError):
                if vendeur_f.read_text(encoding="utf-8").strip().lower() != "0x1002":
                    continue
        try:
            octets = int(fichier.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if octets < 2 * GO:
            continue
        nom = "GPU AMD"
        produit_f = dossier_dev / "product_name"
        if produit_f.is_file():
            with contextlib.suppress(OSError):
                texte = produit_f.read_text(encoding="utf-8").strip()
                if texte:
                    nom = texte
        trouves.append(Gpu(nom, round(octets / GO, 1), "dediee"))
    return trouves


def _gpus_amd_windows(noms_existants: set[str]) -> list[Gpu]:
    trouves: list[Gpu] = []
    sortie_smi = _commande(["amd-smi", "static", "--vram", "--asic", "--json"])
    if sortie_smi:
        with contextlib.suppress(ValueError):
            donnees = json.loads(sortie_smi)
            entrees = (
                donnees.get("gpu_data", [])
                if isinstance(donnees, dict)
                else donnees
                if isinstance(donnees, list)
                else []
            )
            for info in entrees:
                if not isinstance(info, dict):
                    continue
                asic_brut = info.get("asic")
                asic: dict[str, Any] = asic_brut if isinstance(asic_brut, dict) else {}
                vram_brut = info.get("vram")
                vram: dict[str, Any] = vram_brut if isinstance(vram_brut, dict) else {}
                taille_brut = vram.get("size")
                taille: dict[str, Any] = taille_brut if isinstance(taille_brut, dict) else {}
                nom = str(asic.get("market_name") or info.get("name") or "GPU AMD").strip()
                go: float | None = None
                valeur = taille.get("value")
                unite = str(taille.get("unit") or "MB").upper()
                if isinstance(valeur, (int, float)) and valeur > 0:
                    if unite in {"B", "BYTES"}:
                        go = round(float(valeur) / GO, 1)
                    elif unite in {"GB", "GIB"}:
                        go = round(float(valeur), 1)
                    else:
                        go = round(float(valeur) / 1024, 1)
                if nom.lower() not in noms_existants and (go is None or go >= 2.0):
                    trouves.append(Gpu(nom, go, "dediee"))
            if trouves:
                return trouves

    sortie = _commande(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-CimInstance Win32_VideoController | "
            "Select-Object Name, AdapterRAM, AdapterCompatibility | ConvertTo-Json -Compress",
        ],
        delai=3.0,
    )
    if not sortie:
        return trouves
    with contextlib.suppress(ValueError):
        donnees = json.loads(sortie)
        elements = (
            [donnees]
            if isinstance(donnees, dict)
            else donnees
            if isinstance(donnees, list)
            else []
        )
        for item in elements:
            if not isinstance(item, dict):
                continue
            nom = str(item.get("Name") or "").strip()
            compat = str(item.get("AdapterCompatibility") or "").strip()
            if not nom or nom.lower() in noms_existants:
                continue
            texte = f"{nom} {compat}".lower()
            if any(mot in texte for mot in _ADAPTATEURS_VIRTUELS):
                continue
            if not any(marque in texte for marque in ("amd", "radeon", "ati")):
                continue
            ram = item.get("AdapterRAM")
            go = round(int(ram) / GO, 1) if isinstance(ram, (int, float)) and ram > 0 else None
            if go is not None and go < 2.0:
                continue
            if go is None and "graphics" in nom.lower() and not any(
                m in nom.lower() for m in _MARQUEURS_AMD_DEDIES
            ):
                continue
            trouves.append(Gpu(nom, go, "dediee"))
    return trouves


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
    noms_existants = {g.nom.lower() for g in trouves}
    if systeme in {"linux", "raspberrypi"}:
        for gpu in _gpus_amd_linux():
            if gpu.nom.lower() not in noms_existants:
                trouves.append(gpu)
                noms_existants.add(gpu.nom.lower())
    elif systeme == "windows":
        trouves.extend(_gpus_amd_windows(noms_existants))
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

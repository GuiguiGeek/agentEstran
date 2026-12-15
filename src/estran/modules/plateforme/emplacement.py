"""Emplacement du dossier de données et son déplacement (ADR 0077).

Le dossier de données par défaut (``%LOCALAPPDATA%\\Estran`` sous Windows…) peut être
remplacé par un autre, par exemple ``D:\\Estran`` quand le disque système manque de place.
Le choix est noté dans un **pointeur** : le fichier texte ``emplacement.txt`` du dossier par
défaut, dont la première ligne est le chemin absolu du vrai dossier. Ce n'est ni une
variable d'environnement (le préfixe ``ESTRAN_`` est réservé aux surcharges de
``estran.yaml``), ni une clé de ``estran.yaml`` (la configuration vit elle-même dans le
dossier de données et se déplace avec lui). Un fichier texte d'une ligne s'écrit aussi
depuis l'installateur NSIS.

Le déplacement ne se fait jamais pendant qu'Estran tourne : des bases SQLite ouvertes ne se
copient pas proprement, et Windows refuse de supprimer un fichier ouvert. L'interface note
une **demande** (``deplacement-demande.json`` dans le dossier par défaut) puis arrête le
cœur ; le processus suivant l'exécute avant d'ouvrir quoi que ce soit (``estran bureau
preparer`` pour l'application de bureau, sinon le lancement du superviseur ou de
l'interface). Étapes : verrou du superviseur pris, copie de chaque fichier avec un marqueur
de copie en cours, vérification (tailles, contrôle d'intégrité de chaque base SQLite),
écriture du pointeur, puis suppression de l'ancien dossier. L'ancien dossier ne garde que
``emplacement.txt`` et une note lisible qui dit où sont les données : un service installé
avec l'ancien dossier comme dossier courant suit ce pointeur (``suivre_pointeur``). En cas
d'échec avant le pointeur, la copie partielle est retirée et rien ne change ; le résultat
(``deplacement-dernier.json``) est affiché dans l'interface.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import stat
import string
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

__all__ = [
    "CODE_REDEMARRAGE",
    "NOM_DEMANDE",
    "NOM_NOTE",
    "NOM_POINTEUR",
    "NOM_RESULTAT",
    "Proposition",
    "ResultatDeplacement",
    "Verification",
    "annuler_demande",
    "appliquer_demande",
    "demande_en_attente",
    "demander_deplacement",
    "deplacer",
    "dernier_resultat",
    "ecrire_pointeur",
    "lire_pointeur",
    "meme_dossier",
    "normaliser_cible",
    "ouvrir_dossier",
    "place_libre",
    "propositions",
    "suivre_pointeur",
    "taille_dossier",
    "verifier_cible",
]

NOM_POINTEUR = "emplacement.txt"
NOM_NOTE = "OU-SONT-LES-DONNEES.txt"
NOM_DEMANDE = "deplacement-demande.json"
NOM_RESULTAT = "deplacement-dernier.json"
MARQUEUR_COPIE = ".deplacement-en-cours"
#: Code de sortie du cœur qui demande à l'application de bureau (ou au gestionnaire de
#: service) de le relancer après avoir appliqué une demande de déplacement. 75 = EX_TEMPFAIL.
CODE_REDEMARRAGE = 75
#: Ne valent que pour le processus en cours ou pour le dossier par défaut : jamais copiés.
NON_COPIES = frozenset(
    {
        "bureau.jeton",
        "interface.json",
        "superviseur.lock",
        NOM_POINTEUR,
        NOM_NOTE,
        NOM_DEMANDE,
        NOM_RESULTAT,
        MARQUEUR_COPIE,
    }
)
#: Fichiers qu'un dossier cible peut déjà contenir : ceux d'un ancien emplacement.
TOLERES_DANS_LA_CIBLE = frozenset({NOM_POINTEUR, NOM_NOTE, NOM_RESULTAT, NOM_DEMANDE})
#: Marge de place libre au-delà de la taille des données.
MARGE_OCTETS = 200 * 1024 * 1024
NOM_DOSSIER = "Estran"


def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- Pointeur ----------------------------------------------------------------------------------


def _lire_texte(chemin: Path) -> str:
    brut = chemin.read_bytes()
    if brut.startswith((b"\xff\xfe", b"\xfe\xff")):
        return brut.decode("utf-16")
    try:
        return brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        return brut.decode("latin-1")


def lire_pointeur(dossier: Path) -> Path | None:
    """Chemin noté dans ``<dossier>/emplacement.txt`` ; ``None`` s'il n'y en a pas."""
    chemin = dossier / NOM_POINTEUR
    try:
        texte = _lire_texte(chemin)
    except OSError:
        return None
    for ligne in texte.splitlines():
        ligne = ligne.strip().strip('"')
        if not ligne or ligne.startswith("#"):
            continue
        cible = Path(ligne).expanduser()
        if not (cible.is_absolute() or PureWindowsPath(ligne).is_absolute()):
            return None
        return cible
    return None


def _ecrire_atomique(chemin: Path, contenu: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(chemin.name + ".tmp")
    provisoire.write_text(contenu, encoding="utf-8")
    provisoire.replace(chemin)


def ecrire_pointeur(dossier: Path, cible: Path) -> None:
    """Note dans ``dossier`` que les données sont dans ``cible`` (avec une note lisible)."""
    _ecrire_atomique(dossier / NOM_POINTEUR, f"{cible}\n")
    _ecrire_atomique(
        dossier / NOM_NOTE,
        "Les données d'Estran ont été déplacées. Elles sont maintenant dans :\n\n"
        f"    {cible}\n\n"
        "Ne supprimez pas emplacement.txt : Estran le lit pour retrouver ses données.\n"
        "Pour changer d'emplacement : Paramètres et technique > Emplacement des données.\n",
    )


def retirer_pointeur(dossier: Path) -> None:
    for nom in (NOM_POINTEUR, NOM_NOTE):
        with contextlib.suppress(OSError):
            (dossier / nom).unlink()


def suivre_pointeur(dossier: Path, *, sauts: int = 5) -> Path:
    """Dossier courant d'un ancien emplacement → dossier où sont maintenant les données.

    Un service installé avant un déplacement garde l'ancien dossier comme dossier de travail ;
    les chemins relatifs ``config/*.yaml`` doivent y désigner les nouveaux fichiers.
    """
    for _ in range(sauts):
        if (dossier / "config").is_dir():
            return dossier
        suivant = lire_pointeur(dossier)
        if suivant is None or not suivant.is_dir() or suivant == dossier:
            return dossier
        dossier = suivant
    return dossier


# --- Demande et résultat -----------------------------------------------------------------------


@dataclass
class ResultatDeplacement:
    ok: bool
    source: str
    cible: str
    message: str
    octets: int = 0
    fichiers: int = 0
    duree_s: float = 0.0
    le: str = field(default_factory=_maintenant)
    #: Éléments de l'ancien dossier qui n'ont pas pu être supprimés (à retirer à la main).
    restes: list[str] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


def _lire_json(chemin: Path) -> dict[str, Any] | None:
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def demande_en_attente(defaut: Path) -> dict[str, Any] | None:
    return _lire_json(defaut / NOM_DEMANDE)


def dernier_resultat(defaut: Path) -> dict[str, Any] | None:
    return _lire_json(defaut / NOM_RESULTAT)


def demander_deplacement(defaut: Path, source: Path, cible: Path) -> dict[str, Any]:
    demande = {"source": str(source), "cible": str(cible), "le": _maintenant()}
    _ecrire_atomique(defaut / NOM_DEMANDE, json.dumps(demande, ensure_ascii=False, indent=2))
    return demande


def annuler_demande(defaut: Path) -> bool:
    try:
        (defaut / NOM_DEMANDE).unlink()
    except FileNotFoundError:
        return False
    return True


# --- Vérification de la cible ------------------------------------------------------------------


@dataclass
class Verification:
    cible: str
    erreurs: list[str]
    avertissements: list[str]
    taille_octets: int
    libre_octets: int | None

    @property
    def ok(self) -> bool:
        return not self.erreurs

    def en_dict(self) -> dict[str, Any]:
        return asdict(self) | {"ok": self.ok}


def _fichiers(racine: Path) -> Iterator[Path]:
    """Fichiers à déplacer, chemins relatifs à ``racine``."""
    for dossier, sous, noms in os.walk(racine):
        courant = Path(dossier)
        if courant == racine:
            noms = [n for n in noms if n not in NON_COPIES]
        sous.sort()
        for nom in sorted(noms):
            yield (courant / nom).relative_to(racine)


def taille_dossier(racine: Path) -> tuple[int, int]:
    """(octets, fichiers) de ce qui serait déplacé."""
    octets = fichiers = 0
    for relatif in _fichiers(racine):
        with contextlib.suppress(OSError):
            octets += (racine / relatif).stat().st_size
            fichiers += 1
    return octets, fichiers


def _ancetre_existant(chemin: Path) -> Path | None:
    for parent in (chemin, *chemin.parents):
        if parent.exists():
            return parent
    return None


def place_libre(chemin: Path) -> int | None:
    ancetre = _ancetre_existant(chemin)
    if ancetre is None:
        return None
    try:
        return shutil.disk_usage(ancetre).free
    except OSError:
        return None


def meme_dossier(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _dedans(enfant: Path, parent: Path) -> bool:
    e, p = os.path.normcase(str(enfant)), os.path.normcase(str(parent))
    return e != p and e.startswith(p.rstrip("\\/") + os.sep)


def _sur_le_disque_de(chemin: Path, reference: Path) -> bool:
    """Même lecteur Windows (C:, D:…) ; sans lettre de lecteur, on compare les périphériques."""
    if meme_dossier(chemin, reference):
        return False
    lecteur, autre = PureWindowsPath(str(chemin)).drive, PureWindowsPath(str(reference)).drive
    if lecteur and autre:
        return meme_dossier(Path(lecteur), Path(autre))
    a, b = _ancetre_existant(chemin), _ancetre_existant(reference)
    if a is None or b is None:
        return False
    try:
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        return False


def normaliser_cible(saisie: str) -> Path:
    """Chemin saisi → dossier cible absolu. « D:\\ » ou « D: » donnent « D:\\Estran »."""
    texte = saisie.strip().strip('"')
    if not texte:
        raise ValueError("Indiquez un dossier.")
    if len(texte) == 2 and texte[1] == ":":
        texte += "\\"
    chemin = Path(texte).expanduser()
    if not (chemin.is_absolute() or PureWindowsPath(texte).is_absolute()):
        raise ValueError(f"Le chemin doit être complet, par exemple D:\\Estran (reçu : {texte}).")
    if chemin == Path(chemin.anchor):
        chemin = chemin / NOM_DOSSIER
    return Path(os.path.normpath(chemin))


def verifier_cible(source: Path, cible: Path, defaut: Path) -> Verification:
    erreurs: list[str] = []
    avertissements: list[str] = []
    octets, _ = taille_dossier(source) if source.is_dir() else (0, 0)
    libre = place_libre(cible)
    if meme_dossier(source, cible):
        erreurs.append("Les données sont déjà dans ce dossier.")
    elif _dedans(cible, source):
        erreurs.append("Le nouveau dossier ne peut pas être à l'intérieur de l'actuel.")
    elif _dedans(source, cible):
        erreurs.append("Le nouveau dossier ne peut pas contenir l'actuel.")
    if cible.exists() and not cible.is_dir():
        erreurs.append(f"{cible} existe déjà et n'est pas un dossier.")
    elif cible.is_dir() and not meme_dossier(source, cible):
        presents = [p.name for p in cible.iterdir() if p.name not in TOLERES_DANS_LA_CIBLE]
        if (cible / MARQUEUR_COPIE).exists():
            avertissements.append("Une copie interrompue s'y trouve : elle sera remplacée.")
        elif presents:
            erreurs.append(
                f"Le dossier {cible} n'est pas vide. Choisissez un dossier vide ou qui "
                "n'existe pas encore (il sera créé)."
            )
    ancetre = _ancetre_existant(cible)
    if ancetre is None:
        erreurs.append(f"Le lecteur de {cible} est introuvable.")
    elif not erreurs:
        essai = ancetre / f".estran-essai-{os.getpid()}"
        try:
            essai.write_bytes(b"")
            essai.unlink()
        except OSError:
            erreurs.append(f"Estran ne peut pas écrire dans {ancetre}.")
    if libre is not None and libre < octets + MARGE_OCTETS:
        erreurs.append(
            f"Place insuffisante : {_taille(octets + MARGE_OCTETS)} nécessaires, "
            f"{_taille(libre)} libres."
        )
    if _sur_le_disque_de(cible, defaut):
        avertissements.append("Ce dossier est sur le même disque que l'emplacement par défaut.")
    return Verification(str(cible), erreurs, avertissements, octets, libre)


def _taille(octets: int) -> str:
    valeur = float(octets)
    for unite in ("octets", "Ko", "Mo", "Go"):
        if valeur < 1024 or unite == "Go":
            return f"{valeur:.0f} {unite}" if unite == "octets" else f"{valeur:.1f} {unite}"
        valeur /= 1024
    return f"{valeur:.1f} To"


# --- Déplacement -------------------------------------------------------------------------------


def _forcer_suppression(fonction: Callable[..., Any], chemin: str, _exc: Any) -> None:
    """Fichiers en lecture seule (objets Git sous Windows) : lever l'attribut et réessayer."""
    Path(chemin).chmod(stat.S_IWRITE | stat.S_IREAD)
    fonction(chemin)


def _supprimer(chemin: Path) -> None:
    if chemin.is_dir() and not chemin.is_symlink():
        shutil.rmtree(chemin, onexc=_forcer_suppression)
    else:
        with contextlib.suppress(FileNotFoundError):
            try:
                chemin.unlink()
            except PermissionError:
                chemin.chmod(stat.S_IWRITE | stat.S_IREAD)
                chemin.unlink()


def _vider(dossier: Path, garder: frozenset[str]) -> list[str]:
    """Supprime le contenu de ``dossier`` sauf ``garder`` ; renvoie ce qui a résisté."""
    restes: list[str] = []
    if not dossier.is_dir():
        return restes
    for element in sorted(dossier.iterdir()):
        if element.name in garder:
            continue
        try:
            _supprimer(element)
        except OSError:
            restes.append(str(element))
    return restes


def _base_saine(chemin: Path) -> bool:
    try:
        with contextlib.closing(
            sqlite3.connect(f"{chemin.resolve().as_uri()}?mode=ro", uri=True)
        ) as cnx:
            (resultat,) = cnx.execute("PRAGMA quick_check").fetchone()
    except sqlite3.Error:
        return False
    return str(resultat).lower() == "ok"


def _copier(
    source: Path, cible: Path, progression: Callable[[int, int], None] | None
) -> tuple[int, int]:
    total, _ = taille_dossier(source)
    copies = octets = 0
    for relatif in _fichiers(source):
        depuis, vers = source / relatif, cible / relatif
        vers.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(depuis, vers)
        taille = depuis.stat().st_size
        if vers.stat().st_size != taille:
            raise OSError(f"Copie incomplète de {relatif}.")
        octets += taille
        copies += 1
        if progression is not None:
            progression(octets, total)
    for relatif in _fichiers(source):
        if relatif.suffix == ".db" and not _base_saine(cible / relatif):
            raise OSError(f"La copie de la base {relatif} est illisible.")
    return octets, copies


def deplacer(
    source: Path,
    cible: Path,
    defaut: Path,
    *,
    progression: Callable[[int, int], None] | None = None,
) -> ResultatDeplacement:
    """Déplace tout le dossier de données de ``source`` vers ``cible`` (Estran arrêté).

    Le pointeur n'est écrit qu'après une copie vérifiée ; l'ancien dossier n'est vidé
    qu'ensuite. Un échec avant le pointeur retire la copie partielle et ne change rien.
    """
    from estran.modules.superviseur.verrou import VerrouOccupe, VerrouSuperviseur

    debut = time.monotonic()
    source, cible = Path(source), Path(cible)

    def echec(message: str) -> ResultatDeplacement:
        return ResultatDeplacement(False, str(source), str(cible), message)

    if not source.is_dir():
        return echec(f"Dossier de données introuvable : {source}.")
    verification = verifier_cible(source, cible, defaut)
    if not verification.ok:
        return echec(" ".join(verification.erreurs))
    verrou = VerrouSuperviseur(source / "superviseur.lock")
    try:
        verrou.acquerir()
    except VerrouOccupe:
        return echec("Estran tourne encore : arrêtez-le avant de déplacer ses données.")
    try:
        cree = not cible.exists()
        try:
            if (cible / MARQUEUR_COPIE).exists():
                _vider(cible, TOLERES_DANS_LA_CIBLE)
            cible.mkdir(parents=True, exist_ok=True)
            (cible / MARQUEUR_COPIE).write_text(str(source), encoding="utf-8")
            octets, fichiers = _copier(source, cible, progression)
        except OSError as exc:
            _vider(cible, TOLERES_DANS_LA_CIBLE)
            if cree:
                with contextlib.suppress(OSError):
                    cible.rmdir()
            return echec(f"Copie interrompue, rien n'a changé : {exc}")
        # La copie est complète et vérifiée : le pointeur la rend effective.
        if meme_dossier(cible, defaut):
            retirer_pointeur(defaut)
        else:
            ecrire_pointeur(defaut, cible)
        retirer_pointeur(cible)
        (cible / MARQUEUR_COPIE).unlink(missing_ok=True)
    finally:
        verrou.liberer()
    # L'ancien dossier ne garde que le pointeur (et la note) vers le nouveau.
    restes = _vider(source, frozenset({NOM_POINTEUR, NOM_NOTE, NOM_RESULTAT}))
    if not meme_dossier(source, defaut):
        ecrire_pointeur(source, cible)
    message = f"Données déplacées vers {cible}."
    if restes:
        message += f" {len(restes)} élément(s) de l'ancien dossier restent à supprimer à la main."
    return ResultatDeplacement(
        True, str(source), str(cible), message, octets, fichiers,
        round(time.monotonic() - debut, 1), restes=restes,
    )  # fmt: skip


def appliquer_demande(defaut: Path, actuel: Path) -> ResultatDeplacement | None:
    """Exécute la demande en attente, s'il y en a une ; note le résultat. Sans effet sinon.

    La demande est retirée avant de commencer : un échec ne se répète pas à chaque lancement.
    """
    demande = demande_en_attente(defaut)
    if demande is None:
        return None
    annuler_demande(defaut)
    cible = Path(str(demande.get("cible", "")))
    source = Path(str(demande.get("source") or actuel))
    if not meme_dossier(source, actuel):
        resultat = ResultatDeplacement(
            False, str(source), str(cible),
            f"Demande ignorée : les données ne sont plus dans {source} mais dans {actuel}.",
        )  # fmt: skip
    else:
        try:
            resultat = deplacer(source, cible, defaut)
        except Exception as exc:  # disque retiré en cours de route… : jamais bloquer le lancement
            resultat = ResultatDeplacement(False, str(source), str(cible), f"Échec : {exc}")
    with contextlib.suppress(OSError):
        _ecrire_atomique(
            defaut / NOM_RESULTAT, json.dumps(resultat.en_dict(), ensure_ascii=False, indent=2)
        )
    return resultat


# --- Propositions et ouverture -----------------------------------------------------------------


@dataclass
class Proposition:
    chemin: str
    libelle: str
    libre_octets: int


def _lecteurs_windows() -> list[Path]:
    if hasattr(os, "listdrives"):
        with contextlib.suppress(OSError):
            return [Path(d) for d in os.listdrives()]
    lecteurs = (Path(f"{lettre}:\\") for lettre in string.ascii_uppercase)
    return [lecteur for lecteur in lecteurs if lecteur.exists()]


def propositions(systeme: str, actuel: Path, defaut: Path, besoin: int) -> list[Proposition]:
    """Emplacements suggérés : un dossier « Estran » sur chaque autre disque assez grand."""
    candidats: list[tuple[Path, str]] = []
    if systeme == "windows":
        for lecteur in _lecteurs_windows():
            candidats.append((lecteur / NOM_DOSSIER, f"Disque {str(lecteur).rstrip(chr(92))}"))
    else:
        for base in (Path("/mnt"), Path("/media"), Path("/Volumes")):
            with contextlib.suppress(OSError):
                for monte in sorted(p for p in base.iterdir() if p.is_dir()):
                    candidats.append((monte / NOM_DOSSIER.lower(), monte.name))
    if not meme_dossier(actuel, defaut):
        candidats.insert(0, (defaut, "Emplacement par défaut"))
    vus: set[str] = set()
    resultat = []
    for chemin, libelle in candidats:
        cle = os.path.normcase(str(chemin))
        if cle in vus or meme_dossier(chemin, actuel) or _dedans(chemin, actuel):
            continue
        vus.add(cle)
        libre = place_libre(chemin)
        if libre is None or libre < besoin + MARGE_OCTETS:
            continue
        if not meme_dossier(chemin, defaut) and _sur_le_disque_de(chemin, actuel):
            continue  # même disque que l'actuel : ne libère aucune place
        resultat.append(Proposition(str(chemin), libelle, libre))
    return resultat


def ouvrir_dossier(chemin: Path, systeme: str) -> None:
    """Ouvre le dossier dans l'explorateur de fichiers de la machine."""
    if not chemin.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {chemin}")
    if systeme == "windows" and sys.platform.startswith("win"):
        os.startfile(chemin)  # type: ignore[attr-defined]
        return
    commande = ["open", str(chemin)] if systeme == "macos" else ["xdg-open", str(chemin)]
    subprocess.Popen(
        commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def ouvrir_fichier(chemin: Path, systeme: str) -> None:
    """Ouvre le fichier avec l'application associée à son type sur la machine (ADR 0084)."""
    if not chemin.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {chemin}")
    if systeme == "windows" and sys.platform.startswith("win"):
        os.startfile(chemin)  # type: ignore[attr-defined]
        return
    commande = ["open", str(chemin)] if systeme == "macos" else ["xdg-open", str(chemin)]
    subprocess.Popen(
        commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def montrer_fichier(chemin: Path, systeme: str) -> None:
    """Ouvre l'explorateur sur le dossier du fichier, le fichier sélectionné quand le système
    le permet (Windows, macOS) ; ailleurs, le dossier seul (ADR 0084)."""
    if not chemin.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {chemin}")
    if systeme == "windows" and sys.platform.startswith("win"):
        commande = ["explorer", f"/select,{chemin}"]
    elif systeme == "macos":
        commande = ["open", "-R", str(chemin)]
    else:
        ouvrir_dossier(chemin.parent, systeme)
        return
    subprocess.Popen(
        commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

"""Outils de fichiers : lire, écrire, lister, chercher, supprimer (EF-OUT-03).

Ils ne voient que le dossier de travail de l'agent pour le projet de la carte et les dossiers
autorisés de ``outils.yaml`` ; l'écriture n'est permise que dans le dossier de travail et les
dossiers marqués ``ecriture: true`` (ET-SBX-03). Le contenu lu est balisé comme donnée.
"""

from __future__ import annotations

import asyncio
import fnmatch
import os
import re
from pathlib import Path
from typing import Any, ClassVar

from estran.core.outils import baliser
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import CategorieAction
from estran.modules.outils.base import OutilBase

__all__ = [
    "ChercherFichiers",
    "EcrireFichier",
    "LireFichier",
    "ListerDossier",
    "SupprimerFichier",
]

C = CategorieAction
TAILLE_LECTURE_MAX = 4 * 1024 * 1024
TAILLE_ECRITURE_MAX = 8 * 1024 * 1024
FICHIERS_PARCOURUS_MAX = 20_000
_DOSSIERS_IGNORES = {".git", "node_modules", "__pycache__", ".venv", ".mypy_cache", ".ruff_cache"}

_AIDE_CHEMIN = (
    "Chemin relatif au dossier de travail du projet, ou « <dossier>/… » pour un dossier "
    "autorisé (lister_dossier sans chemin les montre)."
)


class _Rejouable:
    """Outil sans effet : après une panne, on peut simplement le relancer (ET-BCL-01)."""

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        raise NotImplementedError

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        return str(await self.executer(parametres, contexte))


class LireFichier(_Rejouable, OutilBase):
    NOM = "lire_fichier"
    DESCRIPTION = (
        "Lit un fichier texte (ou une plage de lignes). Les lignes sont numérotées. " + _AIDE_CHEMIN
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "chemin": {"type": "string"},
            "premiere_ligne": {"type": "integer", "minimum": 1, "default": 1},
            "nombre_lignes": {"type": "integer", "minimum": 1, "default": 400},
        },
        "required": ["chemin"],
    }
    CATEGORIES = (C.LECTURE,)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        espace = self.r.espace(contexte.get("projet"))
        chemin = espace.resoudre(self.texte(parametres, "chemin"))
        premiere = self.entier(parametres, "premiere_ligne", 1, 1, 10**9)
        nombre = self.entier(parametres, "nombre_lignes", 400, 1, 5000)
        if not chemin.is_file():
            raise ErreurPermanente(f"Fichier introuvable : {espace.afficher(chemin)}.")
        if chemin.stat().st_size > TAILLE_LECTURE_MAX * 4:
            raise ErreurPermanente("Fichier trop volumineux : lire une plage plus courte.")
        brut = await asyncio.to_thread(chemin.read_bytes)
        if b"\x00" in brut[:8192]:
            raise ErreurPermanente("Fichier binaire : utiliser executer_code pour l'analyser.")
        lignes = brut.decode("utf-8", errors="replace").splitlines()
        extrait = lignes[premiere - 1 : premiere - 1 + nombre]
        largeur = len(str(premiere + len(extrait)))
        corps = "\n".join(f"{premiere + i:>{largeur}}  {ligne}" for i, ligne in enumerate(extrait))
        fin = premiere - 1 + len(extrait)
        return baliser(
            "fichier", corps, chemin=espace.afficher(chemin),
            lignes=f"{premiere}-{fin} sur {len(lignes)}",
        )  # fmt: skip


class EcrireFichier(OutilBase):
    NOM = "ecrire_fichier"
    DESCRIPTION = (
        "Écrit un fichier texte (crée les dossiers manquants), en remplaçant son contenu ou "
        "en l'ajoutant à la fin. Un gros fichier s'écrit en plusieurs appels : le premier en "
        "mode « remplacer », chaque suite en mode « ajouter » (sinon le début est effacé). "
        "Seulement dans le dossier de travail et les dossiers autorisés en écriture. "
        + _AIDE_CHEMIN
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "chemin": {"type": "string"},
            "contenu": {"type": "string"},
            "mode": {"type": "string", "enum": ["remplacer", "ajouter"], "default": "remplacer"},
        },
        "required": ["chemin", "contenu"],
    }
    CATEGORIES = (C.ECRITURE,)
    CONSEQUENCES = "Écrase le fichier s'il existe (mode remplacer)."

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        espace = self.r.espace(contexte.get("projet"))
        chemin = espace.resoudre(self.texte(parametres, "chemin"), ecriture=True)
        contenu = self.texte(parametres, "contenu", requis=False)
        if len(contenu.encode()) > TAILLE_ECRITURE_MAX:
            raise ErreurPermanente("Contenu trop volumineux (8 Mo au plus).")
        if chemin.is_dir():
            raise ErreurPermanente(f"« {espace.afficher(chemin)} » est un dossier.")
        ajouter = parametres.get("mode") == "ajouter"

        def ecrire() -> None:
            chemin.parent.mkdir(parents=True, exist_ok=True)
            with chemin.open("a" if ajouter else "w", encoding="utf-8", newline="") as f:
                f.write(contenu)

        await asyncio.to_thread(ecrire)
        action = "complété" if ajouter else "écrit"
        return f"Fichier {action} : {espace.afficher(chemin)} ({len(contenu)} caractères)."

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        """Après une panne : en mode remplacer, le fichier a-t-il déjà ce contenu ?"""
        if parametres.get("mode") == "ajouter":
            return None
        espace = self.r.espace(contexte.get("projet"))
        chemin = espace.resoudre(self.texte(parametres, "chemin"), ecriture=True)
        try:
            actuel = chemin.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if actuel == parametres.get("contenu"):
            return f"Fichier écrit : {espace.afficher(chemin)} (déjà à jour)."
        return None


class SupprimerFichier(OutilBase):
    NOM = "supprimer_fichier"
    DESCRIPTION = "Supprime un fichier (pas un dossier) dans un dossier autorisé en écriture."
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"chemin": {"type": "string"}},
        "required": ["chemin"],
    }
    CATEGORIES = (C.SUPPRESSION,)
    CONSEQUENCES = "Le fichier est supprimé définitivement (pas de corbeille)."

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        espace = self.r.espace(contexte.get("projet"))
        chemin = espace.resoudre(self.texte(parametres, "chemin"), ecriture=True)
        if not chemin.is_file():
            raise ErreurPermanente(f"Fichier introuvable : {espace.afficher(chemin)}.")
        await asyncio.to_thread(chemin.unlink)
        return f"Fichier supprimé : {espace.afficher(chemin)}."

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        espace = self.r.espace(contexte.get("projet"))
        chemin = espace.resoudre(self.texte(parametres, "chemin"), ecriture=True)
        return None if chemin.exists() else f"Fichier supprimé : {espace.afficher(chemin)}."


def _parcourir(racine: Path, profondeur: int) -> list[Path]:
    trouves: list[Path] = []
    base = len(racine.parts)
    for dossier, sous, fichiers in os.walk(racine, followlinks=False):
        courant = Path(dossier)
        sous[:] = sorted(d for d in sous if d not in _DOSSIERS_IGNORES)
        if len(courant.parts) - base >= profondeur:
            sous[:] = []
        trouves += [courant / d for d in sous]
        trouves += [courant / f for f in sorted(fichiers)]
        if len(trouves) > FICHIERS_PARCOURUS_MAX:
            break
    return trouves


class ListerDossier(_Rejouable, OutilBase):
    NOM = "lister_dossier"
    DESCRIPTION = (
        "Liste un dossier (taille des fichiers, « / » après un dossier). Sans chemin : les "
        "dossiers accessibles et leurs droits. " + _AIDE_CHEMIN
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "chemin": {"type": "string"},
            "profondeur": {"type": "integer", "minimum": 1, "maximum": 5, "default": 1},
        },
    }
    CATEGORIES = (C.LECTURE,)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        espace = self.r.espace(contexte.get("projet"))
        demande = self.texte(parametres, "chemin", requis=False)
        if not demande:
            return "Dossiers accessibles :\n" + "\n".join(
                f"- {r.nom} ({'lecture et écriture' if r.ecriture else 'lecture seule'})"
                + (" : dossier de travail, chemin par défaut" if r.nom == "travail" else "")
                for r in espace.racines
            )
        chemin = espace.resoudre(demande)
        if not chemin.is_dir():
            raise ErreurPermanente(f"Dossier introuvable : {espace.afficher(chemin)}.")
        profondeur = self.entier(parametres, "profondeur", 1, 1, 5)
        elements = await asyncio.to_thread(_parcourir, chemin, profondeur)
        lignes = []
        for element in elements[:2000]:
            relatif = element.relative_to(chemin).as_posix()
            if element.is_dir():
                lignes.append(relatif + "/")
            else:
                try:
                    lignes.append(f"{relatif}  ({element.stat().st_size} o)")
                except OSError:
                    lignes.append(relatif)
        if len(elements) > 2000:
            lignes.append(f"[… {len(elements) - 2000} éléments de plus]")
        return baliser("dossier", "\n".join(lignes) or "(vide)", chemin=espace.afficher(chemin))


class ChercherFichiers(_Rejouable, OutilBase):
    NOM = "chercher_fichiers"
    DESCRIPTION = (
        "Cherche des fichiers par nom (motif glob, par ex. *.py) et, si « texte » est donné, "
        "les lignes qui contiennent ce texte ou cette expression régulière."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "motif": {"type": "string", "default": "*"},
            "texte": {"type": "string", "description": "Expression régulière (Python)."},
            "chemin": {"type": "string", "description": "Dossier de départ."},
            "resultats_max": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
        },
    }
    CATEGORIES = (C.LECTURE,)

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        espace = self.r.espace(contexte.get("projet"))
        depart = espace.resoudre(self.texte(parametres, "chemin", requis=False) or ".")
        motif = self.texte(parametres, "motif", requis=False) or "*"
        texte = self.texte(parametres, "texte", requis=False)
        maximum = self.entier(parametres, "resultats_max", 100, 1, 500)
        try:
            expression = re.compile(texte) if texte else None
        except re.error as exc:
            raise ErreurPermanente(f"Expression régulière invalide : {exc}.") from None

        def chercher() -> list[str]:
            trouves: list[str] = []
            for element in _parcourir(depart, 50):
                if not element.is_file() or not fnmatch.fnmatch(element.name, motif):
                    continue
                affiche = espace.afficher(element)
                if expression is None:
                    trouves.append(affiche)
                else:
                    try:
                        if element.stat().st_size > TAILLE_LECTURE_MAX:
                            continue
                        with element.open(encoding="utf-8", errors="replace") as f:
                            for numero, ligne in enumerate(f, 1):
                                if expression.search(ligne):
                                    trouves.append(f"{affiche}:{numero}: {ligne.rstrip()[:300]}")
                                    if len(trouves) >= maximum:
                                        break
                    except OSError:
                        continue
                if len(trouves) >= maximum:
                    break
            return trouves

        trouves = await asyncio.to_thread(chercher)
        corps = "\n".join(trouves) if trouves else "Aucun résultat."
        return baliser("recherche_fichiers", corps, chemin=espace.afficher(depart))

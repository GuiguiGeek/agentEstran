"""Magasin d'objets adressé par contenu (ET-DON-03).

Résultats d'outils, tours bruts et assets sont rangés sous leur empreinte SHA-256 :
``objets/sha256/ab/cdef…``. Un même contenu n'est stocké qu'une fois, un objet n'est jamais
modifié, et son nom suffit à vérifier qu'il est intact. Les bases ne gardent que l'empreinte.

L'écriture passe par un fichier temporaire du même dossier puis un renommage atomique : un
crash ne laisse jamais d'objet tronqué sous un nom valide.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

ALGORITHME = "sha256"
TAILLE_BLOC = 1 << 20
MOTIF_EMPREINTE = re.compile(r"[0-9a-f]{64}")


class ObjetIntrouvable(FileNotFoundError):
    """Aucun objet ne porte cette empreinte."""


class ObjetCorrompu(OSError):
    """Le contenu d'un objet ne correspond plus à son empreinte."""


def empreinte(donnees: bytes) -> str:
    return hashlib.sha256(donnees).hexdigest()


def _verifier_empreinte(valeur: str) -> str:
    if not MOTIF_EMPREINTE.fullmatch(valeur):
        raise ValueError(f"Empreinte SHA-256 invalide : {valeur!r}")
    return valeur


class MagasinObjets:
    """Magasin d'objets immuables sous ``racine`` (par défaut ``<données>/objets``)."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self._dossier = racine / ALGORITHME

    def chemin(self, empreinte_hex: str) -> Path:
        e = _verifier_empreinte(empreinte_hex)
        return self._dossier / e[:2] / e[2:]

    def existe(self, empreinte_hex: str) -> bool:
        return self.chemin(empreinte_hex).is_file()

    def deposer(self, donnees: bytes) -> str:
        """Range ``donnees`` et renvoie son empreinte. Sans effet si l'objet existe déjà."""
        e = empreinte(donnees)
        if not self.existe(e):
            self._ecrire_atomique(e, [donnees])
        return e

    def deposer_flux(self, flux: BinaryIO) -> str:
        """Range un contenu lu par blocs (gros fichiers), sans tout charger en mémoire."""
        self._dossier.mkdir(parents=True, exist_ok=True)
        calcul = hashlib.sha256()
        descripteur, nom = tempfile.mkstemp(dir=self._dossier, prefix=".depot-")
        temporaire = Path(nom)
        try:
            with os.fdopen(descripteur, "wb") as sortie:
                while bloc := flux.read(TAILLE_BLOC):
                    calcul.update(bloc)
                    sortie.write(bloc)
                sortie.flush()
                os.fsync(sortie.fileno())
            e = calcul.hexdigest()
            cible = self.chemin(e)
            if cible.is_file():
                return e
            cible.parent.mkdir(parents=True, exist_ok=True)
            temporaire.replace(cible)
            return e
        finally:
            temporaire.unlink(missing_ok=True)

    def deposer_fichier(self, chemin: Path) -> str:
        with chemin.open("rb") as flux:
            return self.deposer_flux(flux)

    def lire(self, empreinte_hex: str, *, verifier: bool = False) -> bytes:
        cible = self.chemin(empreinte_hex)
        try:
            donnees = cible.read_bytes()
        except FileNotFoundError:
            raise ObjetIntrouvable(empreinte_hex) from None
        if verifier and empreinte(donnees) != empreinte_hex:
            raise ObjetCorrompu(f"Objet {empreinte_hex} corrompu : {cible}")
        return donnees

    def ouvrir(self, empreinte_hex: str) -> BinaryIO:
        try:
            return self.chemin(empreinte_hex).open("rb")
        except FileNotFoundError:
            raise ObjetIntrouvable(empreinte_hex) from None

    def lister(self) -> Iterator[str]:
        """Empreintes présentes, dans l'ordre lexicographique (export déterministe)."""
        if not self._dossier.is_dir():
            return
        for sous_dossier in sorted(p for p in self._dossier.iterdir() if p.is_dir()):
            for fichier in sorted(sous_dossier.iterdir()):
                nom = sous_dossier.name + fichier.name
                if MOTIF_EMPREINTE.fullmatch(nom):
                    yield nom

    def verifier(self, empreinte_hex: str) -> bool:
        calcul = hashlib.sha256()
        with self.ouvrir(empreinte_hex) as flux:
            while bloc := flux.read(TAILLE_BLOC):
                calcul.update(bloc)
        return calcul.hexdigest() == empreinte_hex

    def _ecrire_atomique(self, empreinte_hex: str, morceaux: list[bytes]) -> None:
        cible = self.chemin(empreinte_hex)
        cible.parent.mkdir(parents=True, exist_ok=True)
        descripteur, nom = tempfile.mkstemp(dir=cible.parent, prefix=".depot-")
        temporaire = Path(nom)
        try:
            with os.fdopen(descripteur, "wb") as sortie:
                for morceau in morceaux:
                    sortie.write(morceau)
                sortie.flush()
                os.fsync(sortie.fileno())
            temporaire.replace(cible)
        finally:
            temporaire.unlink(missing_ok=True)

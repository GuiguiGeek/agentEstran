"""Connecteurs RAG : dossier local et dépôt Git (étape 3.1, EF-RAG-01, contrat ``Connecteur``).

Un connecteur ne fait que lire : il liste les documents pris en charge, lit leur contenu et
signale les changements depuis son dernier passage. L'état (empreinte de chaque document ;
dernier commit pour un dépôt) est exposé pour que le pipeline d'indexation le conserve entre
deux redémarrages.

La détection des changements d'un dossier se fait par comparaison d'empreintes, sans service
de surveillance : c'est portable (Windows, macOS, Linux, Pi), robuste aux redémarrages, et un
passage périodique suffit pour un RAG. Un fichier dont la taille et la date n'ont pas changé
n'est pas relu.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import os
import subprocess
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import ClassVar

from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.modules.rag.decoupage import type_document_pour
from estran.modules.rag.extraction import TAILLE_MAX_BUREAUTIQUE, TAILLE_MAX_OCTETS

CREE = "cree"
MODIFIE = "modifie"
SUPPRIME = "supprime"

#: Dossiers jamais indexés : dépendances, caches, environnements et métadonnées d'outils.
DOSSIERS_EXCLUS = frozenset(
    {
        ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox",
        ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", "target", ".idea",
        ".vscode", ".next", ".cache",
    }
)  # fmt: skip


def _chemin_sur(racine: Path, chemin: str) -> Path:
    """Chemin absolu de ``chemin`` sous ``racine`` ; refuse toute sortie de la racine."""
    cible = (racine / chemin).resolve()
    if not cible.is_relative_to(racine.resolve()):
        raise ErreurPermanente(f"Chemin hors de la source : {chemin!r}")
    return cible


def _taille_admise(chemin: str, taille: int, taille_max: int) -> bool:
    type_document = type_document_pour(chemin)
    limite = taille_max
    if type_document in {"pdf", "docx", "pptx", "xlsx", "odt", "odp", "ods"}:
        limite = max(taille_max, TAILLE_MAX_BUREAUTIQUE)
    return taille <= limite


def _accepte(chemin: str, exclure: Iterable[str]) -> bool:
    parties = PurePosixPath(chemin).parts
    if any(p in DOSSIERS_EXCLUS for p in parties[:-1]):
        return False
    if any(fnmatch.fnmatch(chemin, motif) for motif in exclure):
        return False
    return type_document_pour(chemin) is not None


@dataclass
class ConnecteurDossier:
    """Dossier local (EF-RAG-01). ``etat`` associe chaque chemin à l'empreinte de son contenu."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Connecteur": "0.1.0"}

    racine: Path
    exclure: tuple[str, ...] = ()
    taille_max: int = TAILLE_MAX_OCTETS
    etat: dict[str, str] = field(default_factory=dict)
    _signatures: dict[str, tuple[int, int]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self.racine = Path(self.racine).expanduser()
        if not self.racine.is_dir():
            raise ErreurConfiguration(f"Dossier source introuvable : {self.racine}")

    def _parcourir(self) -> list[tuple[str, os.stat_result]]:
        trouves: list[tuple[str, os.stat_result]] = []
        for dossier, sous_dossiers, fichiers in os.walk(self.racine):
            sous_dossiers[:] = sorted(d for d in sous_dossiers if d not in DOSSIERS_EXCLUS)
            for nom in sorted(fichiers):
                absolu = Path(dossier) / nom
                relatif = absolu.relative_to(self.racine).as_posix()
                if not _accepte(relatif, self.exclure) or absolu.is_symlink():
                    continue
                stat = absolu.stat()
                if _taille_admise(relatif, stat.st_size, self.taille_max):
                    trouves.append((relatif, stat))
        return trouves

    async def lister(self) -> AsyncIterator[str]:
        for chemin, _ in await asyncio.to_thread(self._parcourir):
            yield chemin

    async def lire(self, chemin: str) -> bytes:
        return await asyncio.to_thread(_chemin_sur(self.racine, chemin).read_bytes)

    def _changements(self) -> list[tuple[str, str]]:
        presents = self._parcourir()
        vus: set[str] = set()
        changements: list[tuple[str, str]] = []
        for chemin, stat in presents:
            vus.add(chemin)
            signature = (stat.st_size, stat.st_mtime_ns)
            if chemin in self.etat and self._signatures.get(chemin) == signature:
                continue
            contenu = (self.racine / chemin).read_bytes()
            nouvelle = hashlib.sha256(contenu).hexdigest()
            self._signatures[chemin] = signature
            ancienne = self.etat.get(chemin)
            if ancienne != nouvelle:
                changements.append((chemin, CREE if ancienne is None else MODIFIE))
                self.etat[chemin] = nouvelle
        for chemin in sorted(set(self.etat) - vus):
            changements.append((chemin, SUPPRIME))
            del self.etat[chemin]
            self._signatures.pop(chemin, None)
        return changements

    async def detecter_changements(self) -> AsyncIterator[tuple[str, str]]:
        for changement in await asyncio.to_thread(self._changements):
            yield changement


def _git(*arguments: str, dossier: Path | None = None) -> str:
    environnement = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        resultat = subprocess.run(
            ["git", "-c", "core.autocrlf=false", *arguments],
            cwd=dossier,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            env=environnement,
            timeout=600,
        )
    except FileNotFoundError as erreur:
        raise ErreurConfiguration(
            "Git est introuvable : installez-le pour indexer un dépôt."
        ) from erreur
    except subprocess.CalledProcessError as erreur:
        raise ErreurPermanente(f"git {arguments[0]} a échoué : {erreur.stderr.strip()}") from erreur
    return resultat.stdout


@dataclass
class ConnecteurDepotGit:
    """Dépôt Git distant ou local, cloné en lecture seule dans ``copie`` (EF-RAG-01).

    Les changements sont ceux de ``git diff`` entre le dernier commit indexé (``dernier_commit``)
    et la tête de ``branche`` après ``git fetch`` ; au premier passage, tout est « créé ».
    """

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Connecteur": "0.1.0"}

    url: str
    copie: Path
    branche: str | None = None
    exclure: tuple[str, ...] = ()
    taille_max: int = TAILLE_MAX_OCTETS
    dernier_commit: str | None = None

    def _synchroniser(self) -> str:
        """Clone ou met à jour la copie locale ; renvoie le commit de tête."""
        if not (self.copie / ".git").is_dir():
            self.copie.parent.mkdir(parents=True, exist_ok=True)
            options = ["--branch", self.branche] if self.branche else []
            _git("clone", "--quiet", "--no-recurse-submodules", *options, self.url, str(self.copie))
        else:
            reference = self.branche or "HEAD"
            _git("fetch", "--quiet", "origin", reference, dossier=self.copie)
            _git("reset", "--quiet", "--hard", "FETCH_HEAD", dossier=self.copie)
        return _git("rev-parse", "HEAD", dossier=self.copie).strip()

    def _fichiers(self) -> list[str]:
        sortie = _git("ls-files", "-z", dossier=self.copie)
        retenus = []
        for chemin in sorted(c for c in sortie.split("\0") if c):
            absolu = self.copie / chemin
            if (
                _accepte(chemin, self.exclure)
                and absolu.is_file()
                and not absolu.is_symlink()
                and _taille_admise(chemin, absolu.stat().st_size, self.taille_max)
            ):
                retenus.append(chemin)
        return retenus

    async def lister(self) -> AsyncIterator[str]:
        for chemin in await asyncio.to_thread(self._fichiers):
            yield chemin

    async def lire(self, chemin: str) -> bytes:
        return await asyncio.to_thread(_chemin_sur(self.copie, chemin).read_bytes)

    def _changements(self) -> list[tuple[str, str]]:
        tete = self._synchroniser()
        ancien = self.dernier_commit
        if ancien == tete:
            return []
        if ancien is None:
            changements = [(c, CREE) for c in self._fichiers()]
        else:
            try:
                sortie = _git("diff", "--name-status", "--no-renames", "-z", ancien, tete,
                              dossier=self.copie)  # fmt: skip
            except ErreurPermanente:
                # Historique réécrit ou commit disparu : on repart de zéro.
                self.dernier_commit = None
                return self._changements()
            elements = [e for e in sortie.split("\0") if e]
            natures = {"A": CREE, "M": MODIFIE, "T": MODIFIE, "D": SUPPRIME}
            retenus = set(self._fichiers())
            changements = []
            for statut, chemin in zip(elements[::2], elements[1::2], strict=False):
                nature = natures.get(statut[0])
                supprime_suivi = nature == SUPPRIME and _accepte(chemin, self.exclure)
                if nature and (supprime_suivi or chemin in retenus):
                    changements.append((chemin, nature))
        self.dernier_commit = tete
        return changements

    async def detecter_changements(self) -> AsyncIterator[tuple[str, str]]:
        for changement in await asyncio.to_thread(self._changements):
            yield changement

"""Dépôt d'état Git, manipulé par dulwich sans exiger Git chez l'utilisateur (ET-VER-02).

Le dépôt est réglé pour ne dépendre d'aucune configuration de la machine : pas de signature
de commit ni d'étiquette (une signature SSH ou GPG configurée globalement ferait échouer les
points de sauvegarde), pas de conversion de fins de ligne (l'export doit rester identique
octet pour octet sous Windows), pas de crochets.

Gros fichiers (ET-VER-03) : ``assets/`` et ``archive/`` passent par Git LFS. Estran écrit
lui-même les pointeurs LFS dans l'arbre et range le contenu dans ``.git/lfs/objects`` (même
disposition que ``git lfs``), sans filtre ni binaire externe. L'envoi vers un serveur LFS
viendra avec la synchronisation GitHub (EF-VER-07).
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from dulwich import porcelain
from dulwich.diff_tree import tree_changes
from dulwich.lfs import LFSPointer, LFSStore
from dulwich.object_store import tree_lookup_path
from dulwich.objects import S_ISGITLINK, Commit, Tag, Tree
from dulwich.refs import Ref
from dulwich.repo import Repo

from estran.persistance.export import ecrire_si_different

BRANCHE = Ref(b"refs/heads/main")
HEAD = Ref(b"HEAD")
PREFIXE_ETIQUETTE = "sauvegarde/"
AUTEUR = b"Estran <estran@localhost>"

GITATTRIBUTES = """\
# Gros fichiers : contenu dans Git LFS, seul un pointeur est versionné (ET-VER-03).
assets/** filter=lfs diff=lfs merge=lfs -text
archive/** filter=lfs diff=lfs merge=lfs -text
# Fins de ligne : jamais converties, l'export est en LF partout (ET-VER-01).
* -text
"""

GITIGNORE = """\
# Index, caches et fichiers temporaires : reconstruits, jamais versionnés (ET-VER-03).
index/
cache/
*.db
*.db-wal
*.db-shm
*.tmp
*.partiel
.*.json.*
.*.jsonl.*
.*.yaml.*
"""


def _ref_etiquette(nom: str) -> Ref:
    return Ref(f"refs/tags/{nom}".encode())


class ErreurDepot(RuntimeError):
    """Le dépôt d'état ne permet pas l'opération demandée."""


@dataclass(frozen=True)
class Changement:
    """Différence entre deux points : ``ajout``, ``modification`` ou ``suppression``."""

    type: str
    chemin: str


@dataclass(frozen=True)
class Etiquette:
    nom: str
    commit: str
    date: datetime
    message: str


class DepotGit:
    """Dépôt d'état : arbre de travail = export courant, un commit étiqueté par point."""

    def __init__(self, chemin: Path, repo: Repo) -> None:
        self.chemin = chemin
        self._repo = repo

    # --- ouverture ---------------------------------------------------------------------------

    @classmethod
    def ouvrir_ou_creer(cls, chemin: Path) -> DepotGit:
        chemin.mkdir(parents=True, exist_ok=True)
        if (chemin / ".git").is_dir():
            repo = Repo(str(chemin))
        else:
            repo = Repo.init(str(chemin))
            repo.refs.set_symbolic_ref(HEAD, BRANCHE)
        config = repo.get_config()
        reglages: dict[tuple[bytes, ...], dict[bytes, bytes]] = {
            (b"core",): {b"autocrlf": b"false", b"filemode": b"false"},
            (b"commit",): {b"gpgsign": b"false"},
            (b"tag",): {b"gpgsign": b"false"},
            (b"user",): {b"name": b"Estran", b"email": b"estran@localhost"},
        }
        modifie = False
        for section, valeurs in reglages.items():
            for cle, valeur in valeurs.items():
                try:
                    actuelle = config.get(section, cle)
                except KeyError:
                    actuelle = None
                if actuelle != valeur:
                    config.set(section, cle, valeur)
                    modifie = True
        if modifie:
            config.write_to_path()
        depot = cls(chemin, repo)
        ecrire_si_different(chemin / ".gitattributes", GITATTRIBUTES)
        ecrire_si_different(chemin / ".gitignore", GITIGNORE)
        LFSStore.from_repo(repo, create=True)
        return depot

    @classmethod
    def ouvrir(cls, chemin: Path) -> DepotGit:
        if not (chemin / ".git").is_dir():
            raise ErreurDepot(f"Aucun dépôt d'état dans {chemin}.")
        return cls(chemin, Repo(str(chemin)))

    def fermer(self) -> None:
        self._repo.close()

    @property
    def dossier_git(self) -> Path:
        return Path(self._repo.controldir())

    # --- LFS -----------------------------------------------------------------------------------

    @property
    def lfs(self) -> LFSStore:
        return LFSStore.from_repo(self._repo, create=True)

    def objet_lfs_present(self, empreinte: str) -> bool:
        return Path(self.lfs.path, "objects", empreinte[:2], empreinte[2:4], empreinte).is_file()

    def deposer_lfs(self, flux: BinaryIO) -> str:
        return self.lfs.write_object(iter(lambda: flux.read(1 << 20), b""))

    def ouvrir_lfs(self, empreinte: str) -> BinaryIO:
        try:
            return self.lfs.open_object(empreinte)
        except KeyError:
            raise ErreurDepot(f"Objet LFS absent du dépôt : {empreinte}") from None

    @staticmethod
    def pointeur(empreinte: str, taille: int) -> str:
        return LFSPointer(empreinte, taille).to_bytes().decode("ascii")

    # --- historique ----------------------------------------------------------------------------

    def tete(self) -> str | None:
        try:
            return self._repo.refs[HEAD].decode("ascii")
        except KeyError:
            return None

    def fichiers_suivis(self) -> list[str]:
        index = self._repo.open_index()
        return sorted(p.decode("utf-8") for p in index.paths())

    def committer(self, chemins: Iterable[str], message: str) -> str:
        """Indexe ``chemins`` (ajoutés, modifiés ou supprimés) puis crée le commit."""
        relatifs = sorted(set(chemins))
        if relatifs:
            self._repo.get_worktree().stage(relatifs)
        commit = porcelain.commit(
            self._repo,
            message=message.encode("utf-8"),
            author=AUTEUR,
            committer=AUTEUR,
            sign=False,
            no_verify=True,
        )
        return commit.decode("ascii")

    def etiqueter(self, nom: str, message: str, commit: str) -> str:
        reference = _ref_etiquette(nom)
        if reference in self._repo.refs:
            raise ErreurDepot(f"L'étiquette {nom} existe déjà.")
        porcelain.tag_create(
            self._repo,
            nom.encode("utf-8"),
            author=AUTEUR,
            message=message.encode("utf-8"),
            annotated=True,
            objectish=commit.encode("ascii"),
            sign=False,
        )
        return nom

    def etiquette_existe(self, nom: str) -> bool:
        return _ref_etiquette(nom) in self._repo.refs

    def etiquettes(self) -> list[Etiquette]:
        """Points de sauvegarde du dépôt, du plus ancien au plus récent."""
        resultat = []
        for ref, sha in self._repo.refs.as_dict(Ref(b"refs/tags/")).items():
            nom = ref.decode("utf-8")
            if not nom.startswith(PREFIXE_ETIQUETTE):
                continue
            objet = self._repo[sha]
            message = ""
            if isinstance(objet, Tag):
                message = objet.message.decode("utf-8", "replace")
                date = datetime.fromtimestamp(objet.tag_time, UTC)
                objet = self._repo[objet.object[1]]
            if not isinstance(objet, Commit):
                continue
            if not message:
                date = datetime.fromtimestamp(objet.commit_time, UTC)
            resultat.append(Etiquette(nom, objet.id.decode("ascii"), date, message.strip()))
        return sorted(resultat, key=lambda e: (e.date, e.nom))

    def resoudre(self, reference: str) -> str:
        """Commit désigné par une étiquette (avec ou sans ``sauvegarde/``) ou un identifiant."""
        candidats = [reference, f"{PREFIXE_ETIQUETTE}{reference}"]
        for nom in candidats:
            ref = _ref_etiquette(nom)
            if ref in self._repo.refs:
                return self._commit_de(self._repo.refs[ref])
        # Nom court du point : la plus récente des étiquettes « sauvegarde/<date>-<nom> ».
        suffixe = f"-{reference}"
        par_nom = [e for e in self.etiquettes() if e.nom.endswith(suffixe)]
        if par_nom:
            return par_nom[-1].commit
        if 4 <= len(reference) <= 40 and all(c in "0123456789abcdef" for c in reference):
            trouves = [
                sha
                for sha in self._repo.object_store
                if sha.decode("ascii").startswith(reference) and isinstance(self._repo[sha], Commit)
            ]
            if len(trouves) == 1:
                return trouves[0].decode("ascii")
            if len(trouves) > 1:
                raise ErreurDepot(f"Identifiant ambigu : {reference}")
        raise ErreurDepot(f"Point de sauvegarde introuvable : {reference}")

    def _commit_de(self, sha: bytes) -> str:
        objet = self._repo[sha]
        while isinstance(objet, Tag):
            objet = self._repo[objet.object[1]]
        if not isinstance(objet, Commit):
            raise ErreurDepot("L'étiquette ne désigne pas un commit.")
        return objet.id.decode("ascii")

    def _arbre(self, commit: str) -> Tree:
        objet = self._repo[commit.encode("ascii")]
        if not isinstance(objet, Commit):
            raise ErreurDepot(f"{commit} n'est pas un commit.")
        arbre = self._repo[objet.tree]
        assert isinstance(arbre, Tree)
        return arbre

    def lire_arbre(self, commit: str) -> Iterator[tuple[str, bytes]]:
        """Fichiers du commit (chemin, contenu brut ; un pointeur LFS reste un pointeur)."""
        for entree in self._repo.object_store.iter_tree_contents(self._arbre(commit).id):
            if entree.path is None or entree.sha is None or entree.mode is None:
                continue
            if S_ISGITLINK(entree.mode) or stat.S_ISLNK(entree.mode):
                continue
            blob = self._repo[entree.sha]
            yield entree.path.decode("utf-8"), blob.as_raw_string()

    def lire_fichier(self, commit: str, chemin: str) -> bytes | None:
        try:
            _mode, sha = tree_lookup_path(
                self._repo.__getitem__, self._arbre(commit).id, chemin.encode("utf-8")
            )
        except KeyError:
            return None
        return self._repo[sha].as_raw_string()

    def differences(self, avant: str, apres: str) -> list[Changement]:
        types = {"add": "ajout", "modify": "modification", "delete": "suppression"}
        resultat = []
        for changement in tree_changes(
            self._repo.object_store, self._arbre(avant).id, self._arbre(apres).id
        ):
            ancien, nouveau = changement.old, changement.new
            chemin = (nouveau.path if nouveau and nouveau.path else None) or (
                ancien.path if ancien and ancien.path else b""
            )
            resultat.append(
                Changement(types.get(changement.type, changement.type), chemin.decode("utf-8"))
            )
        return sorted(resultat, key=lambda c: c.chemin)


def ecrire_fichier(racine: Path, relatif: str, contenu: str) -> bool:
    return ecrire_si_different(racine / relatif, contenu)


def supprimer_fichier(racine: Path, relatif: str) -> None:
    chemin = racine / relatif
    chemin.unlink(missing_ok=True)
    dossier = chemin.parent
    while dossier != racine and dossier.is_dir() and not any(dossier.iterdir()):
        dossier.rmdir()
        dossier = dossier.parent


def fichiers_sous(racine: Path, dossier: str) -> set[str]:
    base = racine / dossier
    if not base.is_dir():
        return set()
    return {
        Path(os.path.relpath(p, racine)).as_posix()
        for p in base.rglob("*")
        if p.is_file() and not p.name.startswith(".")
    }

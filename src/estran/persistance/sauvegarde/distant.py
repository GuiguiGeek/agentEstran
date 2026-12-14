"""Synchronisation du dépôt d'état avec un dépôt distant (EF-VER-07, ET-VER-06, ADR 0041).

Le distant est un dépôt GitHub privé (jeton à portée limitée, rangé dans le coffre) ou un
simple dossier (disque externe, partage réseau) : les deux servent aussi à migrer vers une
autre machine (EF-MIG-01).

Envoi :

1. si le chiffrement est actif, l'historique local est traduit en un **miroir chiffré**
   (:class:`Miroir`) : mêmes commits et étiquettes, mêmes dates et messages, mais la mémoire,
   la bible et les objets archivés sont chiffrés (AES-SIV, déterministe). L'historique local
   reste lisible ; seul le miroir quitte la machine ;
2. les objets LFS manquants côté distant sont envoyés d'abord (API batch de Git LFS), pour
   qu'aucune référence distante ne pointe vers un objet absent ;
3. la branche ``main`` et les étiquettes ``sauvegarde/*`` sont poussées. Si le distant a
   avancé depuis une autre machine, l'envoi est refusé (jamais d'écrasement).

Clonage : l'inverse. Les objets LFS de tout l'historique sont téléchargés (pour pouvoir
restaurer n'importe quel point), le miroir est déchiffré et redonne les commits d'origine.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from dulwich.client import get_transport_and_path
from dulwich.lfs import LFSPointer, LFSStore
from dulwich.objects import S_ISGITLINK, Blob, Commit, ObjectID, Tag, Tree
from dulwich.refs import Ref
from dulwich.repo import Repo

from estran.persistance.sauvegarde.chiffrement import (
    Chiffreur,
    ErreurChiffrement,
    chemin_chiffre,
    est_chiffre,
)
from estran.persistance.sauvegarde.depot_git import BRANCHE, PREFIXE_ETIQUETTE, DepotGit

#: Fichier ajouté à la racine de chaque arbre du miroir chiffré : format et empreinte de la clé.
NOM_MARQUEUR = ".estran-chiffrement"
#: État de la synchronisation, dans le dossier ``.git`` (jamais committé).
NOM_ETAT = "estran-distant.json"
#: Correspondances local ↔ miroir, dans le dossier ``.git``.
NOM_CORRESPONDANCES = "estran-miroir.json"
#: Utilisateur HTTP pour un jeton GitHub (fin ou classique).
UTILISATEUR_JETON = "x-access-token"
#: Références synchronisées.
REF_BRANCHE = Ref(b"refs/heads/main")
PREFIXE_REF_ETIQUETTE = b"refs/tags/" + PREFIXE_ETIQUETTE.encode("ascii")
ZERO = ObjectID(b"0" * 40)
MODE_FICHIER = 0o100644
MODE_DOSSIER = 0o040000
_MOTIF_GITHUB = re.compile(r"^https://github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


class ErreurDistant(RuntimeError):
    """Distant injoignable, refusé ou incohérent ; le message dit quoi faire."""


class DistantDiverge(ErreurDistant):
    """Le distant contient des points qu'on n'a pas : une autre machine y a poussé."""


# --- description du distant ------------------------------------------------------------------


@dataclass(frozen=True)
class Distant:
    """Adresse d'un dépôt distant : ``https://…`` ou chemin d'un dossier."""

    url: str

    @property
    def est_http(self) -> bool:
        return self.url.startswith(("https://", "http://"))

    @property
    def github(self) -> tuple[str, str] | None:
        """``(compte, dépôt)`` pour une adresse GitHub, ``None`` sinon."""
        correspondance = _MOTIF_GITHUB.match(self.url)
        return (correspondance[1], correspondance[2]) if correspondance else None

    @property
    def chemin(self) -> Path:
        if self.est_http:
            raise ErreurDistant("Ce distant n'est pas un dossier.")
        return Path(self.url.removeprefix("file://")).expanduser()

    @property
    def url_lfs(self) -> str:
        base = self.url.rstrip("/")
        if not base.endswith(".git"):
            base += ".git"
        return base + "/info/lfs"

    def affichable(self) -> str:
        """Adresse sans identifiants, pour l'interface et les journaux."""
        if not self.est_http:
            return self.url
        morceaux = urlsplit(self.url)
        hote = morceaux.hostname or ""
        if morceaux.port:
            hote += f":{morceaux.port}"
        return f"{morceaux.scheme}://{hote}{morceaux.path}"


def verifier_adresse(url: str) -> Distant:
    """Refuse ce qui ne peut pas être un dépôt d'état distant sûr."""
    url = url.strip()
    if not url:
        raise ErreurDistant("Adresse du dépôt vide.")
    if url.startswith("http://"):
        raise ErreurDistant(
            "Adresse en http:// refusée : le jeton circulerait en clair. Utilisez https://."
        )
    if url.startswith(("ssh://", "git@", "git://")):
        raise ErreurDistant(
            "Seules les adresses https:// et les dossiers sont pris en charge "
            "(pas de SSH, pour ne dépendre d'aucun outil installé)."
        )
    distant = Distant(url)
    if distant.est_http and (urlsplit(url).username or urlsplit(url).password):
        raise ErreurDistant(
            "Ne mettez pas d'identifiant dans l'adresse : le jeton se saisit à part et va "
            "au coffre."
        )
    return distant


@dataclass(frozen=True)
class InfoGitHub:
    prive: bool
    peut_ecrire: bool
    nom_complet: str


def verifier_github(
    distant: Distant, jeton: str | None, *, client: httpx.Client | None = None
) -> InfoGitHub | None:
    """Vérifie par l'API que le dépôt GitHub existe, est **privé** et accepte l'écriture.

    ``None`` pour un distant qui n'est pas sur GitHub. Lève :class:`ErreurDistant` avec un
    message en français clair et la marche à suivre (EF-INS-06).
    """
    cible = distant.github
    if cible is None:
        return None
    if not jeton:
        raise ErreurDistant(
            "Jeton GitHub manquant. Créez un jeton à grain fin limité au dépôt d'état, avec "
            "l'accès « Contents : Read and write », puis saisissez-le ici."
        )
    entetes = {
        "Authorization": f"Bearer {jeton}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "estran",
    }
    proprietaire = client is None
    http = client or httpx.Client(timeout=15)
    try:
        reponse = http.get(f"https://api.github.com/repos/{cible[0]}/{cible[1]}", headers=entetes)
    except httpx.HTTPError as exc:
        raise ErreurDistant(f"GitHub injoignable : {exc}. Vérifiez la connexion réseau.") from exc
    finally:
        if proprietaire:
            http.close()
    if reponse.status_code == 401:
        raise ErreurDistant("Jeton GitHub refusé : il est expiré ou mal copié. Créez-en un neuf.")
    if reponse.status_code in (403, 404):
        raise ErreurDistant(
            f"Dépôt {cible[0]}/{cible[1]} introuvable avec ce jeton. Vérifiez l'adresse, puis "
            "que le jeton donne accès à ce dépôt précis."
        )
    if reponse.status_code >= 400:
        raise ErreurDistant(f"GitHub a répondu {reponse.status_code} ; réessayez plus tard.")
    donnees = reponse.json()
    info = InfoGitHub(
        prive=bool(donnees.get("private")),
        peut_ecrire=bool((donnees.get("permissions") or {}).get("push")),
        nom_complet=str(donnees.get("full_name") or f"{cible[0]}/{cible[1]}"),
    )
    if not info.prive:
        raise ErreurDistant(
            f"Le dépôt {info.nom_complet} est public : l'état d'Estran ne doit jamais y aller. "
            "Rendez-le privé (Settings → General → Danger Zone) ou choisissez un autre dépôt."
        )
    if not info.peut_ecrire:
        raise ErreurDistant(
            "Ce jeton ne peut pas écrire dans le dépôt : donnez-lui l'accès "
            "« Contents : Read and write »."
        )
    return info


# --- Git LFS --------------------------------------------------------------------------------


class ClientLFS(Protocol):
    def absents(self, objets: Mapping[str, int]) -> set[str]:
        """Parmi ``{oid: taille}``, ceux que le distant n'a pas."""
        ...

    def envoyer(self, oid: str, taille: int, contenu: bytes) -> None: ...

    def telecharger(self, oid: str, taille: int) -> bytes: ...


def _chemin_lfs(racine: Path, oid: str) -> Path:
    return racine / "objects" / oid[:2] / oid[2:4] / oid


class ClientLFSDossier:
    """Objets LFS d'un distant dossier : ``<distant>/lfs`` (nu) ou ``<distant>/.git/lfs``."""

    def __init__(self, depot: Path) -> None:
        self.racine = depot / ".git" / "lfs" if (depot / ".git").is_dir() else depot / "lfs"

    def absents(self, objets: Mapping[str, int]) -> set[str]:
        return {oid for oid in objets if not _chemin_lfs(self.racine, oid).is_file()}

    def envoyer(self, oid: str, taille: int, contenu: bytes) -> None:
        cible = _chemin_lfs(self.racine, oid)
        cible.parent.mkdir(parents=True, exist_ok=True)
        provisoire = cible.with_name(cible.name + ".tmp")
        provisoire.write_bytes(contenu)
        provisoire.replace(cible)

    def telecharger(self, oid: str, taille: int) -> bytes:
        try:
            return _chemin_lfs(self.racine, oid).read_bytes()
        except FileNotFoundError:
            raise ErreurDistant(f"Objet LFS absent du distant : {oid}") from None


class ClientLFSHttp:
    """API batch de Git LFS (transfert « basic »), authentification HTTP de base."""

    TYPE = "application/vnd.git-lfs+json"
    LOT = 100

    def __init__(
        self,
        url_lfs: str,
        utilisateur: str | None,
        jeton: str | None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.url = url_lfs.rstrip("/")
        auth = (utilisateur or UTILISATEUR_JETON, jeton) if jeton else None
        self._http = client or httpx.Client(timeout=120, follow_redirects=True)
        self._auth = httpx.BasicAuth(*auth) if auth else None
        self._actions_upload: dict[str, dict[str, Any]] = {}
        self._actions_download: dict[str, dict[str, Any]] = {}

    def fermer(self) -> None:
        self._http.close()

    def _batch(self, operation: str, objets: Mapping[str, int]) -> list[dict[str, Any]]:
        resultat: list[dict[str, Any]] = []
        elements = sorted(objets.items())
        for debut in range(0, len(elements), self.LOT):
            corps = {
                "operation": operation,
                "transfers": ["basic"],
                "objects": [{"oid": o, "size": t} for o, t in elements[debut : debut + self.LOT]],
                "hash_algo": "sha256",
            }
            try:
                reponse = self._http.post(
                    self.url + "/objects/batch",
                    json=corps,
                    headers={"Accept": self.TYPE, "Content-Type": self.TYPE},
                    auth=self._auth or httpx.USE_CLIENT_DEFAULT,
                )
            except httpx.HTTPError as exc:
                raise ErreurDistant(f"Serveur LFS injoignable : {exc}") from exc
            if reponse.status_code in (401, 403):
                raise ErreurDistant("Le serveur LFS refuse le jeton (droits insuffisants).")
            if reponse.status_code >= 400:
                raise ErreurDistant(f"Serveur LFS : réponse {reponse.status_code}.")
            resultat.extend(reponse.json().get("objects") or [])
        return resultat

    @staticmethod
    def _erreur(objet: Mapping[str, Any]) -> None:
        erreur = objet.get("error")
        if erreur:
            raise ErreurDistant(
                f"Objet LFS {objet.get('oid')} : {erreur.get('message') or erreur.get('code')}"
            )

    def absents(self, objets: Mapping[str, int]) -> set[str]:
        absents = set()
        for objet in self._batch("upload", objets):
            self._erreur(objet)
            actions = objet.get("actions") or {}
            if actions.get("upload"):
                oid = str(objet["oid"])
                absents.add(oid)
                self._actions_upload[oid] = actions
        return absents

    def preparer_telechargements(self, objets: Mapping[str, int]) -> None:
        """Précharge les liens de téléchargement par lots de ``self.LOT`` objets."""
        if not objets:
            return
        for objet in self._batch("download", objets):
            self._erreur(objet)
            actions = objet.get("actions") or {}
            if actions.get("download"):
                self._actions_download[str(objet["oid"])] = actions

    def envoyer(self, oid: str, taille: int, contenu: bytes) -> None:
        actions = self._actions_upload.pop(oid, None)
        if actions is None:
            [objet] = self._batch("upload", {oid: taille}) or [{}]
            self._erreur(objet)
            actions = objet.get("actions") or {}
        envoi = actions.get("upload")
        if not envoi:
            return  # déjà présent
        try:
            reponse = self._http.put(
                envoi["href"], content=contenu, headers=dict(envoi.get("header") or {})
            )
            if reponse.status_code >= 400:
                raise ErreurDistant(f"Envoi de l'objet LFS {oid} refusé ({reponse.status_code}).")
            verification = actions.get("verify")
            if verification:
                reponse = self._http.post(
                    verification["href"],
                    json={"oid": oid, "size": taille},
                    headers={
                        "Accept": self.TYPE,
                        "Content-Type": self.TYPE,
                        **(verification.get("header") or {}),
                    },
                )
                if reponse.status_code >= 400:
                    raise ErreurDistant(f"Vérification de l'objet LFS {oid} refusée.")
        except httpx.HTTPError as exc:
            raise ErreurDistant(f"Envoi de l'objet LFS {oid} interrompu : {exc}") from exc

    def telecharger(self, oid: str, taille: int) -> bytes:
        actions = self._actions_download.pop(oid, None)
        if actions is None:
            [objet] = self._batch("download", {oid: taille}) or [{}]
            self._erreur(objet)
            actions = objet.get("actions") or {}
        lien = actions.get("download")
        if not lien:
            raise ErreurDistant(f"Objet LFS absent du distant : {oid}")
        try:
            reponse = self._http.get(lien["href"], headers=dict(lien.get("header") or {}))
        except httpx.HTTPError as exc:
            raise ErreurDistant(f"Téléchargement de l'objet LFS {oid} interrompu : {exc}") from exc
        if reponse.status_code >= 400:
            raise ErreurDistant(f"Téléchargement de l'objet LFS {oid} refusé.")
        return reponse.content


def client_lfs(distant: Distant, jeton: str | None) -> ClientLFS:
    if distant.est_http:
        return ClientLFSHttp(distant.url_lfs, UTILISATEUR_JETON, jeton)
    return ClientLFSDossier(distant.chemin)


# --- miroir chiffré --------------------------------------------------------------------------


@dataclass
class Correspondances:
    """Local ↔ miroir, pour ne traduire chaque commit, étiquette et objet LFS qu'une fois."""

    commits: dict[str, str] = field(default_factory=dict)
    lfs: dict[str, str] = field(default_factory=dict)
    cle: str = ""

    @classmethod
    def charger(cls, dossier_git: Path) -> Correspondances:
        try:
            donnees = json.loads((dossier_git / NOM_CORRESPONDANCES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(
            commits=dict(donnees.get("commits") or {}),
            lfs=dict(donnees.get("lfs") or {}),
            cle=str(donnees.get("cle") or ""),
        )

    def enregistrer(self, dossier_git: Path) -> None:
        chemin = dossier_git / NOM_CORRESPONDANCES
        provisoire = chemin.with_name(chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps({"cle": self.cle, "commits": self.commits, "lfs": self.lfs}),
            encoding="utf-8",
        )
        provisoire.replace(chemin)


def _marqueur(chiffreur: Chiffreur) -> bytes:
    return f"format: 1\nalgorithme: AES-SIV\ncle: {chiffreur.empreinte()}\n".encode()


def _hex(sha: bytes) -> str:
    return sha.decode("ascii")


def _sha(texte: str) -> ObjectID:
    return ObjectID(texte.encode("ascii"))


class Miroir:
    """Traduction déterministe de l'historique local en historique chiffré, et retour.

    Les noms de fichiers restent en clair ; le contenu des chemins de :func:`chemin_chiffre`
    est chiffré, le chemin servant de donnée associée. Les pointeurs LFS de ``archive/``
    désignent dans le miroir l'objet chiffré, rangé dans le même magasin LFS local.
    """

    def __init__(self, repo: Repo, chiffreur: Chiffreur, correspondances: Correspondances) -> None:
        self.repo = repo
        self.store = repo.object_store
        self.lfs = LFSStore.from_repo(repo, create=True)
        self.chiffreur = chiffreur
        self.c = correspondances
        if self.c.cle and self.c.cle != chiffreur.empreinte():
            # Nouvelle clé : l'ancien miroir n'est plus valable.
            self.c.commits.clear()
            self.c.lfs.clear()
        self.c.cle = chiffreur.empreinte()
        self._retour_commits = {m: loc for loc, m in self.c.commits.items()}
        self._retour_lfs = {m: loc for loc, m in self.c.lfs.items()}
        self._arbres: dict[tuple[bytes, str, bool], bytes] = {}

    # --- objets LFS ------------------------------------------------------------------------

    def _ecrire_lfs(self, contenu: bytes) -> str:
        return self.lfs.write_object([contenu])

    def _lire_lfs(self, oid: str) -> bytes:
        try:
            with self.lfs.open_object(oid) as flux:
                return flux.read()
        except (KeyError, FileNotFoundError):
            raise ErreurDistant(f"Objet LFS absent de ce dépôt : {oid}") from None

    def oid_chiffre(self, oid: str, taille: int) -> tuple[str, int]:
        """Pointeur du miroir pour le pointeur local ``(oid, taille)``.

        La taille déclarée par le pointeur local voyage dans le chiffré : la traduction
        inverse redonne exactement le pointeur d'origine.
        """
        cle = f"{oid}:{taille}"
        connu = self.c.lfs.get(cle)
        if connu is not None:
            oid_m, taille_m = connu.split(":")
            return oid_m, int(taille_m)
        clair = f"{taille}\n".encode("ascii") + self._lire_lfs(oid)
        chiffre = self.chiffreur.chiffrer(clair, "lfs")
        oid_m = self._ecrire_lfs(chiffre)
        self.c.lfs[cle] = f"{oid_m}:{len(chiffre)}"
        self._retour_lfs[self.c.lfs[cle]] = cle
        return oid_m, len(chiffre)

    def oid_clair(self, oid_m: str, taille_m: int) -> tuple[str, int]:
        cle_m = f"{oid_m}:{taille_m}"
        connu = self._retour_lfs.get(cle_m)
        if connu is not None:
            oid, taille = connu.split(":")
            return oid, int(taille)
        donnees = self.chiffreur.dechiffrer(self._lire_lfs(oid_m), "lfs")
        entete, _, clair = donnees.partition(b"\n")
        oid = self._ecrire_lfs(clair)
        cle = f"{oid}:{int(entete)}"
        self.c.lfs[cle] = cle_m
        self._retour_lfs[cle_m] = cle
        return oid, int(entete)

    # --- blobs et arbres -------------------------------------------------------------------

    def _blob(self, sha: bytes, chemin: str, aller: bool) -> bytes:
        if not chemin_chiffre(chemin):
            return sha
        donnees = self.store[ObjectID(sha)].as_raw_string()
        if chemin.startswith("archive/"):
            try:
                pointeur = LFSPointer.from_bytes(donnees)
            except Exception:
                pointeur = None
            if pointeur is None or not pointeur.is_valid_oid():
                return sha
            oid, taille = (self.oid_chiffre if aller else self.oid_clair)(
                pointeur.oid, pointeur.size
            )
            nouveau = Blob.from_string(LFSPointer(oid, taille).to_bytes())
        elif aller:
            nouveau = Blob.from_string(self.chiffreur.chiffrer(donnees, chemin))
        elif est_chiffre(donnees):
            nouveau = Blob.from_string(self.chiffreur.dechiffrer(donnees, chemin))
        else:
            return sha
        self.store.add_object(nouveau)
        return nouveau.id

    def arbre(self, sha: bytes, prefixe: str, aller: bool) -> bytes:
        cle = (sha, prefixe, aller)
        if cle in self._arbres:
            return self._arbres[cle]
        source = self.store[ObjectID(sha)]
        assert isinstance(source, Tree)
        nouveau = Tree()
        for entree in source.iteritems():
            nom = entree.path.decode("utf-8")
            if prefixe == "" and nom == NOM_MARQUEUR and not aller:
                continue  # le marqueur n'existe que dans le miroir
            chemin = f"{prefixe}{nom}"
            if entree.mode == MODE_DOSSIER:
                cible = self.arbre(entree.sha, chemin + "/", aller)
            elif S_ISGITLINK(entree.mode):
                cible = entree.sha
            else:
                cible = self._blob(entree.sha, chemin, aller)
            nouveau.add(entree.path, entree.mode, ObjectID(cible))
        if prefixe == "" and aller:
            marqueur = Blob.from_string(_marqueur(self.chiffreur))
            self.store.add_object(marqueur)
            nouveau.add(NOM_MARQUEUR.encode(), MODE_FICHIER, marqueur.id)
        self.store.add_object(nouveau)
        self._arbres[cle] = nouveau.id
        return nouveau.id

    # --- commits et étiquettes -------------------------------------------------------------

    def _ordre(self, depart: bytes, connus: Mapping[str, str]) -> list[bytes]:
        """Commits à traduire, parents d'abord, sans récursion (historiques longs)."""
        ordre: list[bytes] = []
        vus: set[bytes] = set()
        pile: list[tuple[bytes, bool]] = [(depart, False)]
        while pile:
            sha, parents_faits = pile.pop()
            if _hex(sha) in connus:
                continue
            if parents_faits:
                if sha not in vus:
                    vus.add(sha)
                    ordre.append(sha)
                continue
            if sha in vus:
                continue
            commit = self.store[ObjectID(sha)]
            assert isinstance(commit, Commit)
            pile.append((sha, True))
            pile.extend((p, False) for p in commit.parents if _hex(p) not in connus)
        return ordre

    def commit(self, sha: bytes, aller: bool) -> bytes:
        connus = self.c.commits if aller else self._retour_commits
        for courant in self._ordre(sha, connus):
            source = self.store[ObjectID(courant)]
            assert isinstance(source, Commit)
            nouveau = Commit()
            nouveau.tree = ObjectID(self.arbre(source.tree, "", aller))
            nouveau.parents = [_sha(connus[_hex(p)]) for p in source.parents]
            nouveau.author = source.author
            nouveau.committer = source.committer
            nouveau.author_time = source.author_time
            nouveau.commit_time = source.commit_time
            nouveau.author_timezone = source.author_timezone
            nouveau.commit_timezone = source.commit_timezone
            nouveau._author_timezone_neg_utc = source._author_timezone_neg_utc
            nouveau._commit_timezone_neg_utc = source._commit_timezone_neg_utc
            nouveau.encoding = source.encoding
            nouveau.message = source.message
            self.store.add_object(nouveau)
            if aller:
                self.c.commits[_hex(courant)] = _hex(nouveau.id)
                self._retour_commits[_hex(nouveau.id)] = _hex(courant)
            else:
                self.c.commits[_hex(nouveau.id)] = _hex(courant)
                self._retour_commits[_hex(courant)] = _hex(nouveau.id)
        return _sha(connus[_hex(sha)])

    def objet(self, sha: bytes, aller: bool) -> bytes:
        """Traduit un commit ou une étiquette annotée."""
        source = self.store[ObjectID(sha)]
        if isinstance(source, Commit):
            return self.commit(sha, aller)
        if not isinstance(source, Tag):
            raise ErreurDistant(f"Référence inattendue vers un objet {source.type_name!r}.")
        _, cible = source.object
        nouveau = Tag()
        nouveau.object = (Commit, ObjectID(self.objet(cible, aller)))
        nouveau.name = source.name
        nouveau.tagger = source.tagger
        nouveau.tag_time = source.tag_time
        nouveau.tag_timezone = source.tag_timezone
        nouveau._tag_timezone_neg_utc = source._tag_timezone_neg_utc
        nouveau.message = source.message
        self.store.add_object(nouveau)
        return nouveau.id


# --- état de la synchronisation ----------------------------------------------------------------


@dataclass
class EtatSynchro:
    """Ce qui a déjà été envoyé, et quand (fichier ``.git/estran-distant.json``)."""

    distant: str = ""
    derniere: str | None = None
    derniere_erreur: str | None = None
    lfs_envoyes: set[str] = field(default_factory=set)
    chiffre: bool = False
    #: Tête locale (``main``) au dernier envoi réussi : rien à faire tant qu'elle ne change pas.
    tete_envoyee: str | None = None

    @classmethod
    def charger(cls, dossier_git: Path) -> EtatSynchro:
        try:
            donnees = json.loads((dossier_git / NOM_ETAT).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(
            distant=str(donnees.get("distant") or ""),
            derniere=donnees.get("derniere"),
            derniere_erreur=donnees.get("derniere_erreur"),
            lfs_envoyes=set(donnees.get("lfs_envoyes") or ()),
            chiffre=bool(donnees.get("chiffre")),
            tete_envoyee=donnees.get("tete_envoyee"),
        )

    def enregistrer(self, dossier_git: Path) -> None:
        chemin = dossier_git / NOM_ETAT
        provisoire = chemin.with_name(chemin.name + ".tmp")
        provisoire.write_text(
            json.dumps(
                {
                    "distant": self.distant,
                    "derniere": self.derniere,
                    "derniere_erreur": self.derniere_erreur,
                    "chiffre": self.chiffre,
                    "tete_envoyee": self.tete_envoyee,
                    "lfs_envoyes": sorted(self.lfs_envoyes),
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        provisoire.replace(chemin)


@dataclass(frozen=True)
class BilanEnvoi:
    references: int
    objets_lfs: int
    octets_lfs: int
    chiffre: bool
    deja_a_jour: bool
    duree_s: float


@dataclass(frozen=True)
class BilanClone:
    chemin: Path
    references: int
    objets_lfs: int
    chiffre: bool
    tete: str | None


# --- transport -------------------------------------------------------------------------------


def _transport(distant: Distant, jeton: str | None) -> tuple[Any, str]:
    if distant.est_http:
        return get_transport_and_path(
            distant.url,
            username=UTILISATEUR_JETON if jeton else None,
            password=jeton,
        )
    chemin = distant.chemin
    if not chemin.exists():
        raise ErreurDistant(f"Dossier distant introuvable : {chemin}")
    return get_transport_and_path(str(chemin))


def preparer_dossier_distant(chemin: Path) -> None:
    """Crée un dépôt nu dans un dossier vide (disque externe, partage réseau)."""
    if (chemin / "HEAD").is_file() or (chemin / ".git").is_dir():
        return
    chemin.mkdir(parents=True, exist_ok=True)
    if any(chemin.iterdir()):
        raise ErreurDistant(f"Le dossier {chemin} n'est ni vide ni un dépôt Git.")
    Repo.init_bare(str(chemin))
    (chemin / "lfs" / "objects").mkdir(parents=True, exist_ok=True)


def _references_locales(repo: Repo) -> dict[bytes, bytes]:
    refs: dict[bytes, bytes] = {}
    with contextlib.suppress(KeyError):
        refs[REF_BRANCHE] = repo.refs[REF_BRANCHE]
    for ref in repo.refs.allkeys():
        if ref.startswith(PREFIXE_REF_ETIQUETTE):
            refs[ref] = repo.refs[ref]
    return refs


def _ancetre(repo: Repo, ancetre: bytes, descendant: bytes) -> bool:
    if ancetre == descendant:
        return True
    pile, vus = [descendant], set()
    while pile:
        sha = pile.pop()
        if sha in vus:
            continue
        vus.add(sha)
        try:
            objet = repo.object_store[ObjectID(sha)]
        except KeyError:
            continue
        if not isinstance(objet, Commit):
            continue
        if ancetre in objet.parents:
            return True
        pile.extend(objet.parents)
    return False


def _oids_lfs(store: LFSStore) -> Iterator[tuple[str, int]]:
    racine = Path(store.path) / "objects"
    if not racine.is_dir():
        return
    for fichier in racine.glob("*/*/*"):
        if fichier.is_file() and len(fichier.name) == 64:
            yield fichier.name, fichier.stat().st_size


class Synchronisation:
    """Envoi du dépôt d'état local vers son distant."""

    def __init__(
        self,
        depot: Path,
        distant: Distant,
        jeton: str | None = None,
        chiffreur: Chiffreur | None = None,
        *,
        fabrique_lfs: Callable[[Distant, str | None], ClientLFS] = client_lfs,
    ) -> None:
        self.depot = depot
        self.distant = distant
        self.jeton = jeton
        self.chiffreur = chiffreur
        self._fabrique_lfs = fabrique_lfs

    def etat(self) -> EtatSynchro:
        return EtatSynchro.charger(self.depot / ".git")

    def pousser(self) -> BilanEnvoi:
        debut = datetime.now(UTC)
        dossier_git = self.depot / ".git"
        if not dossier_git.is_dir():
            raise ErreurDistant("Aucun point de sauvegarde à envoyer : le dépôt d'état est vide.")
        etat = EtatSynchro.charger(dossier_git)
        if etat.distant and etat.distant != self.distant.affichable():
            etat.lfs_envoyes.clear()  # autre distant : rien n'y est encore
        etat.distant = self.distant.affichable()
        try:
            bilan = self._pousser(etat)
        except Exception as exc:
            etat.derniere_erreur = f"{datetime.now(UTC).isoformat(timespec='seconds')} : {exc}"
            etat.enregistrer(dossier_git)
            raise
        etat.derniere = datetime.now(UTC).isoformat(timespec="seconds")
        etat.derniere_erreur = None
        etat.chiffre = self.chiffreur is not None
        etat.tete_envoyee = bilan[4]
        etat.enregistrer(dossier_git)
        return BilanEnvoi(
            bilan[0], bilan[1], bilan[2], self.chiffreur is not None, bilan[3],
            (datetime.now(UTC) - debut).total_seconds(),
        )  # fmt: skip

    def _pousser(self, etat: EtatSynchro) -> tuple[int, int, int, bool, str]:
        if not self.distant.est_http:
            preparer_dossier_distant(self.distant.chemin)
        with Repo(str(self.depot)) as repo:
            locales = _references_locales(repo)
            if REF_BRANCHE not in locales:
                raise ErreurDistant("Aucun point de sauvegarde à envoyer pour l'instant.")
            lfs_local = LFSStore.from_repo(repo, create=True)
            if self.chiffreur is not None:
                correspondances = Correspondances.charger(Path(repo.controldir()))
                miroir = Miroir(repo, self.chiffreur, correspondances)
                a_envoyer = {ref: miroir.objet(sha, True) for ref, sha in locales.items()}
                correspondances.enregistrer(Path(repo.controldir()))
            else:
                a_envoyer = dict(locales)

            # 1. objets LFS d'abord : jamais de référence distante vers un objet absent. On ne
            # parcourt que les commits que le distant n'a pas encore.
            transport, chemin = _transport(self.distant, self.jeton)
            chemin_b = chemin.encode() if isinstance(chemin, str) else chemin
            try:
                lues = transport.get_refs(chemin_b)
            except Exception as exc:
                raise ErreurDistant(_message_transport(exc)) from exc
            refs_distantes = getattr(lues, "refs", lues) or {}
            connus = {bytes(s) for s in refs_distantes.values() if s and s != ZERO}
            pointeurs = _pointeurs_lfs(repo, a_envoyer.values(), arret=connus)
            nouveaux = {o: t for o, t in pointeurs.items() if o not in etat.lfs_envoyes}
            client = self._fabrique_lfs(self.distant, self.jeton)
            envoyes, octets = 0, 0
            try:
                absents = client.absents(nouveaux) if nouveaux else set()
                for oid in sorted(absents):
                    try:
                        with lfs_local.open_object(oid) as flux:
                            contenu = flux.read()
                    except (KeyError, FileNotFoundError):
                        raise ErreurDistant(
                            f"Objet LFS {oid} absent de ce dépôt : impossible de l'envoyer."
                        ) from None
                    client.envoyer(oid, len(contenu), contenu)
                    envoyes += 1
                    octets += len(contenu)
                etat.lfs_envoyes |= set(nouveaux)
            finally:
                fermer = getattr(client, "fermer", None)
                if fermer is not None:
                    fermer()

            # 2. références : avance rapide seulement.
            changees: dict[bytes, bytes] = {}

            def mettre_a_jour(distantes: dict[Ref, ObjectID]) -> dict[Ref, ObjectID]:
                nouvelles: dict[Ref, ObjectID] = dict(distantes)
                for ref, sha in a_envoyer.items():
                    actuelle = distantes.get(Ref(ref))
                    if actuelle == sha:
                        continue
                    if actuelle is not None and actuelle != ZERO:
                        if ref.startswith(PREFIXE_REF_ETIQUETTE):
                            continue  # une étiquette ne se réécrit jamais
                        if not _ancetre(repo, actuelle, sha):
                            raise DistantDiverge(
                                "Le dépôt distant contient des points absents d'ici : une "
                                "autre machine y a envoyé son état. Rien n'a été écrasé. "
                                "Restaurez d'abord depuis ce dépôt, ou choisissez-en un autre."
                            )
                    nouvelles[Ref(ref)] = ObjectID(sha)
                    changees[ref] = sha
                return nouvelles

            def donnees_pack(have: Any, want: Any, **kwargs: Any) -> Any:
                return repo.generate_pack_data(
                    set(have), set(want), progress=kwargs.get("progress"),
                    ofs_delta=kwargs.get("ofs_delta", False),
                )  # fmt: skip

            try:
                resultat = transport.send_pack(
                    chemin_b,
                    mettre_a_jour,
                    generate_pack_data=donnees_pack,
                )
            except DistantDiverge:
                raise
            except Exception as exc:
                raise ErreurDistant(_message_transport(exc)) from exc
            erreurs = {
                r.decode(): e for r, e in (getattr(resultat, "ref_status", None) or {}).items() if e
            }
            if erreurs:
                raise ErreurDistant(f"Le distant a refusé : {erreurs}")
            tete = _hex(locales[REF_BRANCHE])
            return len(changees), envoyes, octets, not changees and not envoyes, tete


def _message_transport(exc: Exception) -> str:
    texte = str(exc)
    if "401" in texte or "403" in texte or "Authentication" in texte:
        return "Le distant refuse le jeton : vérifiez qu'il est valide et donne l'écriture."
    if "404" in texte or "not found" in texte.lower():
        return "Dépôt distant introuvable : vérifiez l'adresse."
    return f"Échange avec le dépôt distant impossible : {texte}"


# --- clonage ---------------------------------------------------------------------------------


def _pointeurs_lfs(
    repo: Repo, racines: Iterable[bytes], *, arret: Iterable[bytes] = ()
) -> dict[str, int]:
    """Objets LFS référencés sous ``assets/`` et ``archive/`` dans l'historique de ``racines``,
    sans descendre sous les commits de ``arret`` (déjà présents sur le distant)."""
    objets: dict[str, int] = {}
    arbres_vus: set[bytes] = set()
    commits_vus: set[bytes] = set(arret)
    pile = list(racines)
    store = repo.object_store

    def parcourir(sha: bytes, prefixe: str) -> None:
        if (sha + prefixe.encode()) in arbres_vus:
            return
        arbres_vus.add(sha + prefixe.encode())
        arbre = store[ObjectID(sha)]
        assert isinstance(arbre, Tree)
        for entree in arbre.iteritems():
            chemin = prefixe + entree.path.decode("utf-8")
            if entree.mode == MODE_DOSSIER:
                if prefixe or chemin in ("assets", "archive"):
                    parcourir(entree.sha, chemin + "/")
            elif prefixe:
                with contextlib.suppress(Exception):
                    pointeur = LFSPointer.from_bytes(store[entree.sha].as_raw_string())
                    if pointeur is not None and pointeur.is_valid_oid():
                        objets[pointeur.oid] = pointeur.size

    while pile:
        sha = pile.pop()
        if sha in commits_vus:
            continue
        commits_vus.add(sha)
        try:
            objet = store[ObjectID(sha)]
        except KeyError:
            continue
        if isinstance(objet, Tag):
            pile.append(objet.object[1])
            continue
        if not isinstance(objet, Commit):
            continue
        parcourir(objet.tree, "")
        pile.extend(objet.parents)
    return objets


def lire_marqueur(repo: Repo, commit: bytes) -> str | None:
    """Empreinte de la clé d'un miroir chiffré, ``None`` s'il ne l'est pas."""
    objet = repo.object_store[ObjectID(commit)]
    if isinstance(objet, Tag):
        objet = repo.object_store[objet.object[1]]
    assert isinstance(objet, Commit)
    arbre = repo.object_store[objet.tree]
    assert isinstance(arbre, Tree)
    for entree in arbre.iteritems():
        if entree.path == NOM_MARQUEUR.encode():
            texte = repo.object_store[entree.sha].as_raw_string().decode("utf-8", "replace")
            correspondance = re.search(r"^cle: (\S+)$", texte, re.M)
            return correspondance[1] if correspondance else ""
    return None


class PhraseRequise(ErreurDistant):
    """Le distant est chiffré : la phrase de récupération est nécessaire."""

    def __init__(self, empreinte: str) -> None:
        super().__init__(
            "Ce dépôt est chiffré : saisissez la phrase de récupération affichée lors de "
            "l'activation de la synchronisation sur l'ancienne machine."
        )
        self.empreinte = empreinte


def cloner(
    distant: Distant,
    destination: Path,
    jeton: str | None = None,
    chiffreur: Chiffreur | None = None,
    *,
    fabrique_lfs: Callable[[Distant, str | None], ClientLFS] = client_lfs,
) -> BilanClone:
    """Clone le dépôt d'état (et tous ses objets LFS) dans ``destination``, déchiffré.

    ``destination`` doit être absente ou vide. En cas d'échec, rien n'est laissé.
    """
    if destination.exists() and any(destination.iterdir()):
        raise ErreurDistant(
            f"{destination} n'est pas vide : un dépôt d'état existe déjà sur cette machine."
        )
    destination.mkdir(parents=True, exist_ok=True)
    try:
        return _cloner(distant, destination, jeton, chiffreur, fabrique_lfs)
    except BaseException:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def _cloner(
    distant: Distant,
    destination: Path,
    jeton: str | None,
    chiffreur: Chiffreur | None,
    fabrique_lfs: Callable[[Distant, str | None], ClientLFS],
) -> BilanClone:
    repo = Repo.init(str(destination))
    try:
        transport, chemin = _transport(distant, jeton)
        try:
            resultat = transport.fetch(chemin, repo)
        except Exception as exc:
            raise ErreurDistant(_message_transport(exc)) from exc
        distantes = {
            bytes(r): bytes(s)
            for r, s in (resultat.refs or {}).items()
            if s and (r == REF_BRANCHE or r.startswith(PREFIXE_REF_ETIQUETTE))
        }
        if REF_BRANCHE not in distantes:
            raise ErreurDistant("Ce dépôt ne contient aucun point de sauvegarde d'Estran.")

        # Objets LFS de tout l'historique : n'importe quel point doit pouvoir être restauré.
        lfs = LFSStore.from_repo(repo, create=True)
        objets = _pointeurs_lfs(repo, distantes.values())
        presents = {o for o, _ in _oids_lfs(lfs)}
        client = fabrique_lfs(distant, jeton)
        try:
            manquants = {oid: taille for oid, taille in objets.items() if oid not in presents}
            preparer = getattr(client, "preparer_telechargements", None)
            if callable(preparer) and manquants:
                preparer(manquants)
            for oid, taille in sorted(manquants.items()):
                contenu = client.telecharger(oid, taille)
                if hashlib.sha256(contenu).hexdigest() != oid:
                    raise ErreurDistant(f"Objet LFS altéré pendant le téléchargement : {oid}")
                lfs.write_object([contenu])
        finally:
            fermer = getattr(client, "fermer", None)
            if fermer is not None:
                fermer()

        empreinte = lire_marqueur(repo, distantes[REF_BRANCHE])
        locales = dict(distantes)
        if empreinte is not None:
            if chiffreur is None:
                raise PhraseRequise(empreinte)
            if empreinte and empreinte != chiffreur.empreinte():
                raise ErreurChiffrement(
                    "Cette phrase de récupération ne correspond pas à la clé du dépôt."
                )
            correspondances = Correspondances()
            miroir = Miroir(repo, chiffreur, correspondances)
            locales = {ref: miroir.objet(sha, False) for ref, sha in distantes.items()}
            correspondances.enregistrer(Path(repo.controldir()))
        for ref, sha in locales.items():
            repo.refs[Ref(ref)] = ObjectID(sha)
        repo.refs.set_symbolic_ref(Ref(b"HEAD"), BRANCHE)
        # Seule la config du dépôt compte : un filtre LFS déclaré dans la config
        # Git globale de la machine (git-lfs installé) lancerait un processus
        # externe, alors qu'Estran gère lui-même ses pointeurs.
        repo.get_worktree().reset_index(config=repo.get_config())
        etat = EtatSynchro(
            distant=distant.affichable(),
            derniere=datetime.now(UTC).isoformat(timespec="seconds"),
            lfs_envoyes=set(objets),
            chiffre=empreinte is not None,
            tete_envoyee=_hex(locales[REF_BRANCHE]),
        )
        etat.enregistrer(Path(repo.controldir()))
        tete = _hex(locales[REF_BRANCHE])
    finally:
        repo.close()
    DepotGit.ouvrir_ou_creer(destination).fermer()  # réglages locaux (signature, fins de ligne)
    return BilanClone(destination, len(locales), len(objets), empreinte is not None, tete)


# --- archive (disque, désinstallation) -------------------------------------------------------


def lire_archive_zip(archive: Path, destination: Path) -> Path:
    """Décompresse une archive d'export dans ``destination`` ; rend le dépôt qu'elle contient."""
    import zipfile

    with zipfile.ZipFile(archive) as zf:
        for nom in zf.namelist():
            cible = (destination / nom).resolve()
            if not cible.is_relative_to(destination.resolve()):
                raise ErreurDistant(f"Archive refusée : chemin hors du dossier ({nom}).")
        zf.extractall(destination)
    candidats = [p.parent for p in destination.rglob(".git") if p.is_dir()]
    if len(candidats) != 1:
        raise ErreurDistant("Archive invalide : elle doit contenir exactement un dépôt d'état.")
    return candidats[0]

"""Connecteur web : sites à suivre pour le RAG (étape 3.6, EF-RAG-03, spécifications 7.1).

Parcours en largeur à partir de pages de départ, limité aux domaines (et préfixes de chemin)
donnés, à une profondeur et à un nombre de pages. Le connecteur est poli : il respecte
``robots.txt``, attend entre deux requêtes et s'annonce par un agent utilisateur explicite.

Détection des changements (spécifications 7.1, « en-têtes HTTP et empreinte ») : requêtes
conditionnelles (``If-None-Match``, ``If-Modified-Since``) ; une réponse 304 ou une empreinte
identique signale une page inchangée. Une page qui n'est plus atteinte par un parcours complet
est signalée supprimée ; une page en erreur passagère est gardée telle quelle.

L'état (empreinte, validateurs HTTP, type, liens de chaque page) est un dictionnaire JSON que
le pipeline conserve entre deux passages, comme les empreintes du connecteur dossier.
"""

from __future__ import annotations

import asyncio
import hashlib
import socket
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, ClassVar
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from estran.modules.bac_a_sable.mandataire import adresse_publique
from estran.modules.rag.connecteurs import CREE, MODIFIE, SUPPRIME
from estran.modules.rag.extraction import TAILLE_MAX_BUREAUTIQUE

AGENT_UTILISATEUR = "EstranRAG/0.1 (agent de recherche personnel, lecture seule)"

#: Type de document d'après l'en-tête Content-Type.
TYPES_MIME: dict[str, str] = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/plain": "texte",
    "text/markdown": "markdown",
    "text/x-markdown": "markdown",
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/vnd.oasis.opendocument.presentation": "odp",
    "application/vnd.oasis.opendocument.spreadsheet": "ods",
}

#: Liens jamais suivis : médias et archives, sans texte à indexer.
EXTENSIONS_IGNOREES = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".mp3", ".mp4", ".webm",
    ".avi", ".mov", ".zip", ".gz", ".tar", ".7z", ".exe", ".dmg", ".iso", ".css", ".js",
    ".woff", ".woff2", ".ttf",
)  # fmt: skip


@dataclass
class ReponseWeb:
    statut: int
    entetes: Mapping[str, str]
    contenu: bytes
    url: str


Recuperer = Callable[[str, Mapping[str, str]], ReponseWeb]


def _verifier_hote_public(url: str) -> None:
    """Refuse toute URL pointant vers une adresse privée, locale ou non résolue (anti-SSRF)."""
    morceaux = urlsplit(url)
    hote = morceaux.hostname
    if not hote:
        raise OSError(f"URL sans hôte : {url}")
    port = morceaux.port or (443 if morceaux.scheme == "https" else 80)
    infos = socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)
    adresses = [str(info[4][0]) for info in infos]
    if not adresses or not all(adresse_publique(a) for a in adresses):
        raise OSError(f"Adresse privée ou non publique refusée : {hote}")


class _RedirectionPublique(urllib.request.HTTPRedirectHandler):
    """Vérifie chaque saut de redirection avant de le suivre (anti-SSRF)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        _verifier_hote_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def recuperer_http(
    url: str,
    entetes: Mapping[str, str],
    delai_max: float = 30,
    *,
    bloquer_adresses_privees: bool = True,
) -> ReponseWeb:
    """GET par urllib (proxy du système respecté) ; 304 et erreurs HTTP rendues en statut."""
    if bloquer_adresses_privees:
        _verifier_hote_public(url)
    requete = urllib.request.Request(url, headers=dict(entetes))
    ouvreur = (
        urllib.request.build_opener(_RedirectionPublique())
        if bloquer_adresses_privees
        else urllib.request.build_opener()
    )
    try:
        with ouvreur.open(requete, timeout=delai_max) as reponse:
            contenu = reponse.read(TAILLE_MAX_BUREAUTIQUE + 1)
            return ReponseWeb(reponse.status, dict(reponse.headers), contenu, reponse.url)
    except urllib.error.HTTPError as erreur:
        return ReponseWeb(erreur.code, dict(erreur.headers or {}), b"", url)


class _Liens(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.liens: list[str] = []
        self.base: str | None = None
        self.nofollow = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributs = dict(attrs)
        if tag == "a" and attributs.get("href") and "nofollow" not in (attributs.get("rel") or ""):
            self.liens.append(attributs["href"] or "")
        elif tag == "base" and attributs.get("href"):
            self.base = attributs["href"]
        elif tag == "meta" and (attributs.get("name") or "").lower() == "robots":
            self.nofollow = "nofollow" in (attributs.get("content") or "").lower()


def extraire_liens(html: str, url: str) -> list[str]:
    analyseur = _Liens()
    analyseur.feed(html)
    if analyseur.nofollow:
        return []
    base = urljoin(url, analyseur.base) if analyseur.base else url
    liens = []
    for lien in analyseur.liens:
        absolu, _ = urldefrag(urljoin(base, lien.strip()))
        if urlsplit(absolu).scheme in {"http", "https"} and absolu not in liens:
            liens.append(absolu)
    return liens


def type_mime(entetes: Mapping[str, str]) -> str | None:
    valeur = next((v for k, v in entetes.items() if k.lower() == "content-type"), "")
    return TYPES_MIME.get(valeur.split(";")[0].strip().lower())


def _entete(entetes: Mapping[str, str], nom: str) -> str | None:
    return next((v for k, v in entetes.items() if k.lower() == nom.lower()), None)


@dataclass
class ConnecteurWeb:
    """Sites web en lecture seule (contrat ``Connecteur``)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Connecteur": "0.1.0"}

    departs: list[str]
    domaines: set[str] = field(default_factory=set)
    prefixes: list[str] = field(default_factory=list)
    profondeur_max: int = 2
    pages_max: int = 200
    delai: float = 1.0
    respecter_robots: bool = True
    bloquer_adresses_privees: bool = True
    recuperer: Recuperer = recuperer_http
    attendre: Callable[[float], None] = time.sleep
    etat: dict[str, Any] = field(default_factory=dict)
    _contenus: dict[str, bytes] = field(default_factory=dict, init=False, repr=False)
    _robots: dict[str, RobotFileParser | None] = field(default_factory=dict, init=False)
    _derniere: float = field(default=0.0, init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.departs:
            raise ValueError("Au moins une page de départ est nécessaire.")
        if not self.domaines:
            self.domaines = {urlsplit(u).hostname or "" for u in self.departs}

    # Politesse

    def _get(self, url: str, entetes: Mapping[str, str] | None = None) -> ReponseWeb:
        attente = self._derniere + self.delai - time.monotonic()
        if attente > 0:
            self.attendre(attente)
        self._derniere = time.monotonic()
        tous_entetes = {"User-Agent": AGENT_UTILISATEUR, **(entetes or {})}
        if self.recuperer is recuperer_http:
            return recuperer_http(
                url, tous_entetes, bloquer_adresses_privees=self.bloquer_adresses_privees
            )
        return self.recuperer(url, tous_entetes)

    def _autorise_par_robots(self, url: str) -> bool:
        if not self.respecter_robots:
            return True
        morceaux = urlsplit(url)
        origine = f"{morceaux.scheme}://{morceaux.netloc}"
        if origine not in self._robots:
            analyseur: RobotFileParser | None = RobotFileParser()
            try:
                reponse = self._get(origine + "/robots.txt")
            except OSError:
                reponse = ReponseWeb(0, {}, b"", origine)
            if reponse.statut == 200 and analyseur is not None:
                analyseur.parse(reponse.contenu.decode("utf-8", "replace").splitlines())
            else:
                analyseur = None  # pas de robots.txt lisible : tout est permis
            self._robots[origine] = analyseur
        robots = self._robots[origine]
        return robots is None or robots.can_fetch(AGENT_UTILISATEUR, url)

    def dans_le_perimetre(self, url: str) -> bool:
        morceaux = urlsplit(url)
        if morceaux.scheme not in {"http", "https"} or morceaux.hostname not in self.domaines:
            return False
        if morceaux.path.lower().endswith(EXTENSIONS_IGNOREES):
            return False
        return not self.prefixes or any(url.startswith(p) for p in self.prefixes)

    # Parcours

    def _parcourir(self) -> list[tuple[str, str]]:
        """Parcours complet ; met à jour l'état et rend les changements."""
        self._contenus.clear()
        vues: set[str] = set()
        en_erreur: set[str] = set()
        changements: list[tuple[str, str]] = []
        file = deque((u, 0) for u in self.departs)
        while file and len(vues) < self.pages_max:
            url, profondeur = file.popleft()
            if url in vues or not self.dans_le_perimetre(url):
                continue
            vues.add(url)
            if not self._autorise_par_robots(url):
                continue
            connu: dict[str, Any] = dict(self.etat.get(url) or {})
            entetes = {}
            if connu.get("etag"):
                entetes["If-None-Match"] = connu["etag"]
            if connu.get("modifie"):
                entetes["If-Modified-Since"] = connu["modifie"]
            try:
                reponse = self._get(url, entetes)
            except OSError:
                en_erreur.add(url)
                continue
            if reponse.url and not self.dans_le_perimetre(reponse.url):
                continue
            if reponse.statut == 304 and connu:
                liens = connu.get("liens", [])
            elif reponse.statut == 200:
                type_document = type_mime(reponse.entetes)
                if type_document is None or len(reponse.contenu) > TAILLE_MAX_BUREAUTIQUE:
                    continue
                empreinte = hashlib.sha256(reponse.contenu).hexdigest()
                liens = (
                    extraire_liens(reponse.contenu.decode("utf-8", "replace"), reponse.url)
                    if type_document == "html"
                    else []
                )
                if connu.get("empreinte") != empreinte:
                    changements.append((url, MODIFIE if connu else CREE))
                self._contenus[url] = reponse.contenu
                self.etat[url] = {
                    "empreinte": empreinte,
                    "type": type_document,
                    "etag": _entete(reponse.entetes, "ETag"),
                    "modifie": _entete(reponse.entetes, "Last-Modified"),
                    "liens": liens,
                }
            elif reponse.statut in {404, 410}:
                continue  # disparue : traitée comme non vue
            else:
                en_erreur.add(url)  # erreur passagère (5xx, 429…) : on garde l'existant
                continue
            if profondeur < self.profondeur_max:
                file.extend((lien, profondeur + 1) for lien in liens if lien not in vues)
        # Parcours complet : rien d'atteignable n'est resté dans la file. Sinon (plafond de
        # pages atteint), on ne peut rien conclure sur les pages non revues.
        complet = all(u in vues or not self.dans_le_perimetre(u) for u, _ in file)
        if complet:
            for url in sorted(set(self.etat) - vues - en_erreur):
                changements.append((url, SUPPRIME))
                del self.etat[url]
        return changements

    async def lister(self) -> AsyncIterator[str]:
        for url, info in sorted(self.etat.items()):
            if info.get("type"):
                yield url

    def type_document(self, url: str) -> str | None:
        info = self.etat.get(url) or {}
        type_document = info.get("type")
        return type_document if isinstance(type_document, str) else None

    def _lire(self, url: str) -> bytes:
        if url in self._contenus:
            return self._contenus[url]
        reponse = self._get(url)
        if reponse.url and not self.dans_le_perimetre(reponse.url):
            raise OSError(f"Redirection hors périmètre : {reponse.url}")
        if reponse.statut != 200:
            raise OSError(f"HTTP {reponse.statut} pour {url}")
        return reponse.contenu

    async def lire(self, chemin: str) -> bytes:
        return await asyncio.to_thread(self._lire, chemin)

    async def detecter_changements(self) -> AsyncIterator[tuple[str, str]]:
        for changement in await asyncio.to_thread(self._parcourir):
            yield changement

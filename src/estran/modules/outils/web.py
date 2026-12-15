"""Outils web : chercher sur le web et lire une page (EF-OUT-03).

Gratuits et sans compte : DuckDuckGo (version HTML) par défaut, ou une instance SearXNG à soi.
Les adresses privées, locales et de bouclage sont refusées à chaque redirection (l'API
locale d'Estran ne doit pas être joignable par ce biais). Le contenu est balisé comme donnée.
"""

from __future__ import annotations

import asyncio
import socket
from html.parser import HTMLParser
from typing import Any, ClassVar
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from estran.core.outils import ConfigWeb, baliser
from estran.interfaces.erreurs import ErreurPermanente, ErreurTemporaire
from estran.interfaces.types import CategorieAction
from estran.modules.bac_a_sable.mandataire import adresse_publique
from estran.modules.outils.base import OutilBase

__all__ = ["ChercherWeb", "LirePage", "lire_resultats_duckduckgo", "verifier_adresse"]

C = CategorieAction
AGENT_UTILISATEUR = "Estran/0.1 (agent autonome ; lecture seule)"
REDIRECTIONS_MAX = 5
#: En-têtes qui décrivent le corps tel que transmis, et non tel que rendu par ``obtenir``.
_ENTETES_DE_CODAGE = frozenset({"content-encoding", "content-length", "transfer-encoding"})


async def verifier_adresse(url: str, bloquer_privees: bool = True) -> None:
    """Refuse un schéma autre que http(s) et, par défaut, tout hôte non public."""
    morceaux = urlsplit(url)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        raise ErreurPermanente(f"Adresse refusée : {url} (http ou https attendu).")
    if not bloquer_privees:
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            morceaux.hostname, morceaux.port or 443, type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise ErreurPermanente(f"Hôte introuvable : {morceaux.hostname}.") from exc
    if not infos or not all(adresse_publique(str(i[4][0])) for i in infos):
        raise ErreurPermanente(
            f"Adresse refusée : {morceaux.hostname} n'est pas une adresse publique."
        )


async def obtenir(client: httpx.AsyncClient, url: str, config: ConfigWeb) -> httpx.Response:
    """GET en suivant les redirections à la main, chaque étape vérifiée ; corps borné."""
    maximum = config.taille_page_max_ko * 1024
    for _ in range(REDIRECTIONS_MAX + 1):
        await verifier_adresse(url, config.bloquer_adresses_privees)
        try:
            async with client.stream("GET", url) as reponse:
                if reponse.is_redirect and "location" in reponse.headers:
                    url = urljoin(url, reponse.headers["location"])
                    continue
                morceaux: list[bytes] = []
                taille = 0
                async for bloc in reponse.aiter_bytes():
                    morceaux.append(bloc)
                    taille += len(bloc)
                    if taille > maximum:
                        break
                # ``aiter_bytes`` rend le corps déjà décompressé : on retire les en-têtes de
                # codage, sinon httpx décompresserait une seconde fois (DecodingError).
                entetes = [
                    (cle, valeur)
                    for cle, valeur in reponse.headers.multi_items()
                    if cle.lower() not in _ENTETES_DE_CODAGE
                ]
                return httpx.Response(
                    reponse.status_code,
                    headers=entetes,
                    content=b"".join(morceaux)[:maximum],
                    request=reponse.request,
                )
        except httpx.TimeoutException as exc:
            raise ErreurTemporaire(f"Délai dépassé pour {url}.") from exc
        except httpx.HTTPError as exc:
            raise ErreurTemporaire(f"Erreur réseau pour {url} : {exc}.") from exc
    raise ErreurPermanente(f"Trop de redirections depuis {url}.")


class _ResultatsDuckDuckGo(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.resultats: list[dict[str, str]] = []
        self._champ: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            lien = a.get("href") or ""
            cible = parse_qs(urlsplit(lien).query).get("uddg", [lien])[0]
            self.resultats.append({"titre": "", "url": cible, "extrait": ""})
            self._champ = "titre"
        elif tag in ("a", "div", "td") and "result__snippet" in classes and self.resultats:
            self._champ = "extrait"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("a", "div", "td"):
            self._champ = None

    def handle_data(self, data: str) -> None:
        if self._champ and self.resultats:
            self.resultats[-1][self._champ] += data


def lire_resultats_duckduckgo(html: str) -> list[dict[str, str]]:
    analyseur = _ResultatsDuckDuckGo()
    analyseur.feed(html)
    return [
        {k: " ".join(v.split()) for k, v in r.items()}
        for r in analyseur.resultats
        if r["url"].startswith(("http://", "https://")) and "duckduckgo.com/y.js" not in r["url"]
    ]


class _OutilWeb(OutilBase):
    CATEGORIES = (C.RESEAU,)

    def _client(self, config: ConfigWeb) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=config.delai_s,
            follow_redirects=False,
            headers={"User-Agent": AGENT_UTILISATEUR, "Accept-Language": "fr,en;q=0.8"},
        )

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        """Lecture seule : après une panne, on relance simplement."""
        return str(await self.executer(parametres, contexte))


class ChercherWeb(_OutilWeb):
    NOM = "chercher_web"
    DESCRIPTION = "Cherche sur le web ; rend titres, adresses et extraits des premiers résultats."
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "requete": {"type": "string"},
            "resultats_max": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        "required": ["requete"],
    }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        requete = self.texte(parametres, "requete")
        config = self.r.config().web
        maximum = self.entier(parametres, "resultats_max", config.resultats_max, 1, 20)
        try:
            async with self._client(config) as client:
                if config.moteur == "searxng":
                    if not config.searxng_url:
                        raise ErreurPermanente("SearXNG choisi sans « searxng_url » (outils.yaml).")
                    url = httpx.URL(
                        config.searxng_url.rstrip("/") + "/search",
                        params={"q": requete, "format": "json"},
                    )
                    reponse = await client.get(url)
                    if reponse.status_code != 200:
                        raise ErreurTemporaire(f"Moteur de recherche : HTTP {reponse.status_code}.")
                    resultats = [
                        {"titre": r.get("title", ""), "url": r.get("url", ""),
                         "extrait": r.get("content", "")}
                        for r in reponse.json().get("results", [])
                    ]  # fmt: skip
                else:
                    reponse = await client.post(
                        "https://html.duckduckgo.com/html/", data={"q": requete, "kl": "fr-fr"}
                    )
                    if reponse.status_code != 200:
                        raise ErreurTemporaire(f"Moteur de recherche : HTTP {reponse.status_code}.")
                    resultats = lire_resultats_duckduckgo(reponse.text)
        except httpx.HTTPError as exc:
            raise ErreurTemporaire(f"Moteur de recherche injoignable : {exc}") from exc
        lignes = [
            f"{i}. {r['titre']}\n   {r['url']}\n   {r['extrait']}"
            for i, r in enumerate(resultats[:maximum], 1)
        ]
        return baliser("web", "\n".join(lignes) or "Aucun résultat.", requete=requete)


class LirePage(_OutilWeb):
    NOM = "lire_page"
    DESCRIPTION = (
        "Lit une page web (HTML converti en Markdown) ou un document en ligne (PDF, "
        "bureautique). Adresses publiques seulement."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"url": {"type": "string"}},
        "required": ["url"],
    }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        from estran.modules.rag.bureautique import TYPES_BUREAUTIQUES
        from estran.modules.rag.extraction import decoder, extraire, html_vers_markdown

        url = self.texte(parametres, "url")
        config = self.r.config().web
        async with self._client(config) as client:
            reponse = await obtenir(client, url, config)
        if reponse.status_code >= 400:
            raise ErreurPermanente(f"HTTP {reponse.status_code} pour {url}.")
        type_mime = reponse.headers.get("content-type", "").split(";")[0].strip().lower()
        contenu = reponse.content
        texte: str | None
        if "html" in type_mime:
            brut = decoder(contenu)
            texte = html_vers_markdown(brut) if brut is not None else None
        else:
            extension = urlsplit(str(reponse.url)).path.rsplit(".", 1)[-1].lower()
            nature = "pdf" if type_mime == "application/pdf" else extension
            if nature in TYPES_BUREAUTIQUES:
                extrait = await asyncio.to_thread(extraire, contenu, nature)
                texte = extrait[0] if extrait else None
            else:
                texte = decoder(contenu)
        if texte is None:
            raise ErreurPermanente(f"Contenu illisible ({type_mime or 'type inconnu'}).")
        return baliser("web", texte.strip(), url=str(reponse.url), type=type_mime or "inconnu")

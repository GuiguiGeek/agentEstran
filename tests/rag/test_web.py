"""Connecteur web : parcours, politesse, requêtes conditionnelles, changements (étape 3.6)."""

from __future__ import annotations

import asyncio
import http.server
import threading
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path

import pytest
from fabriques import pdf
from test_pipeline import FauxEmbedder

from estran.interfaces import Connecteur
from estran.modules.rag.connecteurs import CREE, MODIFIE, SUPPRIME
from estran.modules.rag.pipeline import MoteurRag
from estran.modules.rag.web import ConnecteurWeb, ReponseWeb, extraire_liens, recuperer_http

HTML = {"Content-Type": "text/html; charset=utf-8"}


def tout[T](iterateur: AsyncIterator[T]) -> list[T]:
    async def lire() -> list[T]:
        return [e async for e in iterateur]

    return asyncio.run(lire())


class FauxSite:
    """Pages servies par URL ; ETag = version de la page ; journal des requêtes."""

    def __init__(self) -> None:
        self.pages: dict[str, tuple[dict[str, str], bytes]] = {}
        self.requetes: list[tuple[str, dict[str, str]]] = []
        self.pannes: set[str] = set()

    def page(self, url: str, corps: str, entetes: Mapping[str, str] = HTML) -> None:
        version = str(hash(corps) & 0xFFFF)
        self.pages[url] = ({**entetes, "ETag": version}, corps.encode())

    def __call__(self, url: str, entetes: Mapping[str, str]) -> ReponseWeb:
        self.requetes.append((url, dict(entetes)))
        if url in self.pannes:
            return ReponseWeb(503, {}, b"", url)
        if url not in self.pages:
            return ReponseWeb(404, {}, b"", url)
        reponse_entetes, contenu = self.pages[url]
        if entetes.get("If-None-Match") == reponse_entetes["ETag"]:
            return ReponseWeb(304, reponse_entetes, b"", url)
        return ReponseWeb(200, reponse_entetes, contenu, url)


@pytest.fixture
def site() -> FauxSite:
    s = FauxSite()
    s.page(
        "https://doc.ex/robots.txt",
        "User-agent: *\nDisallow: /prive/\n",
        {"Content-Type": "text/plain"},
    )
    s.page(
        "https://doc.ex/",
        '<h1>Accueil</h1><a href="/guide">Guide</a> <a href="/prive/x">P</a>'
        '<a href="https://ailleurs.ex/">A</a><a href="logo.png">L</a><a href="/rapport.pdf">R</a>',
    )
    s.page(
        "https://doc.ex/guide", '<h1>Guide</h1><p>Les marées.</p><a href="/guide/avance#s">Plus</a>'
    )
    s.page(
        "https://doc.ex/guide/avance",
        '<h1>Avancé</h1><p>Profondeur 2.</p><a href="/trop-loin">X</a>',
    )
    s.page("https://doc.ex/trop-loin", "<p>Profondeur 3</p>")
    s.page("https://doc.ex/prive/x", "<p>Interdit par robots.txt</p>")
    s.pages["https://doc.ex/rapport.pdf"] = (
        {"Content-Type": "application/pdf", "ETag": "1"},
        pdf(["Rapport annuel"]),
    )
    return s  # fmt: skip


def connecteur(site: FauxSite, **options: object) -> ConnecteurWeb:
    return ConnecteurWeb(["https://doc.ex/"], recuperer=site, attendre=lambda d: None,
                         delai=0, **options)  # type: ignore[arg-type]  # fmt: skip


def test_parcours_perimetre_profondeur_et_robots(site: FauxSite) -> None:
    c = connecteur(site)
    assert isinstance(c, Connecteur)
    changements = tout(c.detecter_changements())
    assert sorted(changements) == [
        ("https://doc.ex/", CREE), ("https://doc.ex/guide", CREE),
        ("https://doc.ex/guide/avance", CREE), ("https://doc.ex/rapport.pdf", CREE),
    ]  # fmt: skip
    demandees = [u for u, _ in site.requetes]
    assert "https://doc.ex/prive/x" not in demandees  # robots.txt
    assert "https://doc.ex/trop-loin" not in demandees  # profondeur 2
    assert not any("ailleurs" in u or "logo" in u for u in demandees)
    assert all(e["User-Agent"].startswith("EstranRAG") for _, e in site.requetes)
    assert c.type_document("https://doc.ex/rapport.pdf") == "pdf"
    assert c.type_document("https://doc.ex/guide") == "html"
    assert b"Les mar" in asyncio.run(c.lire("https://doc.ex/guide"))
    assert len(tout(c.lister())) == 4


def test_requetes_conditionnelles_changements_et_suppressions(site: FauxSite) -> None:
    c = connecteur(site)
    tout(c.detecter_changements())
    site.requetes.clear()
    assert tout(c.detecter_changements()) == []
    guide = next(e for u, e in site.requetes if u == "https://doc.ex/guide")
    assert "If-None-Match" in guide

    site.page("https://doc.ex/guide", "<h1>Guide</h1><p>Nouvelle version.</p>")
    site.pannes.add("https://doc.ex/rapport.pdf")
    changements = sorted(tout(c.detecter_changements()))
    # « avance » n'est plus lié : supprimée ; le PDF en panne passagère est gardé.
    assert changements == [
        ("https://doc.ex/guide", MODIFIE), ("https://doc.ex/guide/avance", SUPPRIME)
    ]  # fmt: skip
    assert "https://doc.ex/rapport.pdf" in c.etat


def test_plafond_de_pages_sans_suppression_abusive(site: FauxSite) -> None:
    c = connecteur(site)
    tout(c.detecter_changements())
    c.pages_max = 1
    assert tout(c.detecter_changements()) == []
    assert len(c.etat) == 4


def test_liens_et_nofollow() -> None:
    html = (
        '<base href="/docs/"><a href="a.html#t">a</a><a href="mailto:x@y">m</a>'
        '<a href="b" rel="nofollow">'
    )
    assert extraire_liens(html, "https://ex.org/index") == ["https://ex.org/docs/a.html"]
    assert (
        extraire_liens('<meta name="robots" content="nofollow"><a href="/x">', "https://e/") == []
    )


def test_indexation_d_un_site(tmp_path: Path, site: FauxSite) -> None:
    moteur = MoteurRag(tmp_path / "rag.db", FauxEmbedder())
    bilan = asyncio.run(moteur.indexer("doc", connecteur(site)))
    assert bilan.documents == 4 and not bilan.ignores
    resultats = asyncio.run(moteur.rechercher("rapport annuel", 1))
    assert resultats[0].portion.chemin == "https://doc.ex/rapport.pdf"
    assert resultats[0].portion.titres == ["Page 1"]
    # Redémarrage : l'état du site est repris, rien n'est retraité.
    site.requetes.clear()
    assert asyncio.run(moteur.indexer("doc", connecteur(site))).portions_nouvelles == 0


@pytest.fixture
def serveur(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    (tmp_path / "index.html").write_text(
        '<h1>Local</h1><a href="page.html">p</a>', encoding="utf-8"
    )
    (tmp_path / "page.html").write_text("<p>Page locale.</p>", encoding="utf-8")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")

    class Gestionnaire(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a: object, **k: object) -> None:
            super().__init__(*a, directory=str(tmp_path), **k)  # type: ignore[arg-type]

        def log_message(self, *a: object) -> None:
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
    fil = threading.Thread(target=httpd.serve_forever, daemon=True)
    fil.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    httpd.shutdown()


def test_vrai_serveur_http(serveur: str) -> None:
    c = ConnecteurWeb([serveur + "index.html"], delai=0, bloquer_adresses_privees=False)
    assert sorted(u for u, _ in tout(c.detecter_changements())) == [
        serveur + "index.html", serveur + "page.html"
    ]  # fmt: skip
    # SimpleHTTPRequestHandler gère If-Modified-Since : deuxième passage sans changement.
    assert tout(c.detecter_changements()) == []
    assert (
        recuperer_http(serveur + "absente.html", {}, bloquer_adresses_privees=False).statut == 404
    )


def test_anti_ssrf_et_redirection_hors_perimetre(serveur: str) -> None:
    with pytest.raises(OSError, match="privée"):
        recuperer_http(serveur + "index.html", {})

    # Redirection vers un autre domaine ignorée par ConnecteurWeb.
    def redirige(url: str, entetes: object) -> ReponseWeb:
        return ReponseWeb(
            200, {"Content-Type": "text/html"}, b"<h1>Autre</h1>", "https://ailleurs.ex/page"
        )

    c = ConnecteurWeb(
        ["https://doc.ex/"], delai=0, respecter_robots=False, recuperer=redirige
    )
    assert tout(c.detecter_changements()) == []


def test_chercher_web_capture_erreurs_http_en_erreur_temporaire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from estran.core.outils import ConfigOutils, ConfigWeb
    from estran.interfaces.erreurs import ErreurTemporaire
    from estran.modules.outils.base import RessourcesOutils
    from estran.modules.outils.web import ChercherWeb

    def repondre_503(requete: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="indisponible")

    def repondre_erreur(requete: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refusé", request=requete)

    for transport in (httpx.MockTransport(repondre_503), httpx.MockTransport(repondre_erreur)):
        cfg = ConfigOutils(web=ConfigWeb(moteur="searxng", searxng_url="https://search.ex"))
        res = RessourcesOutils(
            agent="a", dossier_agent=tmp_path, config=lambda c=cfg: c, systeme="linux"
        )
        outil = ChercherWeb(res)
        monkeypatch.setattr(
            outil, "_client", lambda _c, t=transport: httpx.AsyncClient(transport=t)
        )
        with pytest.raises(ErreurTemporaire):
            asyncio.run(outil.executer({"requete": "estran"}, {}))

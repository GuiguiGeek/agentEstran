"""EF-OUT-03 : outils de fichiers, d'exécution, web et internes."""

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any

import httpx
import pytest

from estran.core.politique import ConfigPolitique, PolitiqueConfigurable
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import Carte, DecisionApprobation, EtatCarte
from estran.modules.outils import (
    ChercherFichiers,
    CreerCarte,
    EcrireFichier,
    ExecuterCode,
    ExecuterCommande,
    LireFichier,
    LirePage,
    ListerCartes,
    ListerDossier,
    NotifierProprietaire,
    RessourcesOutils,
    SupprimerFichier,
)
from estran.modules.outils import web as module_web

CTX = {"agent": "principal", "projet": "web", "carte": "C1", "titre": "Refaire le site"}


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def test_lire_ecrire_lister_chercher_supprimer(ressources: RessourcesOutils) -> None:
    lu = run(LireFichier(ressources).executer({"chemin": "docs/note.md", "premiere_ligne": 2}, CTX))
    assert '<donnees source="fichier" chemin="docs/note.md" lignes="2-3 sur 3">' in lu
    assert "2  ligne deux" in lu

    ecrire = EcrireFichier(ressources)
    assert "écrit" in run(ecrire.executer({"chemin": "site/index.html", "contenu": "<p>"}, CTX))
    run(ecrire.executer({"chemin": "site/index.html", "contenu": "!", "mode": "ajouter"}, CTX))
    assert (
        ressources.config().projets["web"].dossiers[0].chemin / "index.html"
    ).read_text() == "<p>!"
    run(ecrire.executer({"chemin": "brouillon/a.txt", "contenu": "x"}, CTX))
    assert (ressources.dossier_travail("web") / "brouillon" / "a.txt").read_text() == "x"
    with pytest.raises(ErreurPermanente, match="lecture seule"):
        run(ecrire.executer({"chemin": "docs/note.md", "contenu": "x"}, CTX))
    # Un autre projet ne voit pas le dossier « site » (« site/x » y serait dans son travail).
    site = ressources.config().projets["web"].dossiers[0].chemin
    with pytest.raises(ErreurPermanente, match="hors des dossiers"):
        run(
            ecrire.executer({"chemin": str(site / "x"), "contenu": "x"}, {**CTX, "projet": "autre"})
        )

    racines = run(ListerDossier(ressources).executer({}, CTX))
    assert "travail (lecture et écriture" in racines and "docs (lecture seule)" in racines
    assert "index.html" in run(ListerDossier(ressources).executer({"chemin": "site"}, CTX))

    trouve = run(ChercherFichiers(ressources).executer({"chemin": "docs", "texte": "deux"}, CTX))
    assert "docs/note.md:2: ligne deux" in trouve
    assert "a.txt" in run(ChercherFichiers(ressources).executer({"motif": "*.txt"}, CTX))

    supprimer = SupprimerFichier(ressources)
    run(supprimer.executer({"chemin": "brouillon/a.txt"}, CTX))
    assert run(supprimer.verifier({"chemin": "brouillon/a.txt"}, CTX)) is not None


def test_verification_apres_panne_de_l_ecriture(ressources: RessourcesOutils) -> None:
    ecrire = EcrireFichier(ressources)
    parametres = {"chemin": "f.txt", "contenu": "v2"}
    assert run(ecrire.verifier(parametres, CTX)) is None
    run(ecrire.executer(parametres, CTX))
    assert "déjà à jour" in str(run(ecrire.verifier(parametres, CTX)))


def test_mode_restreint_exige_l_approbation(ressources: RessourcesOutils) -> None:
    fiche = ExecuterCommande(ressources).decrire()
    assert fiche["approbation_requise"] is True and fiche["categories"] == ["execution"]

    # Même si la politique autorise l'exécution, l'outil sans isolation passe par l'humain.
    config = ConfigPolitique.model_validate(
        {"regles": {"execution": "autorise"}, "controleur": {"actif": False}}
    )
    politique = PolitiqueConfigurable(config)
    action = {
        "outil": "executer_commande",
        "categories": ["execution"],
        "approbation_requise": True,
    }
    evaluation = run(politique.evaluer(action, CTX))
    assert evaluation.decision is DecisionApprobation.A_APPROUVER
    assert "isolation" in evaluation.motif
    sans = run(politique.evaluer({**action, "approbation_requise": False}, CTX))
    assert sans.decision is DecisionApprobation.AUTORISE


@pytest.mark.skipif(sys.platform == "win32", reason="sh absent sous Windows")
def test_executer_commande_et_code_en_mode_restreint(ressources: RessourcesOutils) -> None:
    sortie = run(ExecuterCommande(ressources).executer({"commande": "echo bonjour; exit 3"}, CTX))
    assert "code de sortie 3" in sortie and "bonjour" in sortie
    assert '<donnees source="sortie_standard"' in sortie
    code = run(ExecuterCode(ressources).executer({"code": "print(6 * 7)"}, CTX))
    assert "42" in code and "code de sortie 0" in code
    with pytest.raises(ErreurPermanente):
        run(ExecuterCode(ressources).executer({"code": "x", "langage": "cobol"}, CTX))


# --- Web --------------------------------------------------------------------------------------

DDG = """
<div class="result"><a class="result__a"
 href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexemple.org%2Fa&amp;rut=x">Titre <b>A</b></a>
<a class="result__snippet" href="#">Extrait   A</a></div>
<div class="result"><a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Pub</a></div>
"""


def test_resultats_duckduckgo() -> None:
    assert module_web.lire_resultats_duckduckgo(DDG) == [
        {"titre": "Titre A", "url": "https://exemple.org/a", "extrait": "Extrait A"}
    ]


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "http://127.0.0.1:8765/api", "http://10.0.0.1/", "http://[::1]/"]
)
def test_adresses_locales_refusees(url: str) -> None:
    with pytest.raises(ErreurPermanente, match="refusée"):
        run(module_web.verifier_adresse(url))


def test_lire_page_suit_les_redirections_en_les_verifiant(
    ressources: RessourcesOutils, monkeypatch: pytest.MonkeyPatch
) -> None:
    def repondre(requete: httpx.Request) -> httpx.Response:
        if requete.url.path == "/depart":
            return httpx.Response(302, headers={"location": "/page"})
        if requete.url.path == "/page":
            return httpx.Response(200, headers={"content-type": "text/html"},
                                  text="<h1>Titre</h1><p>Texte</p>")  # fmt: skip
        return httpx.Response(302, headers={"location": "http://127.0.0.1/"})

    verifiees: list[str] = []

    async def verifier(url: str, bloquer: bool = True) -> None:
        verifiees.append(url)
        if "127.0.0.1" in url:
            raise ErreurPermanente("Adresse refusée : locale.")

    monkeypatch.setattr(module_web, "verifier_adresse", verifier)
    outil = LirePage(ressources)
    monkeypatch.setattr(
        outil, "_client",
        lambda config: httpx.AsyncClient(transport=httpx.MockTransport(repondre)),
    )  # fmt: skip
    texte = run(outil.executer({"url": "https://exemple.org/depart"}, CTX))
    assert "# Titre" in texte and 'url="https://exemple.org/page"' in texte
    assert verifiees == ["https://exemple.org/depart", "https://exemple.org/page"]
    with pytest.raises(ErreurPermanente, match="refusée"):
        run(outil.executer({"url": "https://exemple.org/piege"}, CTX))


@pytest.mark.parametrize("codage", ["gzip", "deflate"])
def test_lire_page_contenu_compresse(
    ressources: RessourcesOutils, monkeypatch: pytest.MonkeyPatch, codage: str
) -> None:
    """Presque tous les sites compressent : le corps ne doit être décompressé qu'une fois."""
    import gzip
    import zlib

    html = "<h1>Titre</h1><p>Texte compressé</p>".encode()
    corps = gzip.compress(html) if codage == "gzip" else zlib.compress(html)

    def repondre(_requete: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8", "content-encoding": codage},
            content=corps,
        )

    async def verifier(url: str, bloquer: bool = True) -> None:
        return None

    monkeypatch.setattr(module_web, "verifier_adresse", verifier)
    outil = LirePage(ressources)
    monkeypatch.setattr(
        outil, "_client",
        lambda config: httpx.AsyncClient(transport=httpx.MockTransport(repondre)),
    )  # fmt: skip
    texte = run(outil.executer({"url": "https://exemple.org/page"}, CTX))
    assert "# Titre" in texte and "Texte compressé" in texte


# --- Internes ---------------------------------------------------------------------------------


class FauxKanban:
    def __init__(self) -> None:
        self.cartes: list[Carte] = [Carte(id="C1", projet="web", titre="Refaire le site")]

    async def creer(self, carte: Carte) -> str:
        self.cartes.append(carte.model_copy(update={"id": f"C{len(self.cartes) + 1}"}))
        return self.cartes[-1].id

    async def lister(self, projet: str | None = None, etat: EtatCarte | None = None) -> list[Carte]:
        return [c for c in self.cartes if (projet is None or c.projet == projet)
                and (etat is None or c.etat is etat)]  # fmt: skip


class FauxCanal:
    nom = "telegram"

    def __init__(self) -> None:
        self.envoyes: list[str] = []

    async def envoyer(self, texte: str) -> None:
        self.envoyes.append(texte)


def test_kanban_et_notification(ressources: RessourcesOutils) -> None:
    kanban, canal = FauxKanban(), FauxCanal()
    ressources.kanban = kanban  # type: ignore[assignment]
    ressources.canal = canal  # type: ignore[assignment]
    cree = run(
        CreerCarte(ressources).executer(
            {"titre": "Optimiser les images", "criteres": ["< 200 ko"]}, CTX
        )
    )
    assert "C2" in cree
    assert kanban.cartes[-1].parent == "C1" and kanban.cartes[-1].auteur == "principal"
    liste = run(ListerCartes(ressources).executer({}, CTX))
    assert "C2 [a_faire] P3 Optimiser les images (parent C1)" in liste
    run(NotifierProprietaire(ressources).executer({"texte": "Site en ligne."}, CTX))
    assert canal.envoyes == ["[principal] Refaire le site : Site en ligne."]


class FauxBus:
    def __init__(self) -> None:
        self.envois: list[tuple[list[str], str, dict[str, Any]]] = []

    async def envoyer_direct(self, destinataires: Any, contenu: str, **champs: Any) -> Any:
        self.envois.append((list(destinataires), contenu, champs))
        return type("Message", (), {"id": "M1"})()


def test_message_direct_a_un_agent(ressources: RessourcesOutils) -> None:
    from estran.modules.outils import EnvoyerMessageAgent

    bus = FauxBus()
    ressources.bus = bus
    texte = run(
        EnvoyerMessageAgent(ressources).executer(
            {"destinataire": "veilleur", "texte": "Salut"}, CTX
        )
    )
    assert texte == "Message envoyé (M1)."
    assert bus.envois == [(["veilleur"], "Salut", {"meta": {"projet": "web", "carte": "C1"}})]

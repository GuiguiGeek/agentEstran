"""ADR 0071 : déclencheur « github » (issues étiquetées d'auteurs autorisés)."""

import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from estran.core.planification import ConfigPlanification, Planificateur
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import Acteur, EtatCarte
from estran.modules.planification import IssuesGitHub, RegistrePlanificationSQLite

sys.path.insert(0, str(Path(__file__).parent))
from test_planificateur import AGENT, Horloge, Monde, run

from estran.modules.controle import RegistreConsommationSQLite
from estran.persistance import DossierDonnees, initialiser

DEPOT = "moi/projet"


@pytest.fixture
def monde(tmp_path: Path) -> Iterator[Monde]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [AGENT])
    horloge = Horloge()
    m = Monde(
        d, RegistrePlanificationSQLite(d.commun_db, horloge=horloge),
        RegistreConsommationSQLite(d.commun_db, horloge=horloge), {}, horloge,
    )  # fmt: skip
    yield m
    m.registre.fermer()
    m.consommation.fermer()
    for k in m.kanbans.values():
        k.fermer()


@dataclass
class FauxGitHub:
    """Source d'issues en mémoire : ``issues`` à servir, ``commentaires`` publiés."""

    ouvertes: list[dict[str, Any]] = field(default_factory=list)
    commentaires: list[tuple[int, str]] = field(default_factory=list)
    releves: int = 0

    async def issues(self, depot: str, etiquette: str, jeton: str) -> list[dict[str, Any]]:
        assert (depot, etiquette, jeton) == (DEPOT, "estran", "jeton")
        self.releves += 1
        return list(self.ouvertes)

    async def commenter(self, depot: str, numero: int, texte: str, jeton: str) -> None:
        self.commentaires.append((numero, texte))


def issue(numero: int, auteur: str = "GuiguiGeek", **champs: Any) -> dict[str, Any]:
    return {
        "numero": numero, "titre": f"Tâche {numero}", "texte": f"Faire la tâche {numero}.",
        "auteur": auteur, "url": f"https://github.com/{DEPOT}/issues/{numero}",
    } | champs  # fmt: skip


def declencheur(**champs: Any) -> dict[str, Any]:
    return {
        "type": "github", "agent": AGENT, "depot": DEPOT, "auteurs": ["guiguigeek"],
        "secret": "jeton_github",
        "carte": {"projet": "estran", "titre": "#{donnees.numero} {donnees.titre}",
                  "description": "{donnees.texte}\n\nIssue : {donnees.url}"},
    } | champs  # fmt: skip


def planificateur(monde: Monde, source: FauxGitHub, resultats: dict[str, str] | None = None,
                  **champs: Any) -> Planificateur:  # fmt: skip
    p = monde.planificateur({"issues": declencheur(**champs)}, secrets={"jeton_github": "jeton"})

    async def lire_resultat(agent: str, carte: str) -> str | None:
        return (resultats or {}).get(carte)

    p._issues = source
    p._lire_resultat = lire_resultat
    return p


def test_issue_autorisee_devient_carte_puis_recoit_le_resultat(monde: Monde) -> None:
    source = FauxGitHub([issue(7), issue(8, auteur="inconnu")])
    resultats: dict[str, str] = {}
    p = planificateur(monde, source, resultats)
    run(p.tic())
    cartes = monde.cartes()
    assert [c.titre for c in cartes] == ["#7 Tâche 7"]  # l'issue d'un inconnu est ignorée
    carte = cartes[0]
    assert carte.description.startswith("Faire la tâche 7.\n\nIssue : https://github.com/")
    assert source.commentaires == [
        (7, f"Pris en charge par Estran : carte `{carte.id}` de l'agent {AGENT}. "
            "Le résultat sera publié ici.")
    ]  # fmt: skip

    # Relève suivante avant l'intervalle : rien ; après : pas de seconde carte.
    run(p.tic())
    assert source.releves == 1
    monde.horloge.avancer(minutes=6)
    run(p.tic())
    assert source.releves == 2 and len(monde.cartes()) == 1 and len(source.commentaires) == 1

    resultats[carte.id] = "Fait : voir https://github.com/moi/projet/pull/9"
    run(monde.kanban(AGENT).transitionner(carte.id, EtatCarte.ANNULE, acteur=Acteur.PROPRIETAIRE))
    monde.horloge.avancer(minutes=6)
    run(p.tic())
    numero, texte = source.commentaires[-1]
    assert numero == 7 and f"Carte `{carte.id}` annulée." in texte and "pull/9" in texte
    monde.horloge.avancer(minutes=6)
    run(p.tic())
    assert len(source.commentaires) == 2  # résultat publié une seule fois


def test_definition_changee_ne_recree_pas_les_cartes(monde: Monde) -> None:
    source = FauxGitHub([issue(1)])
    run(planificateur(monde, source).tic())
    p = planificateur(monde, source, etiquette="estran", intervalle="10m")
    run(p.tic())
    assert len(monde.cartes()) == 1


def test_inactif_ne_cree_rien(monde: Monde) -> None:
    source = FauxGitHub([issue(1)])
    run(planificateur(monde, source, actif=False).tic())
    assert monde.cartes() == []


def test_issue_longue_conservee_sans_troncature_ni_duplication(monde: Monde) -> None:
    texte_long = "Cahier des charges détaillé.\n" + ("ligne de spécification 0123456789\n" * 80)
    assert len(texte_long) > 2500
    titre_long = "Titre très long " + ("x" * 250)
    source = FauxGitHub([issue(74, titre=titre_long, texte=texte_long)])
    run(planificateur(monde, source).tic())
    (carte,) = monde.cartes()
    # Le texte intégral est présent une seule fois (pas tronqué à 500 ni dupliqué dans le JSON).
    assert texte_long.rstrip() in carte.description
    assert carte.description.count(texte_long.rstrip()) == 1
    bloc_json = json.loads(carte.description.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert "texte" not in bloc_json
    assert bloc_json["numero"] == 74
    # Le titre reste borné.
    assert len(carte.titre) <= 200
    assert len(carte.titre) < len(titre_long)


def test_configuration() -> None:
    ConfigPlanification.model_validate({"declencheurs": {"i": declencheur()}})
    for manque in ("auteurs", "secret", "depot"):
        brut = declencheur()
        del brut[manque]
        with pytest.raises(ValidationError, match=manque):
            ConfigPlanification.model_validate({"declencheurs": {"i": brut}})
    with pytest.raises(ValidationError):
        ConfigPlanification.model_validate(
            {"declencheurs": {"i": declencheur(depot="https://github.com/moi/projet")}}
        )


def test_client_api_github() -> None:
    requetes: list[httpx.Request] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        requetes.append(requete)
        if requete.method == "GET":
            return httpx.Response(200, json=[
                {"number": 3, "title": "T", "body": None, "user": {"login": "GuiguiGeek"},
                 "html_url": "https://github.com/moi/projet/issues/3"},
                {"number": 4, "title": "PR", "pull_request": {}, "user": {"login": "x"}},
            ])  # fmt: skip
        if requete.url.path.endswith("/5/comments"):
            return httpx.Response(403, json={"message": "non"})
        return httpx.Response(201, json={"id": 1})

    source = IssuesGitHub(lambda: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    issues = run(source.issues(DEPOT, "estran", "jeton"))
    assert issues == [{"numero": 3, "titre": "T", "texte": "", "auteur": "GuiguiGeek",
                       "url": "https://github.com/moi/projet/issues/3"}]  # fmt: skip
    assert requetes[0].url.params["labels"] == "estran"
    assert requetes[0].headers["Authorization"] == "Bearer jeton"
    run(source.commenter(DEPOT, 3, "Bonjour", "jeton"))
    assert json.loads(requetes[-1].content) == {"body": "Bonjour"}
    with pytest.raises(ErreurConfiguration, match="Issues"):
        run(source.commenter(DEPOT, 5, "x", "jeton"))


def test_client_api_github_limites_de_debit() -> None:
    """Issue 123 : un 403 de limitation est passager, pas une erreur de configuration."""
    reponses = {
        "/secondaire": httpx.Response(403, headers={"Retry-After": "60"}, json={"message": "x"}),
        "/primaire": httpx.Response(
            403, headers={"X-RateLimit-Remaining": "0"}, json={"message": "API rate limit exceeded"}
        ),
        "/message": httpx.Response(
            403, json={"message": "You have exceeded a secondary rate limit"}
        ),
        "/trop": httpx.Response(429),
        "/droits": httpx.Response(403, json={"message": "Resource not accessible"}),
    }

    def repondre(requete: httpx.Request) -> httpx.Response:
        return reponses[requete.url.path.removeprefix("/repos/moi")]

    source = IssuesGitHub(lambda: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    for chemin in ("/secondaire", "/primaire", "/message", "/trop"):
        with pytest.raises(ErreurTemporaire, match="limite de débit"):
            run(source._appel("GET", f"/repos/moi{chemin}", "jeton"))
    with pytest.raises(ErreurConfiguration, match="Issues"):
        run(source._appel("GET", "/repos/moi/droits", "jeton"))


def test_client_api_github_lit_toutes_les_pages() -> None:
    pages: list[str] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        page = int(requete.url.params["page"])
        pages.append(requete.url.params["page"])
        nombre = 100 if page < 3 else 7
        debut = (page - 1) * 100
        return httpx.Response(200, json=[
            {"number": debut + i, "title": "T", "user": {"login": "a"}} for i in range(nombre)
        ])  # fmt: skip

    source = IssuesGitHub(lambda: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    issues = run(source.issues(DEPOT, "estran", "jeton"))
    assert pages == ["1", "2", "3"]
    assert [i["numero"] for i in issues] == list(range(207))

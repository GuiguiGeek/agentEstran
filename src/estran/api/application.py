"""Application FastAPI : API locale et interface web (étape 1.8, ET-UI-01).

Routes, toutes sous ``/api`` sauf les fichiers :

- ``GET /api/etat`` : superviseur et agents ;
- ``GET /api/agents/{agent}/kanban``, ``POST …/cartes``, ``POST …/cartes/{id}/transition`` ;
- ``POST /api/demandes/proposer`` : agent et carte proposés pour une demande en langage
  courant (ADR 0059, voir :mod:`estran.api.demandes`) ; ``POST /api/demandes`` et
  ``…/executer`` : réponse et actions proposées puis exécutées (ADR 0073, voir
  :mod:`estran.api.pilotage`) ;
- ``POST /api/agents/{agent}/commandes`` : suspendre, reprendre, message (superviseur requis) ;
- ``POST /api/agents``, ``POST /api/agents/{agent}/cloner``, ``PUT …/suspension``,
  ``DELETE /api/agents/{agent}`` : créer, cloner, suspendre ou reprendre durablement, et
  mettre à la corbeille un agent (EF-AGT-05, ADR 0036 ; superviseur requis) ;
- ``GET /api/journal`` : derniers spans de télémétrie ;
- ``/api/debogage/*`` : journaux de débogage filtrables, niveaux à chaud, fichiers, export et
  erreurs de l'interface (ADR 0054, voir :mod:`estran.api.debogage`) ;
- ``GET|POST /api/sauvegardes``, ``GET /api/sauvegardes/comparer`` : lister, créer un point
  nommé, comparer deux points (EF-SAV-03, EF-SAV-04 ; ajouté par la recette 1.10) ;
- ``GET|PUT|DELETE /api/depot``, ``POST /api/depot/synchroniser``, ``POST /api/depot/cle`` :
  dépôt distant du dépôt d'état, fréquence d'envoi et phrase de récupération (EF-VER-07,
  ADR 0041) ;
- ``GET /api/planification``, ``POST …/{nom}/declencher`` : tâches planifiées (étape 4.6) ;
- monitoring (lot 5, ADR 0034, 0035) : ``GET /api/machine``, ``GET /api/couts``,
  ``GET /api/alertes``, ``POST /api/alertes/{id}/acquitter``, ``GET /api/propositions`` ;
- vues détaillées (lot 5, ADR 0037), toutes filtrables (``minutes``, ``agent``, ``projet``,
  ``carte``, ``module``) : ``GET /api/vues/carte``, ``/chronologie``, ``/contexte``,
  ``/routage``, ``/memoire``, ``/rag``, ``/kanban``, ``/inter-agents`` ; ``GET
  /api/traces/{id}`` (cascade) ; ``GET /api/agents/{agent}/cartes/{id}/recus`` (EF-TDB-06) ;
- ``/api/client/*`` : programmes clients munis d'un jeton (créer une carte, la suivre,
  l'annuler) ; ``/api/jetons-api`` : gestion de ces jetons (ADR 0096, voir
  :mod:`estran.api.clients`) ;
- ``GET /api/flux`` : flux SSE (état, journal, kanban, alertes) pour l'actualisation en
  direct ;
- ``GET|PUT /api/interface``, ``GET /api/theme.css`` : apparence (thèmes et réglages) ;
- ``/polices/…`` : polices de lisibilité embarquées (ET-THM-06) ;
- le reste : l'application monopage construite dans ``estran/api/statique``.

Sécurité (ET-SEC-06, ET-SEC-07) :

- authentification par mot de passe et cookie de session (ADR 0038), sauf
  ``api.authentification: false`` ; ``/api/session`` pour s'y connecter ;

- écoute sur l'interface de bouclage uniquement (contrôlé au lancement) ;
- en-tête ``Host`` limité aux noms locaux, contre le rebond DNS ;
- toute requête qui modifie quelque chose exige l'en-tête ``X-Estran: 1`` et, si le
  navigateur l'envoie, une ``Origin`` locale : une page tierce ne peut ni l'envoyer sans
  pré-vérification CORS, que l'API ne satisfait jamais ;
- politique de sécurité du contenu stricte (aucun script hors de l'origine).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import mimetypes
import sqlite3
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.staticfiles import StaticFiles

from estran import __version__
from estran.api import vues
from estran.api.acces_distant import COOKIE_INVITATION
from estran.api.assistant import CHEMIN_CODE, CHEMINS_INSTALLATION, ajouter_routes_assistant
from estran.api.authentification import (
    COOKIE,
    MotDePasseFaible,
    TropDEssais,
    cookie_securise,
)
from estran.api.bureau import (
    EN_TETE_BUREAU,
    PREFIXE_BUREAU,
    ajouter_routes_bureau,
    jeton_valide,
)
from estran.api.clients import ajouter_routes_clients, est_route_client, registre_jetons
from estran.api.conversations import ajouter_routes_conversations
from estran.api.debogage import ajouter_routes_debogage
from estran.api.demandes import ajouter_routes_demandes
from estran.api.donnees import (
    LIBELLES_ETATS,
    ContexteApi,
    carte_vers_dict,
    projets_de_la_bible,
)
from estran.api.emplacement import ajouter_routes_emplacement
from estran.api.monitoring import alerte_vers_dict, couts, est_proposition, serie_machine
from estran.api.pilotage import ajouter_routes_pilotage
from estran.api.taches import ajouter_routes_taches
from estran.api.telephone import (
    EN_TETE_FUNNEL,
    ajouter_routes_telephone,
    controler_requete_tailnet,
)
from estran.api.voix import ajouter_routes_voix
from estran.core.evenements import signaler
from estran.core.liaison import TypeMessage
from estran.core.planification import avec_sources, duree
from estran.interfaces.erreurs import (
    CarteIntrouvable,
    ConflitConcurrent,
    DependanceCyclique,
    ErreurConfiguration,
    ErreurPermanente,
    TransitionInterdite,
)
from estran.interfaces.types import Carte, EtatCarte, ModeValidation, StatutEvenement
from estran.persistance.moteur import connecter_lecture_seule
from estran.themes.catalogue import ErreurTheme
from estran.themes.compilateur import compiler_css
from estran.themes.modele import ConfigInterface
from estran.themes.polices import DOSSIER_POLICES, regles_font_face

__all__ = ["DOSSIER_STATIQUE", "EN_TETE_REQUETE", "creer_application", "erreur_expliquee"]

journal_api = logging.getLogger("estran.api")
journal_client = logging.getLogger("estran.interface.client")

# Sous Windows, Python lit les types MIME dans le registre, où « .js » vaut parfois
# « text/plain » : avec « nosniff », le navigateur refuserait alors les modules de l'interface.
for _type, _extension in (
    ("text/javascript", ".js"),
    ("text/javascript", ".mjs"),
    ("text/css", ".css"),
    ("image/svg+xml", ".svg"),
    ("font/woff2", ".woff2"),
    ("application/json", ".json"),
):
    mimetypes.add_type(_type, _extension)

DOSSIER_STATIQUE = Path(__file__).resolve().parent / "statique"
EN_TETE_REQUETE = "x-estran"
HOTES_LOCAUX = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})
METHODES_SURES = frozenset({"GET", "HEAD", "OPTIONS"})
#: Fichiers de l'application installable servis à la racine (ADR 0097).
FICHIERS_RACINE = {
    "manifest.webmanifest": "application/manifest+json",
    "sw.js": "text/javascript",
    "hors-ligne.html": "text/html; charset=utf-8",
}
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class EssaiRag(BaseModel):
    """Requête d'essai du RAG depuis le tableau de bord (EF-RAG-12)."""

    agent: str = Field(min_length=1, max_length=100)
    requete: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=8, ge=1, le=30)
    source: str | None = Field(default=None, max_length=200)


class NouvelleEpopee(BaseModel):
    projet: str = Field(min_length=1, max_length=200)
    titre: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=20_000)
    dependances: list[str] = Field(default_factory=list, max_length=50)


class Rattachement(BaseModel):
    """Épopée d'une carte ; ``None`` la détache."""

    epopee: str | None = Field(default=None, max_length=26)


class NouvelleCarte(BaseModel):
    projet: str = Field(min_length=1, max_length=200)
    titre: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=20_000)
    priorite: int = Field(default=3, ge=1, le=5)
    criteres: list[str] = Field(default_factory=list)
    #: Réglages avancés de la fenêtre « Nouvelle carte » (ADR 0063).
    niveau: str | None = Field(default=None, max_length=100)
    budget: float | None = Field(default=None, ge=0)
    #: Délai relatif à la création : ``4h``, ``1j``, ``1sem``.
    echeance: str | None = Field(default=None, max_length=20)
    mode_validation: ModeValidation | None = None
    sources: list[str] = Field(default_factory=list, max_length=50)
    #: Épopée de rattachement (ADR 0093).
    epopee: str | None = Field(default=None, max_length=26)

    @field_validator("echeance")
    @classmethod
    def _echeance(cls, valeur: str | None) -> str | None:
        if valeur:
            duree(valeur)
        return valeur or None


class _SansCurateur:
    """L'interface ne rappelle jamais le modèle curateur : elle ne fait que trancher."""

    async def proposer(self, delta: dict[str, Any], voisins: Any = ()) -> list[Any]:
        raise ErreurPermanente("Pas de modèle curateur dans l'interface.")


class DecisionValidation(BaseModel):
    """Le propriétaire tranche une proposition du curateur (EF-MEM-05, ADR 0095)."""

    decision: Literal["accepter", "rejeter"]
    reponse: str | None = Field(default=None, max_length=2000)


#: Rejets récents montrés à côté de la file : citations inventées (ADR 0095).
REJETS_PREUVE_AFFICHES = 20


class OuvertureFichier(BaseModel):
    """Fichier produit à ouvrir sur la machine d'Estran (ADR 0084)."""

    chemin: str = Field(min_length=1, max_length=1024)
    #: « application » : avec l'application associée ; « dossier » : dans l'explorateur.
    mode: Literal["application", "dossier"] = "application"


#: Types servis tels quels dans la page (aperçu d'image) ; tout autre fichier est téléchargé.
TYPES_EN_LIGNE = {"image/png", "image/jpeg", "image/gif", "image/webp"}


class DemandeTransition(BaseModel):
    vers: EtatCarte
    motif: str | None = Field(default=None, max_length=2000)


class ReponseInterface(BaseModel):
    """Réponse du propriétaire à une demande d'approbation, depuis l'interface (EF-GUI-04)."""

    reponse: Literal["approuvee", "refusee", "modifiee", "repondue"]
    commentaire: str = Field(default="", max_length=4000)


class SaisieConfiguration(BaseModel):
    """Contenu d'un fichier de configuration saisi dans un formulaire (EF-GUI-03)."""

    valeur: dict[str, Any]


class InscriptionCle(BaseModel):
    """Réponse de ``navigator.credentials.create`` à garder (ADR 0050)."""

    nom: str = Field(default="", max_length=80)
    reponse: dict[str, Any]


class ConnexionCle(BaseModel):
    """Réponse de ``navigator.credentials.get`` (ADR 0050)."""

    reponse: dict[str, Any]


class MotDePasse(BaseModel):
    mot_de_passe: str = Field(min_length=1, max_length=1024)


class ChangementMotDePasse(BaseModel):
    ancien: str = Field(min_length=1, max_length=1024)
    nouveau: str = Field(min_length=1, max_length=1024)


#: Accessibles sans session : l'état de la session, la connexion, le thème de la page de
#: connexion ; le reste de l'API exige une session quand l'authentification est active.
CHEMINS_PUBLICS = frozenset({
    "/api/session", "/api/session/configurer", "/api/theme.css",
    "/api/session/cle/options", "/api/session/cle",
})  # fmt: skip


class NouveauPoint(BaseModel):
    nom: str = Field(min_length=1, max_length=80)


class EmpreintesAutorisees(BaseModel):
    """Faux positifs du scanner de secrets à lever (empreintes SHA-256, jamais les valeurs)."""

    empreintes: list[str] = Field(min_length=1, max_length=500)
    motif: str = Field(default="faux positif", max_length=120)


class LiaisonDepot(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    #: Vide : garder le jeton déjà rangé dans le coffre.
    jeton: str | None = Field(default=None, max_length=500)
    frequence: Literal["apres_point", "horaire", "quotidienne", "manuelle"] = "quotidienne"
    chiffrement: bool = True


def filtres_communs(
    minutes: int = Query(60, ge=1, le=60 * 24 * 90),
    agent: str | None = Query(None, max_length=63),
    projet: str | None = Query(None, max_length=200),
    carte: str | None = Query(None, max_length=64),
    module: str | None = Query(None, max_length=64),
) -> vues.Filtres:
    """Filtres communs des vues (EF-TDB-03)."""
    return vues.Filtres(
        minutes=minutes, agent=agent or None, projet=projet or None, carte=carte or None,
        module=module or None,
    )  # fmt: skip


FiltresVue = Annotated[vues.Filtres, Depends(filtres_communs)]


class NouvelAgent(BaseModel):
    nom: str = Field(min_length=1, max_length=63)
    #: Champs du profil (voir agents.yaml) ; absent : profil par défaut.
    profil: dict[str, Any] | None = None


class Clonage(BaseModel):
    nom: str = Field(min_length=1, max_length=63)
    avec_rag: bool = False


class Suspension(BaseModel):
    suspendu: bool
    motif: str = Field(default="", max_length=500)


class Commande(BaseModel):
    action: Literal["suspendre", "reprendre", "message"]
    texte: str | None = Field(default=None, max_length=20_000)


def _nom_hote(hote: str) -> str:
    if hote.startswith("["):
        return hote.split("]")[0] + "]"
    return hote.rsplit(":", 1)[0] if hote.count(":") == 1 else hote


def erreur_expliquee(
    statut: int, message: str, causes: list[tuple[str, str]], detail: str | None = None
) -> HTTPException:
    """Erreur avec ses causes possibles et une résolution pour chacune (ADR 0053)."""
    return HTTPException(
        statut,
        {
            "message": message,
            "causes": [{"cause": c, "resolution": r} for c, r in causes],
            "detail": detail,
        },
    )


class ErreurInterface(BaseModel):
    """Erreur JavaScript remontée par l'interface pour le journal (ADR 0053)."""

    message: str = Field(max_length=2000)
    page: str = Field(default="", max_length=300)
    pile: str | None = Field(default=None, max_length=8000)


def _erreur(statut: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=statut)


def _controle_acces(contexte: ContexteApi, request: Request) -> Response | None:
    """Session (ADR 0038), premier écran sans session et invitation réseau (ADR 0043)."""
    chemin = request.url.path
    if not chemin.startswith("/api/"):
        return None
    distant = contexte.distant
    if (
        distant is not None
        and not contexte.requete_locale(request)
        and chemin not in {"/api/session", CHEMIN_CODE, "/api/assistant", "/api/theme.css"}
        and not distant.invitation_valide(request.cookies.get(COOKIE_INVITATION))
        and not contexte.session_valide(request)
    ):
        return _erreur(401, "Code d'accès requis : saisissez le code affiché sur la machine.")
    acces = contexte.acces
    if acces is None or chemin in CHEMINS_PUBLICS or chemin in {CHEMIN_CODE, "/api/assistant"}:
        return None
    if acces.valider(request.cookies.get(COOKIE)):
        return None
    if not acces.configure and chemin in CHEMINS_INSTALLATION:
        # Premier lancement : affichage et langue réglables avant le mot de passe (EF-THM-11).
        return None
    return _erreur(401, "Session requise : connectez-vous.")


def creer_application(contexte: ContexteApi) -> FastAPI:
    app = FastAPI(
        title="Estran : API locale",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    @app.exception_handler(Exception)
    async def erreur_inattendue(request: Request, exc: Exception) -> JSONResponse:
        """Toute panne non prévue : message lisible, causes et détail, et trace au journal."""
        journal_api.exception("Erreur inattendue sur %s %s", request.method, request.url.path)
        signaler(
            "api.erreur",
            statut=StatutEvenement.ERREUR,
            chemin=request.url.path,
            erreur=f"{type(exc).__name__}: {exc}"[:500],
        )
        return JSONResponse(
            {
                "detail": {
                    "message": f"Le cœur a rencontré une erreur inattendue ({type(exc).__name__}).",
                    "causes": [
                        {
                            "cause": "Un défaut du cœur sur cette opération.",
                            "resolution": "Réessayez ; si l'erreur revient, ouvrez "
                            "la page Débogage (niveau ERROR, avec la pile d'appels) ou "
                            "consultez journaux/superviseur.log pour trouver l'origine.",
                        },
                        {
                            "cause": "Une base de données verrouillée ou un disque plein.",
                            "resolution": "Vérifiez l'espace disque libre (page Machine), puis "
                            "réessayez.",
                        },
                    ],
                    "detail": f"{type(exc).__name__}: {exc}"[:600],
                }
            },
            status_code=500,
        )

    @app.middleware("http")
    async def securite(
        request: Request, suivant: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.headers.get(EN_TETE_FUNNEL):
            # Relayée par Tailscale Funnel : vient d'Internet, jamais admise, même avec un
            # jeton d'API (ADR 0097).
            return _erreur(403, "Accès depuis Internet refusé.")
        if est_route_client(request.url.path):
            # Programmes clients (ADR 0096) : le jeton porteur est la seule clé. Ni cookie, ni
            # contrôle de l'hôte (un client distant passe par un mandataire TLS qui garde son
            # nom) : une page piégée ne connaît pas le jeton et ne peut pas l'ajouter sans
            # pré-vérification CORS, que l'API ne satisfait jamais.
            jeton = await asyncio.to_thread(
                registre_jetons(contexte).verifier, request.headers.get("authorization")
            )
            if jeton is None:
                return JSONResponse(
                    {"detail": "Jeton d'API manquant, inconnu ou retiré."}, status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )  # fmt: skip
            request.state.jeton_api = jeton
            reponse = await suivant(request)
            reponse.headers.setdefault("Cache-Control", "no-store")
            reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
            return reponse
        distant = contexte.distant
        hotes = distant.hotes if distant is not None else HOTES_LOCAUX
        telephone = contexte.telephone
        nom_tailnet = telephone.nom_publie if telephone is not None else None
        if nom_tailnet:
            hotes = hotes | {nom_tailnet}
        hote = _nom_hote(request.headers.get("host", "")).lower()
        if hote not in hotes:
            return _erreur(421, "Hôte refusé : l'API locale ne répond qu'aux noms locaux.")
        if nom_tailnet and hote == nom_tailnet:
            refus_tailnet = controler_requete_tailnet(contexte, request)
            if refus_tailnet is not None:
                return refus_tailnet
        if request.method not in METHODES_SURES:
            if request.headers.get(EN_TETE_REQUETE) != "1":
                return _erreur(403, "Requête refusée : en-tête X-Estran manquant.")
            origine = request.headers.get("origin")
            if origine and _nom_hote(urlsplit(origine).netloc).lower() not in hotes:
                return _erreur(403, "Requête refusée : origine étrangère.")
        chemin = request.url.path
        if chemin.startswith(PREFIXE_BUREAU):
            # Application de bureau : jeton de <racine>/bureau.jeton, jamais de cookie (ADR 0044).
            if not jeton_valide(contexte.jeton_bureau, request.headers.get(EN_TETE_BUREAU)):
                return _erreur(401, "Jeton de l'application de bureau requis.")
        else:
            refus = _controle_acces(contexte, request)
            if refus is not None:
                return refus
        reponse = await suivant(request)
        reponse.headers.setdefault("Content-Security-Policy", CSP)
        reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
        reponse.headers.setdefault("Referrer-Policy", "no-referrer")
        reponse.headers.setdefault("X-Frame-Options", "DENY")
        return reponse

    ajouter_routes_assistant(app, contexte)
    ajouter_routes_debogage(app, contexte)
    pilotage = ajouter_routes_pilotage(app, contexte, ajouter_routes_demandes(app, contexte))
    ajouter_routes_conversations(app, contexte, pilotage)
    ajouter_routes_taches(app, contexte)
    ajouter_routes_voix(app, contexte)
    ajouter_routes_emplacement(app, contexte)
    ajouter_routes_telephone(app, contexte)
    ajouter_routes_clients(app, contexte)

    def agent_connu(agent: str) -> str:
        try:
            return contexte.verifier_agent(agent)
        except KeyError:
            raise HTTPException(404, f"Agent inconnu : {agent}") from None

    # --- État ----------------------------------------------------------------------------

    # --- Session (EF-TDB-07, ADR 0038) -----------------------------------------------------

    def poser_cookie(request: Request, reponse: Response, jeton: str) -> None:
        assert contexte.acces is not None
        reponse.set_cookie(
            COOKIE, jeton, max_age=contexte.acces.duree_cookie(), httponly=True,
            samesite="strict", secure=cookie_securise(request), path="/",
        )  # fmt: skip

    def tentative(action: Callable[[], str], request: Request, reponse: Response) -> dict[str, Any]:
        try:
            jeton = action()
        except TropDEssais as exc:
            raise HTTPException(
                429, str(exc), headers={"Retry-After": str(int(exc.attente) + 1)}
            ) from None
        except MotDePasseFaible as exc:
            raise HTTPException(422, f"Mot de passe trop faible : {exc}") from None
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        poser_cookie(request, reponse, jeton)
        return {"connecte": True}

    @app.get("/api/session")
    async def session(request: Request) -> dict[str, Any]:
        acces = contexte.acces
        if acces is None:
            return {"authentification": False, "configure": True, "connecte": True}
        return {
            "authentification": True,
            "configure": acces.configure,
            "connecte": acces.valider(request.cookies.get(COOKIE)),
        }

    @app.post("/api/session")
    async def connecter(donnees: MotDePasse, request: Request, reponse: Response) -> dict[str, Any]:
        acces = contexte.acces
        if acces is None:
            return {"connecte": True}
        return await asyncio.to_thread(
            tentative, lambda: acces.connecter(donnees.mot_de_passe), request, reponse
        )

    @app.post("/api/session/configurer")
    async def configurer(
        donnees: MotDePasse, request: Request, reponse: Response
    ) -> dict[str, Any]:
        acces = contexte.acces
        if acces is None:
            raise HTTPException(404, "Authentification désactivée.")
        return await asyncio.to_thread(
            tentative, lambda: acces.configurer(donnees.mot_de_passe), request, reponse
        )

    @app.post("/api/session/changer")
    async def changer(
        donnees: ChangementMotDePasse, request: Request, reponse: Response
    ) -> dict[str, Any]:
        acces = contexte.acces
        if acces is None:
            raise HTTPException(404, "Authentification désactivée.")
        jeton = request.cookies.get(COOKIE)
        return await asyncio.to_thread(
            tentative,
            lambda: acces.changer(jeton, donnees.ancien, donnees.nouveau),
            request,
            reponse,
        )

    # --- Clés d'accès WebAuthn (ET-SEC-07, ADR 0050) ------------------------------------

    def ceremonie(request: Request) -> tuple[Any, str, str]:
        """Gardien, origine et identifiant de site d'une cérémonie WebAuthn."""
        import ipaddress

        acces = contexte.acces
        if acces is None:
            raise HTTPException(404, "Authentification désactivée.")
        origine = request.headers.get("origin") or ""
        parties = urlsplit(origine)
        hote = parties.hostname or ""
        try:
            ipaddress.ip_address(hote)
            adresse_ip = True
        except ValueError:
            adresse_ip = False
        port = f":{parties.port}" if parties.port else ""
        if not hote or adresse_ip:
            raise erreur_expliquee(
                409,
                "Les clés d'accès demandent une adresse nommée, pas une adresse IP.",
                [
                    (
                        "L'interface est ouverte par http://127.0.0.1 : les navigateurs "
                        "refusent les clés d'accès sur une adresse IP.",
                        f"Ouvrez http://localhost{port}/ (même cœur, même mot de passe). "
                        "L'application de bureau l'ouvre déjà ainsi depuis cette version.",
                    ),
                ],
            )
        if parties.scheme != "https" and hote != "localhost":
            raise erreur_expliquee(
                409,
                "Les clés d'accès demandent HTTPS hors de localhost.",
                [
                    (
                        "L'interface est ouverte depuis un autre appareil, en HTTP.",
                        "Ouvrez-la sur la machine d'Estran par http://localhost, ou depuis "
                        "l'autre appareil par un tunnel SSH (ssh -L 8765:127.0.0.1:8765 "
                        "machine) puis http://localhost:8765/. Le mot de passe reste "
                        "utilisable partout.",
                    ),
                ],
            )
        return acces, origine, hote

    def refus_cle(action: Callable[[], Any]) -> Any:
        from estran.api.webauthn import ErreurWebAuthn

        try:
            return action()
        except ErreurWebAuthn as exc:
            raise HTTPException(400, f"Clé d'accès refusée : {exc}.") from None
        except TropDEssais as exc:
            raise HTTPException(
                429, str(exc), headers={"Retry-After": str(int(exc.attente) + 1)}
            ) from None
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None

    @app.get("/api/session/cles")
    async def cles_acces() -> dict[str, Any]:
        if contexte.acces is None:
            return {"cles": []}
        return {"cles": await asyncio.to_thread(contexte.acces.cles)}

    @app.post("/api/session/cles/options")
    async def options_inscription(request: Request) -> dict[str, Any]:
        acces, _, rp_id = ceremonie(request)
        jeton = request.cookies.get(COOKIE)
        return refus_cle(lambda: acces.options_inscription(jeton, rp_id))  # type: ignore[no-any-return]

    @app.post("/api/session/cles", status_code=201)
    async def inscrire_cle(demande: InscriptionCle, request: Request) -> dict[str, Any]:
        acces, origine, rp_id = ceremonie(request)
        jeton = request.cookies.get(COOKIE)
        return await asyncio.to_thread(
            refus_cle,
            lambda: acces.inscrire_cle(jeton, demande.nom, demande.reponse, origine, rp_id),
        )

    @app.delete("/api/session/cles/{identifiant}")
    async def retirer_cle(identifiant: str, request: Request) -> dict[str, Any]:
        acces, _, _ = ceremonie(request)
        jeton = request.cookies.get(COOKIE)
        if not refus_cle(lambda: acces.retirer_cle(jeton, identifiant)):
            raise HTTPException(404, "Clé d'accès introuvable.")
        return {"retiree": identifiant}

    @app.post("/api/session/cle/options")
    async def options_connexion(request: Request) -> dict[str, Any]:
        acces, _, rp_id = ceremonie(request)
        return refus_cle(lambda: acces.options_connexion(rp_id))  # type: ignore[no-any-return]

    @app.post("/api/session/cle")
    async def connecter_cle(
        demande: ConnexionCle, request: Request, reponse: Response
    ) -> dict[str, Any]:
        acces, origine, rp_id = ceremonie(request)
        jeton = await asyncio.to_thread(
            refus_cle, lambda: acces.connecter_cle(demande.reponse, origine, rp_id)
        )
        poser_cookie(request, reponse, jeton)
        return {"connecte": True}

    @app.delete("/api/session")
    async def deconnecter(request: Request, reponse: Response) -> dict[str, Any]:
        if contexte.acces is not None:
            contexte.acces.deconnecter(request.cookies.get(COOKIE))
        reponse.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return {"connecte": False}

    @app.get("/api/etat")
    async def etat() -> dict[str, Any]:
        return await asyncio.to_thread(contexte.etat)

    # --- Kanban --------------------------------------------------------------------------

    @app.get("/api/agents/{agent}/kanban")
    async def kanban(agent: str, projet: str | None = None) -> dict[str, Any]:
        agent_connu(agent)
        cartes = await contexte.kanban(agent).lister(projet=projet)
        # Livrable visible sur les cartes conclues (ADR 0057).
        conclues = [c.id for c in cartes if c.etat in (EtatCarte.TERMINE, EtatCarte.BLOQUE)]
        livrables = await asyncio.to_thread(
            vues.livrables_cartes, contexte.dossier, agent, conclues[-200:]
        )
        # Carte simplifiée : ce qui se passe en une ligne, fichiers produits (ADR 0083, 0084).
        resumes = await asyncio.to_thread(vues.resumes_cartes, contexte.dossier, agent, cartes)
        donnees_cartes = []
        for c in cartes:
            d = carte_vers_dict(c)
            if c.id in livrables:
                d["livrable"] = livrables[c.id]
            d["conversation"] = vues.a_une_conversation(c)
            d.update(resumes[c.id])
            donnees_cartes.append(d)
        return {
            "agent": agent,
            # Borne visible des tentatives d'une carte : la première, plus les escalades.
            "tentatives_max": 1 + await asyncio.to_thread(_plafond_escalades, contexte.config),
            "etats": [{"id": e.value, "libelle": LIBELLES_ETATS[e]} for e in EtatCarte],
            "projets": sorted({c.projet for c in cartes}),
            "cartes": donnees_cartes,
            # Statut et avancement calculés à partir des cartes (ADR 0093).
            "epopees": [
                {**e.model_dump(mode="json"), "avancement": e.avancement}
                for e in await contexte.kanban(agent).lister_epopees(projet)
            ],
        }

    @app.post("/api/agents/{agent}/epopees", status_code=201)
    async def creer_epopee(agent: str, nouvelle: NouvelleEpopee) -> dict[str, Any]:
        from estran.interfaces.types import Epopee

        agent_connu(agent)
        tableau = contexte.kanban(agent)
        try:
            id_epopee = await tableau.creer_epopee(
                Epopee(projet=nouvelle.projet.strip(), titre=nouvelle.titre.strip(),
                       description=nouvelle.description, dependances=nouvelle.dependances)
            )  # fmt: skip
        except DependanceCyclique as exc:
            raise HTTPException(409, str(exc)) from None
        except ErreurPermanente as exc:
            raise HTTPException(422, str(exc)) from None
        return (await tableau.lire_epopee(id_epopee)).model_dump(mode="json")

    @app.post("/api/agents/{agent}/cartes/{id_carte}/epopee")
    async def rattacher_epopee(agent: str, id_carte: str, demande: Rattachement) -> dict[str, Any]:
        agent_connu(agent)
        try:
            carte = await contexte.kanban(agent).modifier(id_carte, {"epopee": demande.epopee})
        except CarteIntrouvable:
            raise HTTPException(404, "Carte introuvable.") from None
        except (TransitionInterdite, ConflitConcurrent) as exc:
            raise HTTPException(409, str(exc)) from None
        except ErreurPermanente as exc:
            raise HTTPException(422, str(exc)) from None
        return carte_vers_dict(carte)

    @app.post("/api/agents/{agent}/cartes", status_code=201)
    async def creer_carte(agent: str, nouvelle: NouvelleCarte) -> dict[str, Any]:
        agent_connu(agent)
        tableau = contexte.kanban(agent)
        criteres = [c.strip() for c in nouvelle.criteres if c.strip()]
        if nouvelle.epopee:
            try:
                await tableau.lire_epopee(nouvelle.epopee)
            except ErreurPermanente as exc:
                raise HTTPException(422, str(exc)) from None
        id_carte = await tableau.creer(
            Carte(
                projet=nouvelle.projet.strip(),
                titre=nouvelle.titre.strip(),
                description=avec_sources(nouvelle.description, nouvelle.sources),
                priorite=nouvelle.priorite,
                criteres=criteres,
                niveau=nouvelle.niveau or None,
                budget=nouvelle.budget,
                echeance=datetime.now(UTC) + duree(nouvelle.echeance)
                if nouvelle.echeance
                else None,
                mode_validation=nouvelle.mode_validation,
                epopee=nouvelle.epopee or None,
            )
        )
        return carte_vers_dict(await tableau.lire(id_carte))

    @app.post("/api/agents/{agent}/cartes/{id_carte}/transition")
    async def transitionner(
        agent: str, id_carte: str, demande: DemandeTransition
    ) -> dict[str, Any]:
        agent_connu(agent)
        try:
            carte = await contexte.kanban(agent).transitionner(
                id_carte, demande.vers, motif=demande.motif
            )
        except CarteIntrouvable:
            raise HTTPException(404, "Carte introuvable.") from None
        except (TransitionInterdite, ConflitConcurrent) as exc:
            raise HTTPException(409, str(exc)) from None
        return carte_vers_dict(carte)

    # --- Commandes aux agents ------------------------------------------------------------

    @app.post("/api/agents/{agent}/commandes", status_code=202)
    async def commander(agent: str, commande: Commande) -> dict[str, Any]:
        agent_connu(agent)
        if contexte.commander is None:
            raise HTTPException(
                503,
                "Commandes indisponibles : l'interface ne tourne pas dans le superviseur "
                "(lancer « estran superviseur »).",
            )
        champs: dict[str, Any] = {}
        if commande.action == "message":
            texte = (commande.texte or "").strip()
            if not texte:
                raise HTTPException(422, "Le message est vide.")
            champs["texte"] = texte
        type_ = TypeMessage(commande.action)
        if not await contexte.commander(agent, type_, champs):
            raise HTTPException(409, f"L'agent {agent} ne tourne pas en ce moment.")
        return {"agent": agent, "action": commande.action, "transmise": True}

    # --- Gestion des agents (EF-AGT-05) -------------------------------------------------

    def gestion() -> Any:
        if contexte.gestion is None:
            raise HTTPException(
                503,
                "Gestion des agents indisponible : l'interface ne tourne pas dans le "
                "superviseur (lancer « estran superviseur »).",
            )
        return contexte.gestion

    async def operation(action: Callable[[], Any]) -> Any:
        try:
            return await asyncio.to_thread(action)
        except ErreurConfiguration as exc:
            raise HTTPException(422, str(exc)) from None
        except ErreurPermanente as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/api/agents", status_code=201)
    async def creer_agent(demande: NouvelAgent) -> dict[str, Any]:
        from estran.core.multi_agents import ProfilAgent

        try:
            profil = ProfilAgent.model_validate(demande.profil) if demande.profil else None
        except ValidationError as exc:
            raise HTTPException(422, str(exc)) from None
        cree = await operation(lambda: gestion().creer(demande.nom, profil))
        return {"nom": demande.nom, "profil": cree.model_dump(mode="json")}

    @app.post("/api/agents/{agent}/cloner", status_code=201)
    async def cloner_agent(agent: str, demande: Clonage) -> dict[str, Any]:
        cree = await operation(
            lambda: gestion().cloner(agent, demande.nom, avec_rag=demande.avec_rag)
        )
        return {"nom": demande.nom, "source": agent, "profil": cree.model_dump(mode="json")}

    @app.put("/api/agents/{agent}/suspension")
    async def suspendre_agent(agent: str, demande: Suspension) -> dict[str, Any]:
        g = gestion()
        if demande.suspendu:
            await operation(lambda: g.suspendre(agent, demande.motif))
        else:
            await operation(lambda: g.reprendre(agent))
        return {"agent": agent, "suspendu": demande.suspendu}

    @app.delete("/api/agents/{agent}")
    async def supprimer_agent(agent: str) -> dict[str, Any]:
        corbeille = await operation(lambda: gestion().supprimer(agent))
        return {"agent": agent, "corbeille": str(corbeille)}

    # --- Planification (étape 4.6) -------------------------------------------------------

    @app.get("/api/planification")
    async def planification() -> dict[str, Any]:
        """Tâches planifiées avec leur coût mensuel estimé (EF-BUD-05)."""
        if contexte.planification is None:
            return {"disponible": False, "declencheurs": []}
        return {"disponible": True, "declencheurs": await contexte.planification.tableau()}

    @app.post("/api/planification/{nom}/declencher", status_code=202)
    async def declencher(nom: str, donnees: dict[str, Any] | None = None) -> dict[str, Any]:
        if contexte.planification is None:
            raise HTTPException(503, "Planification gérée par le superviseur, arrêté.")
        try:
            entree = await contexte.planification.deposer(nom, "manuel", donnees or {})
        except ErreurConfiguration as exc:
            raise HTTPException(404, str(exc)) from None
        return {"entree": entree.id}

    # --- Monitoring (lot 5) ---------------------------------------------------------------

    @app.get("/api/machine")
    async def machine(minutes: int = Query(60, ge=5, le=60 * 24 * 30)) -> dict[str, Any]:
        """Relevés de la machine (EF-VIS-11), regroupés en 360 points au plus."""
        return await asyncio.to_thread(serie_machine, contexte.dossier.telemetrie_db, minutes)

    @app.get("/api/couts")
    async def couts_(jours: int = Query(14, ge=1, le=366)) -> dict[str, Any]:
        """Dépenses par jour et par modèle, totaux, et reste des budgets (EF-VIS-05)."""
        donnees = await asyncio.to_thread(couts, contexte.dossier.commun_db, jours)
        donnees["budgets"] = None
        if contexte.budgets is not None:
            donnees["budgets"] = [
                {
                    "portee": e.portee,
                    "cible": e.cible,
                    "periode": e.periode.value,
                    "mesure": e.mesure,
                    "consomme": round(e.consomme, 6),
                    "limite": e.limite,
                    "fraction": round(e.fraction, 4),
                    "libelle": e.libelle,
                }
                for e in await contexte.budgets.etats(tous=True)
            ]
        return donnees

    @app.get("/api/alertes")
    async def alertes(limite: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        """Alertes ouvertes et historique récent (EF-ALR-03)."""
        registre = contexte.registre_alertes()
        try:
            actives = await registre.actives()
            historique = await registre.historique(limite=limite)
        except Exception:  # base pas encore migrée (interface lancée seule, très tôt)
            actives, historique = [], []
        return {
            "acquittement_disponible": contexte.alertes is not None,
            "actives": [alerte_vers_dict(a) for a in actives],
            "historique": [alerte_vers_dict(a) for a in historique],
        }

    @app.post("/api/alertes/{id_alerte}/acquitter")
    async def acquitter(id_alerte: str) -> dict[str, Any]:
        if contexte.alertes is None:
            raise HTTPException(503, "Acquittement géré par le superviseur, arrêté.")
        try:
            alerte = await contexte.alertes.acquitter(id_alerte)
        except KeyError:
            raise HTTPException(404, "Alerte introuvable.") from None
        return alerte_vers_dict(alerte)

    @app.get("/api/propositions")
    async def propositions() -> dict[str, Any]:
        """Cartes proposées par la recherche proactive, en attente de décision (ADR 0033).

        Accepter = transition vers « À faire », refuser = vers « Annulé »."""
        resultat = []
        for agent in contexte.dossier.agents_existants():
            tableau = contexte.kanban(agent)
            bloquees = await tableau.lister(etat=EtatCarte.BLOQUE)
            parents: dict[str, str] = {}
            for carte in bloquees:
                if not est_proposition(carte):
                    continue
                donnees = carte_vers_dict(carte)
                donnees["agent"] = agent
                if carte.parent and carte.parent not in parents:
                    with contextlib.suppress(CarteIntrouvable):
                        parents[carte.parent] = (await tableau.lire(carte.parent)).titre
                donnees["rapport"] = parents.get(carte.parent or "")
                resultat.append(donnees)
        resultat.sort(key=lambda c: c.get("cree_le") or "", reverse=True)
        return {"propositions": resultat}

    @app.get("/api/menu")
    async def menu(limite: int = Query(5, ge=1, le=20)) -> dict[str, Any]:
        """Barre latérale (ADR 0064) : dernières demandes du propriétaire et budget du mois.

        Récents : cartes de premier niveau, hors propositions et cartes annulées, les plus
        récentes d'abord.
        Budget : plafond de coût mensuel de toute l'installation, ``None`` s'il n'y en a pas.
        Équipage (ADR 0083) : ce que fait chaque agent, ce qui vous attend d'abord."""
        recents: list[dict[str, Any]] = []
        equipage: list[dict[str, Any]] = []
        for agent in contexte.dossier.agents_existants():
            cartes = await contexte.kanban(agent).lister()
            equipage.append(await asyncio.to_thread(vues.equipier, contexte.dossier, agent, cartes))
            for carte in cartes:
                if (
                    carte.parent
                    or carte.auteur != "proprietaire"
                    or carte.etat is EtatCarte.ANNULE
                    or est_proposition(carte)
                ):
                    continue
                recents.append(
                    {
                        "agent": agent,
                        "id": carte.id,
                        "titre": carte.titre,
                        "etat": carte.etat.value,
                    }
                )
        # Identifiants ULID : l'ordre lexical suit l'heure de création.
        recents.sort(key=lambda c: c["id"], reverse=True)
        budget = None
        if contexte.budgets is not None:
            for e in await contexte.budgets.etats(tous=True):
                if e.portee == "global" and e.periode.value == "mois" and e.mesure == "cout":
                    budget = {"consomme": round(e.consomme, 2), "limite": e.limite}
                    break
        return {"recents": recents[:limite], "budget_mois": budget, "equipage": equipage}

    # --- Approbations depuis l'interface (EF-GUI-04, ADR 0048) ---------------------------

    @app.get("/api/approbations")
    async def approbations() -> dict[str, Any]:
        """Demandes en attente, de tous les agents, la plus ancienne d'abord."""
        demandes = await contexte.magasin("approbations").en_attente()
        return {"demandes": [d.model_dump(mode="json") for d in demandes]}

    @app.post("/api/approbations/{id_demande}")
    async def repondre_approbation(id_demande: str, reponse: ReponseInterface) -> dict[str, Any]:
        """Tranche la demande, remet la carte « En cours » et réveille l'agent."""
        from estran.core.interpellation import message_reponse
        from estran.interfaces.types import NatureDemande, ReponseApprobation

        if reponse.reponse == "modifiee" and not reponse.commentaire.strip():
            raise HTTPException(422, "Une modification demande une consigne pour l'agent.")
        existante = await contexte.magasin("approbations").lire(id_demande)
        if existante is None:
            raise HTTPException(404, "Demande introuvable.")
        question = existante.nature is NatureDemande.QUESTION
        if question != (reponse.reponse == "repondue"):
            raise HTTPException(
                422,
                "Une question se règle par une réponse écrite."
                if question
                else "Cette demande attend un accord ou un refus, pas une réponse.",
            )
        if question and not reponse.commentaire.strip():
            raise HTTPException(422, "Écrivez votre réponse pour l'agent.")
        try:
            demande = await contexte.magasin("approbations").repondre(
                id_demande, ReponseApprobation(reponse.reponse), auteur="proprietaire",
                canal="interface", commentaire=reponse.commentaire.strip(),
            )  # fmt: skip
        except KeyError:
            raise HTTPException(404, "Demande introuvable.") from None
        except ConflitConcurrent as exc:
            raise HTTPException(409, str(exc)) from None
        reveille = False
        if question:
            # Question non bloquante (ADR 0092) : la carte n'a pas quitté « En cours » ; la
            # réponse est remise à sa boucle comme un message du propriétaire.
            if contexte.commander is not None:
                reveille = await contexte.commander(
                    demande.agent, TypeMessage.MESSAGE,
                    {"texte": message_reponse(demande), "carte": demande.carte},
                )  # fmt: skip
            return {"demande": demande.model_dump(mode="json"), "agent_reveille": reveille}
        if demande.agent in contexte.dossier.agents_existants():
            tableau = contexte.kanban(demande.agent)
            with contextlib.suppress(CarteIntrouvable, ConflitConcurrent, TransitionInterdite):
                carte = await tableau.lire(demande.carte)
                if carte.etat is EtatCarte.EN_ATTENTE_APPROBATION:
                    await tableau.transitionner(
                        carte.id, EtatCarte.EN_COURS,
                        motif=f"Réponse à la demande {demande.id}.",
                    )  # fmt: skip
            if contexte.commander is not None:
                reveille = await contexte.commander(demande.agent, TypeMessage.REPRENDRE, {})
        return {"demande": demande.model_dump(mode="json"), "agent_reveille": reveille}

    # --- Bible, mémoire, sources et compétences (EF-QUA-03, EF-GUI-05, ADR 0048) ----------

    @app.get("/api/bible")
    async def bible(
        agent: str | None = None,
        projet: str | None = None,
        nature: Literal["decision", "action", "note"] | None = None,
        q: str | None = None,
        toutes: bool = False,
    ) -> dict[str, Any]:
        """Décisions, actions et notes d'un projet, retrouvables depuis le tableau de bord."""
        from estran.interfaces.types import NatureEntreeBible, StatutEntreeBible

        agents = contexte.dossier.agents_existants()
        choisi = agent or (agents[0] if agents else None)
        if choisi is None:
            return {"agents": [], "agent": None, "projets": [], "projet": None, "entrees": []}
        agent_connu(choisi)
        projets = await asyncio.to_thread(projets_de_la_bible, contexte.dossier.agent_db(choisi))
        projet_choisi = projet or (projets[0] if projets else None)
        entrees = []
        if projet_choisi is not None:
            magasin = contexte.magasin("bible", choisi)
            if q and q.strip():
                entrees = await magasin.chercher(
                    projet_choisi, q.strip(), actives_seulement=not toutes, k=200
                )
                if nature:
                    entrees = [e for e in entrees if e.nature.value == nature]
            else:
                entrees = await magasin.lister(
                    projet_choisi,
                    NatureEntreeBible(nature) if nature else None,
                    None if toutes else StatutEntreeBible.ACTIVE,
                    limite=500,
                )
                entrees.reverse()  # la plus récente d'abord
        return {
            "agents": agents, "agent": choisi, "projets": projets, "projet": projet_choisi,
            "entrees": [e.model_dump(mode="json") for e in entrees],
        }  # fmt: skip

    @app.get("/api/agents/{agent}/memoire")
    async def memoire(
        agent: str,
        etage: Literal["projet", "transprojet", "archive"] | None = None,
        nature: Literal["fait", "lecon"] | None = None,
    ) -> dict[str, Any]:
        from estran.interfaces.types import EtageMemoire, NatureSouvenir

        agent_connu(agent)
        souvenirs = await contexte.magasin("memoire", agent).lister(
            EtageMemoire(etage) if etage else None, None, None, 500,
            nature=NatureSouvenir(nature) if nature else None,
        )  # fmt: skip
        souvenirs.sort(key=lambda s: str(s.modifie_le or s.cree_le or ""), reverse=True)
        return {"agent": agent, "souvenirs": [s.model_dump(mode="json") for s in souvenirs]}

    @app.delete("/api/agents/{agent}/memoire/{id_souvenir}")
    async def supprimer_souvenir(agent: str, id_souvenir: str) -> dict[str, Any]:
        agent_connu(agent)
        magasin = contexte.magasin("memoire", agent)
        if await magasin.lire(id_souvenir) is None:
            raise HTTPException(404, "Souvenir introuvable.")
        await magasin.supprimer(id_souvenir)
        return {"agent": agent, "supprime": id_souvenir}

    def demande_vers_dict(d: Any) -> dict[str, Any]:
        e = d.element
        return {
            "id": d.id, "motif": d.motif, "statut": d.statut.value, "projet": d.projet,
            "souvenir": d.souvenir, "concernees": list(d.concernees), "boucle": d.boucle,
            "reponse": d.reponse, "cree_le": d.cree_le.isoformat() if d.cree_le else None,
            "destination": e.destination.value, "contenu": e.contenu,
            "confiance": e.confiance, "justification": e.justification,
            "preuves": list(e.preuves), "preuves_introuvables": list(e.preuves_introuvables),
        }  # fmt: skip

    @app.get("/api/agents/{agent}/memoire/validations")
    async def validations_memoire(agent: str) -> dict[str, Any]:
        """File de validation du curateur, et les derniers rejets faute de preuve (ADR 0095)."""
        from estran.interfaces.types import StatutValidation

        agent_connu(agent)
        journal = contexte.magasin("curation", agent)
        en_attente = await journal.demandes(StatutValidation.EN_ATTENTE)
        rejetees = await journal.demandes(StatutValidation.REJETEE, 200)
        rejets = [d for d in rejetees if d.motif == "preuve_introuvable"]
        rejets.sort(key=lambda d: str(d.cree_le or ""), reverse=True)
        return {
            "agent": agent,
            "en_attente": [demande_vers_dict(d) for d in en_attente],
            "rejets_preuve": [demande_vers_dict(d) for d in rejets[:REJETS_PREUVE_AFFICHES]],
        }

    @app.post("/api/agents/{agent}/memoire/validations/{id_demande}")
    async def decider_validation(
        agent: str, id_demande: str, decision: DecisionValidation
    ) -> dict[str, Any]:
        """Accepter ou refuser une proposition, comme ``estran memoire accepter|rejeter``."""
        from estran.core.curation import Curation

        agent_connu(agent)
        curation = Curation(
            _SansCurateur(), contexte.magasin("memoire", agent), contexte.magasin("bible", agent),
            contexte.magasin("curation", agent), agent=agent,
            competences=contexte.magasin("competences"),
        )  # fmt: skip
        try:
            if decision.decision == "accepter":
                demande = await curation.accepter(id_demande, decision.reponse)
            else:
                demande = await curation.rejeter(id_demande, decision.reponse)
        except ErreurPermanente as exc:
            raise HTTPException(409 if "déjà conclue" in str(exc) else 404, str(exc)) from None
        return demande_vers_dict(demande)

    @app.get("/api/rag/sources")
    async def sources_rag() -> dict[str, Any]:
        """Sources déclarées dans ``sources.yaml`` (EF-RAG-10)."""
        from estran.modules.rag.sources import charger as charger_sources

        try:
            fichier = await asyncio.to_thread(charger_sources, contexte.config)
        except ErreurConfiguration as exc:
            raise HTTPException(422, str(exc)) from None
        return {
            "sources": [
                {"agent": src.agent, "nom": src.nom, "type": src.type, "cible": str(src.cible),
                 "intervalle_minutes": src.intervalle}
                for src in fichier.sources
            ]
        }  # fmt: skip

    @app.delete("/api/agents/{agent}/rag/sources/{nom}")
    async def retirer_source_rag(agent: str, nom: str) -> dict[str, Any]:
        """Retire une source : sa déclaration et toutes ses portions indexées (EF-RAG-10)."""
        from estran.modules.rag.sources import retirer

        agent_connu(agent)
        declaree = await asyncio.to_thread(retirer, contexte.config, agent, nom)
        moteur = await asyncio.to_thread(contexte.ouvrir_moteur_rag, agent)
        portions = await moteur.retirer_source(nom) if moteur is not None else 0
        if not declaree and not portions:
            raise HTTPException(404, "Source introuvable.")
        return {"agent": agent, "source": nom, "declaration_retiree": declaree,
                "portions_retirees": portions}  # fmt: skip

    @app.get("/api/competences")
    async def competences() -> dict[str, Any]:
        """Compétences en service : partagées (annuaire, EF-AGT-06) et propres à chaque agent."""
        liste = await contexte.magasin("competences").lister()
        return {
            "competences": [
                c.model_dump(mode="json", exclude={"sources"})
                for c in sorted(liste, key=lambda c: (not c.partagee, c.nom))
            ]
        }

    # --- Configuration par formulaires (EF-GUI-03, ADR 0049) ------------------------------

    from estran.api import configuration as module_config

    def fichier_config(nom: str) -> str:
        if nom not in module_config.FICHIERS:
            raise HTTPException(404, f"Fichier de configuration inconnu : {nom}")
        return nom

    @app.get("/api/configuration")
    async def configuration() -> dict[str, Any]:
        return {
            "dossier": str(contexte.config),
            "fichiers": await asyncio.to_thread(module_config.lister, contexte.config),
        }

    @app.get("/api/configuration/{nom}")
    async def lire_configuration(nom: str) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
                module_config.decrire, contexte.config, fichier_config(nom)
            )
        except ErreurConfiguration as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/configuration/{nom}/valider")
    async def valider_configuration(nom: str, saisie: SaisieConfiguration) -> dict[str, Any]:
        erreurs = await asyncio.to_thread(
            module_config.valider_saisie, contexte.config, fichier_config(nom), saisie.valeur
        )
        return {"erreurs": erreurs}

    @app.put("/api/configuration/{nom}")
    async def enregistrer_configuration(nom: str, saisie: SaisieConfiguration) -> Response:
        try:
            resultat = await asyncio.to_thread(
                module_config.enregistrer, contexte.config, fichier_config(nom), saisie.valeur
            )
        except ErreurConfiguration as exc:
            raise HTTPException(422, str(exc)) from None
        if not resultat["enregistre"]:
            return JSONResponse(
                {"detail": "Configuration invalide : corrigez les champs signalés.", **resultat},
                status_code=422,
            )
        return JSONResponse(resultat)

    # --- Vues détaillées (lot 5, ADR 0037) ------------------------------------------------

    telemetrie = contexte.dossier.telemetrie_db

    @app.get("/api/vues/carte")
    async def vue_carte(f: FiltresVue) -> dict[str, Any]:
        """Carte des composants : état de chaque module et flux entre modules (EF-VIS-01)."""
        agents = {a["nom"]: a for a in contexte.etat()["agents"]}
        return await asyncio.to_thread(vues.carte_composants, telemetrie, agents, f)

    @app.get("/api/vues/chronologie")
    async def vue_chronologie(f: FiltresVue) -> dict[str, Any]:
        """Spans de la période, pour la chronologie (EF-VIS-02)."""
        return await asyncio.to_thread(vues.chronologie, telemetrie, f)

    @app.get("/api/traces/{id_trace}")
    async def trace(id_trace: str) -> dict[str, Any]:
        """Cascade d'une trace avec les attributs de chaque span (EF-VIS-03, EF-TDB-04)."""
        resultat = await asyncio.to_thread(vues.trace, telemetrie, id_trace[:64])
        if resultat is None:
            raise HTTPException(404, "Trace introuvable (purgée ou inconnue).")
        return resultat

    @app.get("/api/vues/contexte")
    async def vue_contexte(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_contexte, telemetrie, f)

    @app.get("/api/vues/routage")
    async def vue_routage(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_routage, telemetrie, f)

    @app.get("/api/vues/rag")
    async def vue_rag(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_rag, telemetrie, f)

    @app.post("/api/rag/essai")
    async def essai_rag(essai: EssaiRag) -> dict[str, Any]:
        """Teste une requête et montre ce que chaque niveau a apporté (EF-RAG-12)."""
        agent_connu(essai.agent)
        moteur = await asyncio.to_thread(contexte.ouvrir_moteur_rag, essai.agent)
        if moteur is None:
            raise HTTPException(
                409,
                "RAG indisponible pour cet agent : aucune source indexée ou modèle "
                "d'embedding absent (estran rag modele telecharger).",
            )
        debut = time.perf_counter()
        resultats = await moteur.rechercher(essai.requete, essai.k, source=essai.source)
        duree_ms = round((time.perf_counter() - debut) * 1000, 1)
        contributions = {niveau: 0 for niveau in ("vectoriel", "hashtags", "texte")}
        for r in resultats:
            for niveau in r.niveaux:
                contributions[niveau] = contributions.get(niveau, 0) + 1
        return {
            "duree_ms": duree_ms,
            "contributions": [{"niveau": n, "resultats": c} for n, c in contributions.items()],
            "resultats": [
                {
                    "rang": rang, "source": r.portion.source, "chemin": r.portion.chemin,
                    "titres": list(r.portion.titres), "score": round(r.score, 5),
                    "niveaux": list(r.niveaux), "extrait": r.portion.texte[:400],
                }
                for rang, r in enumerate(resultats, start=1)
            ],
        }  # fmt: skip

    @app.get("/api/vues/memoire")
    async def vue_memoire(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_memoire, contexte.dossier, f)

    @app.get("/api/vues/kanban")
    async def vue_kanban(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_kanban, contexte.dossier, f)

    @app.get("/api/vues/inter-agents")
    async def vue_inter_agents(f: FiltresVue) -> dict[str, Any]:
        return await asyncio.to_thread(vues.vue_inter_agents, contexte.dossier.commun_db, f)

    @app.get("/api/agents/{agent}/cartes/{id_carte}/recus")
    async def recus(agent: str, id_carte: str) -> dict[str, Any]:
        """Reçus des boucles d'une carte, du plus récent au plus ancien (EF-TDB-06)."""
        nom = agent_connu(agent)
        liste = await asyncio.to_thread(vues.recus_carte, contexte.dossier, nom, id_carte)
        return {"recus": liste}

    @app.get("/api/agents/{agent}/cartes/{id_carte}/detail")
    async def detail_carte(agent: str, id_carte: str) -> dict[str, Any]:
        """Tout ce que la carte a produit (ADR 0060) : boucles avec reçu et tours, actions,
        fichiers, notifications et demandes d'approbation."""
        nom = agent_connu(agent)
        try:
            carte = await contexte.kanban(nom).lire(id_carte)
        except CarteIntrouvable:
            raise HTTPException(404, "Carte introuvable.") from None
        detail = await asyncio.to_thread(vues.detail_carte, contexte.dossier, nom, id_carte)
        return {"carte": carte_vers_dict(carte), **detail}

    @app.get("/api/agents/{agent}/cartes/{id_carte}/fichier")
    async def fichier_carte(agent: str, id_carte: str, chemin: str) -> dict[str, Any]:
        """Contenu d'un fichier écrit par la carte (ADR 0060). Seuls les chemins que ses
        actions ont écrits sont servis, résolus dans les dossiers autorisés de l'agent."""
        nom = agent_connu(agent)
        try:
            carte = await contexte.kanban(nom).lire(id_carte)
        except CarteIntrouvable:
            raise HTTPException(404, "Carte introuvable.") from None
        try:
            return await asyncio.to_thread(
                vues.fichier_carte, contexte.dossier, contexte.config, nom, carte, chemin
            )
        except vues.FichierIndisponible as exc:
            raise HTTPException(exc.statut, str(exc)) from None

    async def fichier_produit(agent: str, id_carte: str, chemin: str) -> Path:
        nom = agent_connu(agent)
        try:
            carte = await contexte.kanban(nom).lire(id_carte)
        except CarteIntrouvable:
            raise HTTPException(404, "Carte introuvable.") from None
        try:
            return await asyncio.to_thread(
                vues.resoudre_fichier_carte, contexte.dossier, contexte.config, nom, carte, chemin
            )
        except vues.FichierIndisponible as exc:
            raise HTTPException(exc.statut, str(exc)) from None

    @app.get("/api/agents/{agent}/cartes/{id_carte}/fichier/brut")
    async def fichier_carte_brut(agent: str, id_carte: str, chemin: str) -> FileResponse:
        """Le fichier lui-même (ADR 0084) : image affichée dans l'aperçu, tout autre type
        proposé au téléchargement. Jamais interprété par le navigateur (nosniff, bac à sable)."""
        reel = await fichier_produit(agent, id_carte, chemin)
        type_mime = mimetypes.guess_type(reel.name)[0] or "application/octet-stream"
        en_ligne = type_mime in TYPES_EN_LIGNE
        return FileResponse(
            reel,
            media_type=type_mime if en_ligne else "application/octet-stream",
            filename=reel.name,
            content_disposition_type="inline" if en_ligne else "attachment",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/agents/{agent}/cartes/{id_carte}/fichier/ouvrir")
    async def fichier_carte_ouvrir(
        agent: str, id_carte: str, demande: OuvertureFichier
    ) -> dict[str, Any]:
        """Ouvre un fichier produit sur la machine d'Estran (ADR 0084) : avec l'application
        associée à son type, ou dans l'explorateur de fichiers, le fichier sélectionné."""
        from estran.api.emplacement import _plateforme
        from estran.modules.plateforme import emplacement as em

        reel = await fichier_produit(agent, id_carte, demande.chemin)
        action = em.ouvrir_fichier if demande.mode == "application" else em.montrer_fichier
        try:
            await asyncio.to_thread(action, reel, _plateforme(contexte).nom)
        except OSError as exc:
            raise HTTPException(500, f"Impossible d'ouvrir le fichier : {exc}") from None
        return {"ouvert": demande.chemin, "mode": demande.mode}

    # --- Journal -------------------------------------------------------------------------

    signalements: list[float] = []

    @app.post("/api/erreurs-interface", status_code=204)
    async def erreur_interface(erreur: ErreurInterface) -> Response:
        """Erreur de l'interface (page plantée, promesse oubliée) mise au journal du cœur."""
        instant = time.monotonic()
        signalements[:] = [t for t in signalements if instant - t < 60]
        if len(signalements) < 30:
            signalements.append(instant)
            # Page « Débogage », composant estran.interface.client, avec la pile (ADR 0054).
            journal_client.error(
                "Interface %s : %s", erreur.page or "#/", erreur.message,
                extra={"page": erreur.page, "pile_js": (erreur.pile or "")[:4000] or None},
            )  # fmt: skip
            signaler(
                "interface.erreur",
                statut=StatutEvenement.ERREUR,
                page=erreur.page,
                message=erreur.message,
                pile=(erreur.pile or "")[:4000],
            )
        return Response(status_code=204)

    @app.get("/api/journal")
    async def journal(
        limite: int = Query(100, ge=1, le=1000),
        agent: str | None = None,
        statut: str | None = None,
    ) -> dict[str, Any]:
        spans = await asyncio.to_thread(contexte.journal, limite=limite, agent=agent, statut=statut)
        return {"spans": spans}

    # --- Points de sauvegarde (EF-SAV-03, EF-SAV-04) -------------------------------------

    def service_points() -> Any:
        if contexte.points is None:
            raise HTTPException(503, "Points de sauvegarde indisponibles ici.")
        return contexte.points()

    def info_point(p: Any) -> dict[str, Any]:
        return {
            "id": p.id, "nom": p.nom, "type": p.type, "declencheur": p.declencheur,
            "cree_le": p.cree_le.isoformat(), "etiquette": p.etiquette, "commit": p.commit,
            "resume": p.resume, "agent": p.agent, "carte": p.carte,
        }  # fmt: skip

    @app.get("/api/sauvegardes")
    async def sauvegardes() -> dict[str, Any]:
        if contexte.points is None:
            return {"disponible": False, "points": [], "echec": None}
        service = service_points()
        points = await asyncio.to_thread(service.lister)
        echec = await asyncio.to_thread(service.dernier_echec)
        return {"disponible": True, "points": [info_point(p) for p in points], "echec": echec}

    @app.post("/api/sauvegardes/autoriser")
    async def autoriser_empreintes(autorisation: EmpreintesAutorisees) -> dict[str, Any]:
        """Lève des faux positifs : les empreintes vont dans ``.secrets-autorises`` (ADR 0058)."""
        service = service_points()
        try:
            ajoutees = await asyncio.to_thread(
                service.autoriser, autorisation.empreintes, autorisation.motif
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        signaler("sauvegarde.autorisation", empreintes=ajoutees)
        return {"ajoutees": ajoutees}

    @app.post("/api/sauvegardes", status_code=201)
    async def creer_point(nouveau: NouveauPoint) -> dict[str, Any]:
        service = service_points()
        try:
            r = await asyncio.to_thread(
                lambda: service.creer(nouveau.nom.strip(), type="manuel", declencheur="interface")
            )
        except Exception as exc:  # secret détecté, disque plein, dépôt verrouillé…
            raise HTTPException(409, f"Point non créé : {exc}") from exc
        return {
            "id": r.id, "nom": r.nom, "etiquette": r.etiquette, "commit": r.commit,
            "resume": r.resume, "pause_ms": round(r.duree_pause_ms, 1),
        }  # fmt: skip

    @app.get("/api/sauvegardes/comparer")
    async def comparer_points(avant: str, apres: str) -> dict[str, Any]:
        service = service_points()
        try:
            changements = await asyncio.to_thread(lambda: service.comparer(avant, apres))
        except Exception as exc:
            raise HTTPException(404, f"Comparaison impossible : {exc}") from exc
        return {"changements": [{"type": c.type, "chemin": c.chemin} for c in changements]}

    # --- Dépôt distant (EF-VER-07, ADR 0041) ---------------------------------------------

    def depot_distant() -> tuple[Path, Path, Any]:
        if contexte.depot_etat is None:
            raise HTTPException(503, "Dépôt distant indisponible ici.")
        racine = contexte.dossier.racine
        return racine, racine / contexte.depot_etat.chemin, contexte.depot_etat

    @app.get("/api/depot")
    async def etat_depot() -> dict[str, Any]:
        from estran.modules.coffre import coffre_du_processus
        from estran.persistance.sauvegarde.reglages_distant import resume

        if contexte.depot_etat is None:
            return {"disponible": False}
        racine, depot, config = depot_distant()
        etat = await asyncio.to_thread(resume, racine, depot, config, coffre_du_processus())
        coffre = coffre_du_processus()
        return {"disponible": True, "coffre": coffre.emplacement, **etat}

    @app.put("/api/depot")
    async def relier_depot(liaison: LiaisonDepot) -> dict[str, Any]:
        from estran.core.config import FrequenceSynchro
        from estran.modules.coffre import coffre_du_processus
        from estran.persistance.sauvegarde.distant import ErreurDistant
        from estran.persistance.sauvegarde.reglages_distant import relier

        racine, _, config = depot_distant()
        try:
            resultat = await asyncio.to_thread(
                lambda: relier(
                    racine, config, coffre_du_processus(),
                    url=liaison.url, jeton=liaison.jeton or None,
                    frequence=FrequenceSynchro(liaison.frequence),
                    chiffrement=liaison.chiffrement,
                )
            )  # fmt: skip
        except (ErreurDistant, PermissionError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"phrase": resultat.phrase, "depot_github": resultat.depot_github}

    @app.delete("/api/depot")
    async def delier_depot() -> dict[str, Any]:
        from estran.persistance.sauvegarde.reglages_distant import delier

        racine, _, config = depot_distant()
        await asyncio.to_thread(delier, racine, config)
        return {"relie": False}

    @app.post("/api/depot/synchroniser")
    async def synchroniser_depot() -> dict[str, Any]:
        from estran.modules.coffre import coffre_du_processus
        from estran.persistance.sauvegarde.reglages_distant import synchronisation

        racine, depot, config = depot_distant()

        def envoyer() -> Any:
            synchro = synchronisation(racine, depot, config, coffre_du_processus())
            if synchro is None:
                raise ValueError("Aucun dépôt distant relié.")
            return synchro.pousser()

        try:
            bilan = await asyncio.to_thread(envoyer)
        except Exception as exc:  # distant refusé, divergé, clé absente…
            raise HTTPException(409, f"Envoi impossible : {exc}") from exc
        return {
            "references": bilan.references, "objets_lfs": bilan.objets_lfs,
            "octets_lfs": bilan.octets_lfs, "chiffre": bilan.chiffre,
            "deja_a_jour": bilan.deja_a_jour,
        }  # fmt: skip

    @app.post("/api/depot/cle")
    async def phrase_recuperation() -> dict[str, Any]:
        from estran.modules.coffre import coffre_du_processus
        from estran.persistance.sauvegarde.chiffrement import Chiffreur
        from estran.persistance.sauvegarde.reglages_distant import ReglagesDistant

        racine, _, config = depot_distant()
        reglages = ReglagesDistant.charger(racine, config)
        valeur = coffre_du_processus().lire(reglages.secret_cle)
        if valeur is None:
            raise HTTPException(404, "Aucune clé de chiffrement dans le coffre.")
        chiffreur = Chiffreur.depuis_cle_texte(valeur)
        return {"phrase": chiffreur.phrase(), "empreinte": chiffreur.empreinte()}

    # --- Flux en direct ------------------------------------------------------------------

    diffuseur = DiffuseurFlux(contexte)

    @app.get("/api/flux")
    async def flux(request: Request, intervalle: float = Query(1.0, ge=0.2, le=10)) -> Response:
        async def evenements() -> AsyncIterator[str]:
            async for nom, donnees in diffuseur.ecouter(intervalle):
                if await request.is_disconnected():
                    break
                yield f"event: {nom}\ndata: {json.dumps(donnees, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            evenements(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    # --- Apparence -----------------------------------------------------------------------

    @app.get("/api/interface")
    async def interface() -> dict[str, Any]:
        try:
            config = contexte.config_interface()
        except ErreurConfiguration as exc:
            raise HTTPException(500, str(exc)) from None
        return {"config": config.model_dump(mode="json"), "themes": contexte.themes()}

    @app.put("/api/interface")
    async def enregistrer_interface(config: ConfigInterface) -> dict[str, Any]:
        try:
            await asyncio.to_thread(contexte.enregistrer_interface, config)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"config": config.model_dump(mode="json")}

    @app.get("/api/theme.css")
    async def theme_css(
        theme: str | None = None,
        police: str | None = None,
        schema: str | None = None,
    ) -> Response:
        """Feuille du thème ; ``theme``, ``police`` et ``schema`` surchargent la config
        (aperçu avant enregistrement, tests de chaque thème)."""
        try:
            config = contexte.config_interface()
            surcharge = config.model_dump()
            if theme:
                surcharge["theme"] = theme
            if police:
                surcharge["reglages"]["police"] = police
            if schema:
                surcharge["reglages"]["schema_couleurs"] = schema
            config = ConfigInterface.model_validate(surcharge)
            css = regles_font_face("/polices") + compiler_css(contexte.catalogue, config)
        except (ErreurConfiguration, ErreurTheme, ValidationError) as exc:
            raise HTTPException(422, str(exc)) from None
        return Response(css, media_type="text/css", headers={"Cache-Control": "no-store"})

    app.mount("/polices", StaticFiles(directory=DOSSIER_POLICES), name="polices")

    # --- Application monopage ------------------------------------------------------------

    index = DOSSIER_STATIQUE / "index.html"
    if (DOSSIER_STATIQUE / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DOSSIER_STATIQUE / "assets"), name="assets")

    # Application installable (PWA, ADR 0097) : manifeste, service worker, page hors ligne et
    # icônes, servis à la racine (portée « / ») et sans session : ils ne contiennent rien de
    # privé, et le navigateur les demande sans cookie.
    if (DOSSIER_STATIQUE / "icones").is_dir():
        app.mount("/icones", StaticFiles(directory=DOSSIER_STATIQUE / "icones"), name="icones")

    @app.get("/{fichier}", include_in_schema=False)
    async def fichier_racine(fichier: str) -> Response:
        type_media = FICHIERS_RACINE.get(fichier)
        chemin = DOSSIER_STATIQUE / fichier
        if type_media is None or not chemin.is_file():
            raise HTTPException(404, "Fichier introuvable.")
        return FileResponse(chemin, media_type=type_media, headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    async def accueil() -> Response:
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(PAGE_NON_CONSTRUITE, status_code=503)

    ajouter_routes_bureau(app, contexte)

    @app.get("/api/{reste:path}", include_in_schema=False)
    async def api_inconnue(reste: str) -> Response:
        raise HTTPException(404, f"Route inconnue : /api/{reste}")

    return app


class DiffuseurFlux:
    """Mutualise une seule boucle ``suivre()`` pour tous les clients SSE connectés."""

    PAUSE_MIN = 1.0
    PAUSE_MAX = 5.0

    def __init__(self, contexte: ContexteApi, taille_file: int = 64) -> None:
        self._contexte = contexte
        self._taille_file = taille_file
        self._abonnes: dict[asyncio.Queue[tuple[str, Any]], float] = {}
        self._tache: asyncio.Task[None] | None = None
        self._dernier_etat: Any | None = None
        self._intervalle_actif: float | None = None

    def _publier(self, evenement: tuple[str, Any]) -> None:
        if evenement[0] == "etat":
            self._dernier_etat = evenement[1]
        for file in list(self._abonnes):
            if file.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    file.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                file.put_nowait(evenement)

    def _demarrer(self, intervalle: float) -> None:
        if self._tache is not None and not self._tache.done():
            if self._intervalle_actif is not None and intervalle >= self._intervalle_actif:
                return
            self._tache.cancel()
        self._intervalle_actif = intervalle

        async def pomper() -> None:
            # Une erreur de ``suivre()`` (base verrouillée, disque plein…) ne doit pas laisser
            # les clients connectés attendre pour toujours : on la journalise, on garde la
            # connexion vivante par un battement, et on relance après une pause croissante.
            pause = self.PAUSE_MIN
            while True:
                try:
                    async for evenement in suivre(self._contexte, intervalle):
                        self._publier(evenement)
                        pause = self.PAUSE_MIN
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    journal_api.exception("Flux en direct interrompu, reprise dans %.0f s.", pause)
                self._publier(("battement", {}))
                await asyncio.sleep(pause)
                pause = min(pause * 2, self.PAUSE_MAX)

        self._tache = asyncio.create_task(pomper(), name="estran-flux-sse")

    async def ecouter(self, intervalle: float) -> AsyncIterator[tuple[str, Any]]:
        file: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=self._taille_file)
        self._abonnes[file] = intervalle
        if self._dernier_etat is not None:
            file.put_nowait(("etat", self._dernier_etat))
        self._demarrer(min(self._abonnes.values()))
        try:
            while True:
                yield await file.get()
        finally:
            self._abonnes.pop(file, None)
            if not self._abonnes and self._tache is not None:
                self._tache.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await self._tache
                self._tache = None
                self._intervalle_actif = None
                self._dernier_etat = None


TAILLE_PAGE_SPANS = 200
#: Au-delà, le reste attend le tour suivant (le curseur ne perd rien, il prend du retard).
PAGES_SPANS_PAR_TOUR = 10


async def suivre(contexte: ContexteApi, intervalle: float) -> AsyncIterator[tuple[str, Any]]:
    """Émet ``etat`` quand l'état change, ``journal`` pour les nouveaux spans, ``kanban``
    (nom de l'agent) quand son tableau change, et ``battement`` toutes les 15 s."""
    dernier_etat: str | None = None
    # Points de départ relevés avant le premier envoi : seuls les changements suivent.
    curseur_span = await asyncio.to_thread(contexte.curseur_journal)
    signatures = {
        agent: await asyncio.to_thread(contexte.signature_kanban, agent)
        for agent in contexte.dossier.agents_existants()
    }
    signature_alertes = await asyncio.to_thread(_signature_alertes, contexte)
    silence = 0.0
    while True:
        envoye = False
        etat = await asyncio.to_thread(contexte.etat)
        cle = json.dumps(etat, sort_keys=True, default=str)
        if cle != dernier_etat:
            dernier_etat = cle
            envoye = True
            yield "etat", etat
        # Pages successives dans l'ordre d'écriture : aucun span n'est sauté, même en
        # rafale. Chaque événement garde le plus récent en tête, comme ``/api/journal``.
        for _ in range(PAGES_SPANS_PAR_TOUR):
            spans, curseur_span = await asyncio.to_thread(
                contexte.spans_suivants, curseur_span, limite=TAILLE_PAGE_SPANS
            )
            if not spans:
                break
            envoye = True
            yield "journal", {"spans": spans[::-1]}
            if len(spans) < TAILLE_PAGE_SPANS:
                break
        for agent in contexte.dossier.agents_existants():
            signature = await asyncio.to_thread(contexte.signature_kanban, agent)
            if signatures.get(agent) != signature:
                signatures[agent] = signature
                envoye = True
                yield "kanban", {"agent": agent}
        sig_alertes = await asyncio.to_thread(_signature_alertes, contexte)
        if sig_alertes != signature_alertes:
            signature_alertes = sig_alertes
            envoye = True
            yield "alertes", {"actives": sig_alertes[0]}
        silence = 0.0 if envoye else silence + intervalle
        if silence >= 15:
            silence = 0.0
            yield "battement", {}
        await asyncio.sleep(intervalle)


def _signature_alertes(contexte: ContexteApi) -> tuple[int, str]:
    """Nombre d'alertes ouvertes et dernière modification : change à chaque constat."""
    chemin = contexte.dossier.commun_db
    if not chemin.is_file():
        return (0, "")
    with closing(connecter_lecture_seule(chemin)) as cnx:
        try:
            ouvertes, derniere = cnx.execute(
                "SELECT SUM(resolue_le IS NULL), MAX(modifie_le) FROM alerte"
            ).fetchone()
        except sqlite3.Error:
            return (0, "")
    return (int(ouvertes or 0), str(derniere or ""))


PAGE_NON_CONSTRUITE = """<!doctype html>
<html lang="fr">
<head><meta charset="utf-8"><title>Interface non construite – Estran</title>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body>
<main>
<h1>L'interface web n'est pas encore construite</h1>
<p>L'API locale fonctionne, mais l'application web n'a pas été compilée. Depuis le dépôt :</p>
<pre><code>cd ui
pnpm install
pnpm build</code></pre>
<p>Puis rechargez cette page. La documentation de l'API est sur
<a href="/api/docs">/api/docs</a>.</p>
</main>
</body>
</html>
"""


def _plafond_escalades(dossier_config: Path) -> int:
    """Plafond d'escalades de ``routage.yaml`` ; illisible, la valeur par défaut."""
    from estran.core.routage import ConfigRoutage, charger_routage

    try:
        return charger_routage(dossier_config / "routage.yaml").plafond_escalades
    except Exception:  # la configuration est signalée ailleurs ; le kanban reste lisible
        return ConfigRoutage().plafond_escalades

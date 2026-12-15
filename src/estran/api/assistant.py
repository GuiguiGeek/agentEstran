"""Routes de l'assistant de premier lancement (EF-INS-03 à 06, EF-INS-09, ADR 0043).

Toutes sous ``/api/assistant``. Avant la création du mot de passe, seules l'apparence, la
langue et l'état de l'assistant sont accessibles sans session (``CHEMINS_INSTALLATION``) :
c'est ce qui permet de régler l'affichage dès le premier écran (EF-THM-11). Le reste exige
la session ordinaire. Ouvert au réseau (installation sans écran), tout appel venu d'un autre
appareil exige en plus l'invitation obtenue par le code à usage unique.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypeVar

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from estran.api.acces_distant import COOKIE_INVITATION, DUREE_INVITATION_S, CodeInvalide
from estran.api.authentification import cookie_securise
from estran.api.donnees import ContexteApi
from estran.interfaces.erreurs import ErreurEstran

__all__ = ["CHEMINS_INSTALLATION", "ajouter_routes_assistant"]

#: Ouverts sans session tant qu'aucun mot de passe n'existe (premier écran, EF-THM-11).
CHEMINS_INSTALLATION = frozenset(
    {
        "/api/assistant",
        "/api/assistant/langue",
        "/api/assistant/etapes/accueil",
        "/api/interface",
    }
)
CHEMIN_CODE = "/api/assistant/code"

T = TypeVar("T")


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class Statut(BaseModel):
    statut: Literal["a_faire", "faite", "passee"]


class Langue(BaseModel):
    langue: str = Field(min_length=2, max_length=10)


class Profil(BaseModel):
    profil: Literal["pc", "serveur", "raspberrypi"]


class Cle(BaseModel):
    fournisseur: Literal["anthropic", "google", "openai"]
    cle: str = Field(min_length=1, max_length=500)


class ServeurLocal(BaseModel):
    nom: str = Field(min_length=1, max_length=64)
    point_acces: str = Field(min_length=1, max_length=500)
    identifiant: str = Field(default="", max_length=200)


class ModeleLocal(BaseModel):
    identifiant: str = Field(min_length=1, max_length=200)
    point_acces: str = Field(default="", max_length=500)


class NouvelAgent(BaseModel):
    nom: str = Field(min_length=1, max_length=63)
    titre: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)


class Jeton(BaseModel):
    jeton: str = Field(min_length=1, max_length=200)


class Utilisateurs(BaseModel):
    utilisateurs: list[int] = Field(min_length=1, max_length=20)


class Dossier(BaseModel):
    chemin: str = Field(min_length=1, max_length=1000)


class NouvelleSource(BaseModel):
    agent: str = Field(min_length=1, max_length=63)
    chemin: str = Field(min_length=1, max_length=1000)
    nom: str | None = Field(default=None, max_length=100)


class Recuperation(BaseModel):
    source: str = Field(min_length=1, max_length=1000)
    jeton: str | None = Field(default=None, max_length=500)
    phrase: str | None = Field(default=None, max_length=500)


class Import(BaseModel):
    reassociations: dict[str, str] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)
    reprendre_verrous: bool = False


def ajouter_routes_assistant(app: FastAPI, contexte: ContexteApi) -> None:
    def assistant() -> Any:
        if contexte.assistant is None:
            raise HTTPException(404, "Assistant indisponible dans ce processus.")
        return contexte.assistant

    async def executer(action: Callable[[], T]) -> T:
        try:
            return await asyncio.to_thread(action)
        except (ValueError, ErreurEstran) as exc:
            raise HTTPException(422, str(exc)) from None

    async def attendre(action: Awaitable[T]) -> T:
        try:
            return await action
        except (ValueError, ErreurEstran) as exc:
            raise HTTPException(422, str(exc)) from None

    def compte_configure() -> bool:
        return contexte.acces is None or contexte.acces.configure

    def etat_assistant() -> dict[str, Any]:
        resultat: dict[str, Any] = assistant().etat(compte_configure=compte_configure())
        return resultat

    @app.get("/api/assistant")
    async def etat(request: Request) -> dict[str, Any]:
        distant = contexte.distant
        invitation_requise = (
            distant is not None
            and not contexte.requete_locale(request)
            and not distant.invitation_valide(request.cookies.get(COOKIE_INVITATION))
            and not contexte.session_valide(request)
        )
        commun = {
            "disponible": contexte.assistant is not None,
            "reseau": distant is not None,
            "invitation_requise": invitation_requise,
            "compte_configure": compte_configure(),
            "authentification": contexte.acces is not None,
        }
        if contexte.assistant is None:
            return {**commun, "termine": True, "etapes": [], "passees": []}
        if invitation_requise:
            return {**commun, "termine": False, "etapes": [], "passees": []}
        donnees = await asyncio.to_thread(
            contexte.assistant.etat, compte_configure=compte_configure()
        )
        return {**commun, **donnees}

    @app.post(CHEMIN_CODE)
    async def code(donnees: Code, request: Request, reponse: Response) -> dict[str, Any]:
        distant = contexte.distant
        if distant is None:
            raise HTTPException(404, "Aucun code n'est demandé sur cette installation.")
        try:
            invitation = distant.echanger(donnees.code)
        except CodeInvalide as exc:
            raise HTTPException(403, str(exc)) from None
        reponse.set_cookie(
            COOKIE_INVITATION, invitation, max_age=int(DUREE_INVITATION_S), httponly=True,
            samesite="strict", secure=cookie_securise(request), path="/",
        )  # fmt: skip
        return {"invite": True}

    @app.put("/api/assistant/etapes/{etape}")
    async def marquer(etape: str, donnees: Statut) -> dict[str, Any]:
        try:
            await asyncio.to_thread(assistant().marquer, etape, donnees.statut)
            return etat_assistant()
        except KeyError:
            raise HTTPException(404, f"Étape inconnue : {etape}") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/assistant/terminer")
    async def terminer() -> dict[str, Any]:
        await executer(assistant().terminer)
        resultat = etat_assistant()
        if contexte.distant is not None:
            contexte.distant.fermer_invitations()
            resultat["reseau_ferme"] = True
            if contexte.apres_assistant is not None:
                # Laisse partir la réponse avant d'arrêter le serveur ouvert au réseau.
                asyncio.get_running_loop().call_later(1.5, contexte.apres_assistant)
        return resultat

    @app.post("/api/assistant/reprendre")
    async def reprendre() -> dict[str, Any]:
        await executer(assistant().reprendre)
        return etat_assistant()

    @app.post("/api/assistant/langue")
    async def langue(donnees: Langue) -> dict[str, Any]:
        await executer(lambda: assistant().enregistrer_langue(donnees.langue))
        return {"langue": donnees.langue}

    # --- machine -----------------------------------------------------------------------------

    @app.get("/api/assistant/machine")
    async def machine() -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(assistant().machine)
        return resultat

    @app.put("/api/assistant/profil")
    async def profil(donnees: Profil) -> dict[str, Any]:
        await executer(lambda: assistant().enregistrer_profil(donnees.profil))
        return {"profil": donnees.profil}

    # --- modèles -----------------------------------------------------------------------------

    @app.get("/api/assistant/modeles")
    async def modeles() -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(assistant().fournisseurs)
        return resultat

    @app.post("/api/assistant/modeles/cle")
    async def cle(donnees: Cle) -> dict[str, Any]:
        verification = await attendre(assistant().verifier_cle(donnees.fournisseur, donnees.cle))
        return dict(verification.en_dict())

    @app.delete("/api/assistant/modeles/{fournisseur}")
    async def oublier(fournisseur: str) -> dict[str, Any]:
        await executer(lambda: assistant().oublier_cle(fournisseur))
        return {"oublie": fournisseur}

    @app.post("/api/assistant/modeles/local")
    async def local(donnees: ServeurLocal) -> dict[str, Any]:
        verification = await attendre(
            assistant().verifier_local(donnees.nom, donnees.point_acces, donnees.identifiant)
        )
        return dict(verification.en_dict())

    @app.get("/api/assistant/modeles/locaux")
    async def locaux() -> dict[str, Any]:
        resultat: dict[str, Any] = await attendre(assistant().modeles_locaux())
        return resultat

    @app.post("/api/assistant/modeles/locaux")
    async def ajouter_local(donnees: ModeleLocal) -> dict[str, Any]:
        verification = await attendre(
            assistant().ajouter_modele_local(donnees.identifiant, donnees.point_acces)
        )
        return dict(verification.en_dict())

    @app.post("/api/assistant/modeles/locaux/telecharger")
    async def telecharger_local(donnees: ModeleLocal) -> dict[str, Any]:
        try:
            etat: dict[str, Any] = assistant().telecharger_modele_local(
                donnees.identifiant, donnees.point_acces
            )
        except (ValueError, ErreurEstran) as exc:
            raise HTTPException(422, str(exc)) from None
        return etat

    @app.post("/api/assistant/modeles/affecter")
    async def affecter() -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(assistant().affecter_modeles)
        return resultat

    # --- agent -------------------------------------------------------------------------------

    @app.get("/api/assistant/agents")
    async def agents() -> dict[str, Any]:
        return {"agents": await executer(assistant().agents)}

    @app.post("/api/assistant/agents", status_code=201)
    async def creer_agent(donnees: NouvelAgent) -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(
            lambda: assistant().creer_agent(donnees.nom, donnees.titre, donnees.description)
        )
        return resultat

    # --- Telegram ----------------------------------------------------------------------------

    @app.post("/api/assistant/telegram/verifier")
    async def telegram(donnees: Jeton) -> dict[str, Any]:
        verification = await attendre(assistant().verifier_telegram(donnees.jeton))
        return dict(verification.en_dict())

    @app.post("/api/assistant/telegram/chercher")
    async def chercher() -> dict[str, Any]:
        verification = await attendre(assistant().chercher_telegram())
        return dict(verification.en_dict())

    @app.put("/api/assistant/telegram")
    async def activer(donnees: Utilisateurs) -> dict[str, Any]:
        await executer(lambda: assistant().activer_telegram(donnees.utilisateurs))
        return {"actif": True, "utilisateurs": donnees.utilisateurs}

    # --- source ------------------------------------------------------------------------------

    @app.post("/api/assistant/source/verifier")
    async def verifier_source(donnees: Dossier) -> dict[str, Any]:
        verification = await executer(lambda: assistant().verifier_source(donnees.chemin))
        return dict(verification.en_dict())

    @app.post("/api/assistant/source", status_code=201)
    async def ajouter_source(donnees: NouvelleSource) -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(
            lambda: assistant().ajouter_source(donnees.agent, donnees.chemin, donnees.nom)
        )
        return resultat

    @app.get("/api/assistant/indexation")
    async def indexation() -> dict[str, Any]:
        resultat: dict[str, Any] = assistant().indexation()
        return resultat

    # --- restauration ------------------------------------------------------------------------

    @app.post("/api/assistant/restauration/recuperer")
    async def recuperer(donnees: Recuperation) -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(
            lambda: assistant().recuperer(donnees.source, donnees.jeton, donnees.phrase)
        )
        return resultat

    @app.post("/api/assistant/restauration/importer")
    async def importer(donnees: Import) -> dict[str, Any]:
        resultat: dict[str, Any] = await executer(
            lambda: assistant().importer(
                donnees.reassociations, donnees.secrets, donnees.reprendre_verrous
            )
        )
        return resultat

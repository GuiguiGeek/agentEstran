"""API à jeton pour les programmes clients (ADR 0096).

Un programme du propriétaire (script, domotique, autre machine) confie du travail à un agent
d'Estran sans session de navigateur : il **crée une carte** dans le kanban de l'agent que vise
son jeton, en suit l'état et en lit le livrable. Rien d'autre : la carte suit exactement le
chemin d'une carte créée dans l'interface (routeur, budgets, politique et circuit
d'approbation, outils et protection anti-SSRF, validation), et les décisions restent au
propriétaire, dans Estran.

Routes, protégées par ``Authorization: Bearer <jeton>`` :

- ``GET /api/client`` : agent, projet et limites de ce jeton ;
- ``POST /api/client/cartes`` ``{demande, titre?, criteres?, priorite?, reference?}`` (en-tête
  ``Idempotency-Key`` facultatif) → ``201`` et la carte ;
- ``GET /api/client/cartes`` : cartes créées par ce jeton, les plus récentes d'abord ;
- ``GET /api/client/cartes/{id}`` : état, motif et livrable ;
- ``GET /api/client/cartes/{id}/flux`` : événements SSE ``etat`` à chaque changement ;
- ``POST /api/client/cartes/{id}/annuler`` : la carte passe « Annulé ».

Une carte n'est visible que du jeton qui l'a créée. Côté interface (session du
propriétaire) : ``GET|POST /api/jetons-api`` et ``DELETE /api/jetons-api/{id}``.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from estran import __version__
from estran.api import vues
from estran.api.donnees import LIBELLES_ETATS
from estran.api.jetons_api import (
    ConflitIdempotence,
    JetonApi,
    RegistreJetonsApi,
    TacheApi,
    cle_idempotence_valide,
    empreinte_demande,
)
from estran.core.kanban import ETATS_FINAUX
from estran.core.liaison import TypeMessage
from estran.interfaces.erreurs import CarteIntrouvable, ConflitConcurrent, TransitionInterdite
from estran.interfaces.types import Carte, EtatCarte

if TYPE_CHECKING:
    from estran.api.donnees import ContexteApi

__all__ = ["PREFIXE_CLIENT", "ajouter_routes_clients", "est_route_client", "registre_jetons"]

PREFIXE_CLIENT = "/api/client"
#: Cartes non conclues par jeton (ni terminées, ni annulées, ni bloquées) : au-delà, ``429``.
CARTES_ACTIVES_MAX = 5
LONGUEUR_LIVRABLE_MAX = 50_000
INTERVALLE_FLUX_S = 2.0
SILENCE_MAX_S = 15.0
DUREE_FLUX_MAX_S = 3600.0
ETATS_ACTIFS = frozenset(set(EtatCarte) - ETATS_FINAUX - {EtatCarte.BLOQUE})


def est_route_client(chemin: str) -> bool:
    return chemin == PREFIXE_CLIENT or chemin.startswith(PREFIXE_CLIENT + "/")


def registre_jetons(contexte: ContexteApi) -> RegistreJetonsApi:
    registre = getattr(contexte, "jetons_api", None)
    if registre is None:
        registre = RegistreJetonsApi(contexte.dossier.racine)
        contexte.jetons_api = registre
    return registre


class NouvelleDemande(BaseModel):
    demande: str = Field(min_length=1, max_length=20_000)
    titre: str | None = Field(default=None, max_length=500)
    criteres: list[str] = Field(default_factory=list, max_length=20)
    priorite: int = Field(default=3, ge=1, le=5)
    #: Identifiant de la demande chez le client, rendu tel quel.
    reference: str | None = Field(default=None, max_length=200)


class NouveauJeton(BaseModel):
    nom: str = Field(min_length=1, max_length=80)
    agent: str = Field(min_length=1, max_length=63)
    projet: str = Field(default="api", min_length=1, max_length=200)


def _titre(demande: str) -> str:
    premiere = demande.strip().splitlines()[0]
    return premiere[:117] + "…" if len(premiere) > 120 else premiere


async def _vue(contexte: ContexteApi, tache: TacheApi) -> dict[str, Any]:
    """Ce que le client voit de sa carte : état, motif, livrable une fois terminée."""
    try:
        carte = await contexte.kanban(tache.agent).lire(tache.carte)
    except (CarteIntrouvable, KeyError):
        raise HTTPException(404, "Carte introuvable : elle a été supprimée dans Estran.") from None
    vue: dict[str, Any] = {
        "id": carte.id,
        "agent": tache.agent,
        "projet": carte.projet,
        "titre": carte.titre,
        "etat": carte.etat.value,
        "libelle_etat": LIBELLES_ETATS[carte.etat],
        "conclue": carte.etat in ETATS_FINAUX,
        "motif": carte.motif,
        "reference": tache.reference,
        "cree_le": tache.cree_le,
        "livrable": None,
    }
    if carte.etat is EtatCarte.TERMINE:
        livrables = await asyncio.to_thread(
            vues.livrables_cartes, contexte.dossier, tache.agent, [carte.id], LONGUEUR_LIVRABLE_MAX
        )
        vue["livrable"] = livrables.get(carte.id, "")
    elif carte.etat is EtatCarte.EN_ATTENTE_APPROBATION:
        vue["attente"] = "L'agent attend une décision du propriétaire dans Estran."
    return vue


def ajouter_routes_clients(app: FastAPI, contexte: ContexteApi) -> None:
    registre = registre_jetons(contexte)

    def jeton_de(request: Request) -> JetonApi:
        jeton = getattr(request.state, "jeton_api", None)
        assert isinstance(jeton, JetonApi), "contrôlé par le middleware"
        return jeton

    def tache_de(request: Request, id_carte: str) -> TacheApi:
        tache = registre.tache(id_carte, jeton_de(request))
        if tache is None:
            raise HTTPException(404, "Carte introuvable pour ce jeton.")
        return tache

    @app.get(PREFIXE_CLIENT)
    async def presentation(request: Request) -> dict[str, Any]:
        jeton = jeton_de(request)
        return {
            "client": jeton.nom,
            "agent": jeton.agent,
            "projet": jeton.projet,
            "version": __version__,
            "cartes_actives_max": CARTES_ACTIVES_MAX,
        }

    @app.post(PREFIXE_CLIENT + "/cartes", status_code=201)
    async def creer(demande: NouvelleDemande, request: Request) -> Response:
        jeton = jeton_de(request)
        cle = request.headers.get("idempotency-key")
        if cle is not None and not cle_idempotence_valide(cle):
            raise HTTPException(422, "Idempotency-Key : 1 à 255 caractères ASCII visibles.")
        empreinte = empreinte_demande(demande.model_dump(mode="json"))
        if cle:
            try:
                deja = await asyncio.to_thread(registre.rejouee, jeton, cle, empreinte)
            except ConflitIdempotence:
                raise HTTPException(
                    409, "Cette clé d'idempotence a déjà servi pour une autre demande."
                ) from None
            if deja is not None:
                return JSONResponse({**await _vue(contexte, deja), "rejouee": True})
        texte = demande.demande.strip()
        if not texte:
            raise HTTPException(422, "La demande est vide.")
        try:
            contexte.verifier_agent(jeton.agent)
        except KeyError:
            raise HTTPException(503, f"L'agent « {jeton.agent} » n'existe plus.") from None
        tableau = contexte.kanban(jeton.agent)
        actives = 0
        for t in (await asyncio.to_thread(registre.taches_du_jeton, jeton))[-50:]:
            try:
                if (await tableau.lire(t.carte)).etat in ETATS_ACTIFS:
                    actives += 1
            except CarteIntrouvable:
                continue
        if actives >= CARTES_ACTIVES_MAX:
            raise HTTPException(
                429, f"Au plus {CARTES_ACTIVES_MAX} cartes en cours par jeton.",
                headers={"Retry-After": "60"},
            )  # fmt: skip
        id_carte = await tableau.creer(
            Carte(
                projet=jeton.projet,
                titre=(demande.titre or "").strip() or _titre(texte),
                description=f"{texte}\n\nDemande reçue du programme « {jeton.nom} » (jeton d'API).",
                priorite=demande.priorite,
                criteres=[c.strip() for c in demande.criteres if c.strip()],
                auteur=f"api:{jeton.nom}"[:200],
            )
        )
        tache = TacheApi(
            carte=id_carte, jeton=jeton.id, agent=jeton.agent, cree_le=registre.horodatage(),
            reference=demande.reference, cle=cle or None,
            empreinte_demande=empreinte if cle else None,
        )  # fmt: skip
        await asyncio.to_thread(registre.ajouter, tache)
        if contexte.commander is not None:
            await contexte.commander(jeton.agent, TypeMessage.REVEILLER, {})
        return JSONResponse({**await _vue(contexte, tache), "rejouee": False}, status_code=201)

    @app.get(PREFIXE_CLIENT + "/cartes")
    async def lister(request: Request) -> dict[str, Any]:
        taches = (await asyncio.to_thread(registre.taches_du_jeton, jeton_de(request)))[-50:]
        cartes = []
        for t in reversed(taches):
            try:
                cartes.append(await _vue(contexte, t))
            except HTTPException:
                continue
        return {"cartes": cartes}

    @app.get(PREFIXE_CLIENT + "/cartes/{id_carte}")
    async def lire(id_carte: str, request: Request) -> dict[str, Any]:
        return await _vue(contexte, tache_de(request, id_carte))

    @app.get(PREFIXE_CLIENT + "/cartes/{id_carte}/flux")
    async def flux(id_carte: str, request: Request) -> StreamingResponse:
        tache = tache_de(request, id_carte)

        async def evenements() -> AsyncIterator[str]:
            precedent: tuple[Any, ...] = ()
            silence, debut = 0.0, time.monotonic()
            while time.monotonic() - debut < DUREE_FLUX_MAX_S:
                if await request.is_disconnected():
                    return
                try:
                    vue = await _vue(contexte, tache)
                except HTTPException:
                    yield "event: introuvable\ndata: {}\n\n"
                    return
                cle = (vue["etat"], vue["motif"])
                if cle != precedent:
                    precedent, silence = cle, 0.0
                    yield f"event: etat\ndata: {json.dumps(vue, ensure_ascii=False)}\n\n"
                    if vue["conclue"]:
                        return
                await asyncio.sleep(INTERVALLE_FLUX_S)
                silence += INTERVALLE_FLUX_S
                if silence >= SILENCE_MAX_S:
                    silence = 0.0
                    yield ": battement\n\n"

        return StreamingResponse(
            evenements(), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )  # fmt: skip

    @app.post(PREFIXE_CLIENT + "/cartes/{id_carte}/annuler")
    async def annuler(id_carte: str, request: Request) -> dict[str, Any]:
        jeton, tache = jeton_de(request), tache_de(request, id_carte)
        vue = await _vue(contexte, tache)
        if vue["conclue"]:
            return vue
        try:
            await contexte.kanban(tache.agent).transitionner(
                tache.carte, EtatCarte.ANNULE,
                motif=f"Annulée par le programme « {jeton.nom} » (jeton d'API).",
            )  # fmt: skip
        except (TransitionInterdite, ConflitConcurrent) as exc:
            raise HTTPException(409, str(exc)) from None
        return await _vue(contexte, tache)

    # --- Gestion des jetons depuis l'interface (session du propriétaire) ---------------------

    @app.get("/api/jetons-api")
    async def lister_jetons() -> dict[str, Any]:
        jetons = await asyncio.to_thread(registre.lister)
        return {"jetons": [j.public() for j in jetons]}

    @app.post("/api/jetons-api", status_code=201)
    async def creer_jeton(nouveau: NouveauJeton) -> dict[str, Any]:
        try:
            agent = contexte.verifier_agent(nouveau.agent.strip())
        except KeyError:
            raise HTTPException(404, f"Agent inconnu : {nouveau.agent}") from None
        try:
            fiche, brut = await asyncio.to_thread(
                lambda: registre.creer(nouveau.nom, agent, projet=nouveau.projet)
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"jeton": fiche.public(), "valeur": brut}

    @app.delete("/api/jetons-api/{identifiant}")
    async def revoquer_jeton(identifiant: str) -> dict[str, Any]:
        if not await asyncio.to_thread(registre.revoquer, identifiant):
            raise HTTPException(404, "Jeton introuvable.")
        return {"revoque": identifiant}

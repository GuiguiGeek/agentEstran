"""Accès depuis le téléphone dans l'interface (ADR 0097).

Routes, toutes sous ``/api/telephone`` (session exigée) :

- ``GET`` : étapes de l'assistant (Tailscale installé, machine connectée au tailnet,
  certificats HTTPS, interface protégée, publication) et adresse publiée ;
- ``POST /connexion`` : lance la connexion de la machine au tailnet, rend le lien à ouvrir ;
- ``POST /publication`` : publie l'interface en HTTPS dans le tailnet (``tailscale serve``) ;
- ``DELETE /publication`` : retire la publication d'Estran, et seulement elle ;
- ``GET /qr.svg?cible=adresse|connexion`` : QR code de l'adresse publiée ou du lien de
  connexion, à scanner avec le téléphone.

Les modifications ne se font que depuis la machine elle-même (bouclage, ou tunnel SSH) : un
appareil du tailnet ne peut ni publier ni retirer l'accès.

:func:`controler_requete_tailnet` est appelée par l'intergiciel de sécurité pour toute
requête arrivée par le nom ``<machine>.<tailnet>.ts.net`` :

- toute requête relayée par Tailscale Funnel (Internet public) est refusée ;
- HTTPS obligatoire (schéma vu par uvicorn, d'après ``X-Forwarded-Proto`` du mandataire) ;
- l'authentification doit être active et le mot de passe créé : un appareil du tailnet ne
  peut jamais créer le premier mot de passe ni ouvrir l'assistant de premier lancement ;
- l'application de bureau (jeton local) n'est pas joignable par là ;
- si une liste de comptes Tailscale est réglée, le compte (``Tailscale-User-Login``) doit
  y figurer.
"""

from __future__ import annotations

import asyncio
import io
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from estran.modules.plateforme.tailscale import AccesTelephone, ErreurTailscale

if TYPE_CHECKING:
    from estran.api.donnees import ContexteApi

__all__ = [
    "EN_TETE_COMPTE",
    "EN_TETE_FUNNEL",
    "ajouter_routes_telephone",
    "controler_requete_tailnet",
    "preparer_telephone",
    "refus_securite",
]

EN_TETE_FUNNEL = "tailscale-funnel-request"
EN_TETE_COMPTE = "tailscale-user-login"
PREFIXE = "/api/telephone"
METHODES_SURES = frozenset({"GET", "HEAD", "OPTIONS"})


def preparer_telephone(racine: Path, comptes: Sequence[str], port: int) -> AccesTelephone:
    """Accès depuis le téléphone d'un serveur qui démarre sur ``port``.

    Si l'interface était publiée et que le port a changé (port préféré occupé), la
    publication est remise à jour en arrière-plan, sans retarder le démarrage.
    """
    acces = AccesTelephone(racine, comptes=comptes)
    if acces.nom_publie:
        threading.Thread(
            target=acces.realigner, args=(port,), name="telephone-realigner", daemon=True
        ).start()
    return acces


def _refus(statut: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=statut)


def refus_securite(contexte: ContexteApi) -> str | None:
    """Pourquoi l'interface n'est pas assez protégée pour sortir de la machine (ou rien)."""
    acces = contexte.acces
    if acces is None:
        return (
            "L'authentification est désactivée (api.authentification: false dans estran.yaml) : "
            "réactivez-la."
        )
    if not acces.configure:
        return "Aucun mot de passe n'est encore créé : créez-le sur la machine."
    return None


def controler_requete_tailnet(contexte: ContexteApi, request: Request) -> Response | None:
    """Refus d'une requête arrivée par le nom Tailscale, ou ``None`` si elle peut passer."""
    if request.headers.get(EN_TETE_FUNNEL):
        return _refus(
            403, "Accès depuis Internet refusé : Estran ne se publie que dans le tailnet."
        )
    if request.url.scheme != "https":
        return _refus(403, "Accès par le tailnet refusé : HTTPS obligatoire.")
    raison = refus_securite(contexte)
    if raison is not None:
        return _refus(403, f"Accès depuis un autre appareil refusé. {raison}")
    chemin = request.url.path
    from estran.api.bureau import PREFIXE_BUREAU

    if chemin.startswith(PREFIXE_BUREAU):
        return _refus(403, "L'application de bureau n'est joignable que sur la machine.")
    if chemin.startswith(PREFIXE) and request.method not in METHODES_SURES:
        return _refus(403, "L'accès depuis le téléphone se règle sur la machine d'Estran.")
    telephone = contexte.telephone
    if telephone is not None and not telephone.compte_admis(request.headers.get(EN_TETE_COMPTE)):
        return _refus(403, "Ce compte Tailscale n'est pas admis (api.telephone_comptes).")
    return None


def _erreur(exc: ErreurTailscale) -> HTTPException:
    return HTTPException(
        exc.statut,
        {
            "message": exc.message,
            "causes": [{"cause": c, "resolution": r} for c, r in exc.causes],
            "detail": exc.detail,
        },
    )


def _port(request: Request) -> int | None:
    serveur = request.scope.get("server")
    if serveur and len(serveur) >= 2 and isinstance(serveur[1], int):
        return serveur[1]
    return None


def _depuis_la_machine(contexte: ContexteApi, request: Request) -> None:
    if not contexte.requete_locale(request):
        raise HTTPException(403, "L'accès depuis le téléphone se règle sur la machine d'Estran.")


def qr_svg(texte: str, titre: str) -> bytes:
    """QR code en SVG autonome (couleurs fixes : il doit rester lisible quel que soit le
    thème)."""
    import segno

    tampon = io.BytesIO()
    segno.make(texte, error="m").save(
        tampon,
        kind="svg",
        scale=6,
        border=4,
        dark="#000000",
        light="#ffffff",
        xmldecl=False,
        title=titre,
        svgclass="qr",
    )
    return tampon.getvalue()


def ajouter_routes_telephone(app: FastAPI, contexte: ContexteApi) -> None:
    def service() -> Any:
        if contexte.telephone is None:
            raise HTTPException(404, "Accès depuis le téléphone indisponible dans ce mode.")
        return contexte.telephone

    @app.get(PREFIXE)
    async def etat(request: Request) -> dict[str, Any]:
        telephone = service()
        resultat: dict[str, Any] = await asyncio.to_thread(
            telephone.etat, _port(request), refus_securite(contexte)
        )
        resultat["depuis_la_machine"] = contexte.requete_locale(request)
        return resultat

    @app.post(f"{PREFIXE}/connexion")
    async def connexion(request: Request) -> dict[str, Any]:
        _depuis_la_machine(contexte, request)
        telephone = service()
        try:
            lien = await asyncio.to_thread(telephone.connecter)
        except ErreurTailscale as exc:
            raise _erreur(exc) from None
        return {"lien": lien}

    @app.post(f"{PREFIXE}/publication")
    async def publier(request: Request) -> dict[str, Any]:
        _depuis_la_machine(contexte, request)
        telephone = service()
        port = _port(request)
        if port is None:
            raise HTTPException(409, "Port de l'interface inconnu.")
        try:
            resultat: dict[str, Any] = await asyncio.to_thread(
                telephone.activer, port, refus_securite(contexte)
            )
        except ErreurTailscale as exc:
            raise _erreur(exc) from None
        return resultat

    @app.delete(f"{PREFIXE}/publication")
    async def retirer(request: Request) -> dict[str, Any]:
        _depuis_la_machine(contexte, request)
        telephone = service()
        try:
            resultat: dict[str, Any] = await asyncio.to_thread(telephone.retirer)
        except ErreurTailscale as exc:
            raise _erreur(exc) from None
        return resultat

    @app.get(f"{PREFIXE}/qr.svg")
    async def qr(cible: Literal["adresse", "connexion"] = Query("adresse")) -> Response:
        telephone = service()
        if cible == "adresse":
            nom = telephone.nom_publie
            if not nom:
                raise HTTPException(404, "L'interface n'est pas publiée.")
            texte, titre = f"https://{nom}/", f"Adresse d'Estran : https://{nom}/"
        else:
            lien = telephone.lien_connexion
            if not lien:
                raise HTTPException(404, "Aucun lien de connexion en cours.")
            texte, titre = lien, "Lien de connexion à Tailscale"
        return Response(
            qr_svg(texte, titre), media_type="image/svg+xml", headers={"Cache-Control": "no-store"}
        )

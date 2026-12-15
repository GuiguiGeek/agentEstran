"""Routes de l'application de bureau (EF-GUI-01, ET-PLT-02, EF-INS-07 ; ADR 0044).

L'application Tauri n'a pas de session de navigateur : elle s'authentifie par un jeton
aléatoire que le processus de l'API tire au démarrage et écrit dans ``<racine>/bureau.jeton``
(droits 600, lisible par le seul utilisateur qui fait tourner Estran, comme ``acces.json``).
Le jeton passe dans l'en-tête ``X-Estran-Bureau`` et n'ouvre que les routes ``/api/bureau/*`` :

- ``GET /api/bureau/resume`` : version, superviseur, état de chaque agent, approbations en
  attente et alertes ouvertes, pour l'icône de la barre système et la surveillance de santé ;
- ``POST /api/bureau/sauvegarde`` : point de sauvegarde avant une mise à jour (ET-PLT-05) ;
- ``POST /api/bureau/arreter`` : arrêt propre du superviseur et de ses agents, quand on quitte
  l'application ou avant d'installer une mise à jour (sous Windows, un processus sans console
  ne peut pas recevoir Ctrl+Break : c'est la seule voie propre).

Le jeton change à chaque démarrage de l'API ; le fichier est retiré à l'arrêt.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import os
import secrets
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from estran.persistance.moteur import connecter_lecture_seule

if TYPE_CHECKING:
    from estran.api.donnees import ContexteApi

__all__ = [
    "EN_TETE_BUREAU",
    "NOM_JETON",
    "PREFIXE_BUREAU",
    "ajouter_routes_bureau",
    "ecrire_jeton",
    "jeton_valide",
    "nouveau_jeton",
]

EN_TETE_BUREAU = "x-estran-bureau"
NOM_JETON = "bureau.jeton"
PREFIXE_BUREAU = "/api/bureau/"


def nouveau_jeton() -> str:
    return secrets.token_urlsafe(32)


def jeton_valide(attendu: str | None, recu: str | None) -> bool:
    """Comparaison en temps constant ; aucun jeton attendu : toujours refusé."""
    if not attendu or not recu:
        return False
    return hmac.compare_digest(attendu.encode(), recu.encode())


def ecrire_jeton(racine: Path, jeton: str | None) -> None:
    """Écrit (droits 600) ou retire ``<racine>/bureau.jeton``."""
    chemin = racine / NOM_JETON
    with contextlib.suppress(OSError):
        if jeton is None:
            chemin.unlink(missing_ok=True)
            return
        racine.mkdir(parents=True, exist_ok=True)
        temporaire = chemin.with_suffix(".tmp")
        temporaire.unlink(missing_ok=True)
        descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descripteur, "w", encoding="utf-8") as f:
            f.write(jeton)
        temporaire.replace(chemin)


class PointAvantMiseAJour(BaseModel):
    version_actuelle: str = Field(min_length=1, max_length=64)
    version_cible: str = Field(min_length=1, max_length=64)


def _compter(chemin: Path, requete: str) -> int:
    """Un comptage en lecture seule dans ``commun.db`` ; 0 si la base n'est pas prête."""
    if not chemin.is_file():
        return 0
    try:
        with closing(connecter_lecture_seule(chemin)) as cnx:
            (nombre,) = cnx.execute(requete).fetchone()
    except sqlite3.Error:
        return 0
    return int(nombre or 0)


def resume(contexte: ContexteApi) -> dict[str, Any]:
    etat = contexte.etat()
    agents = [{"nom": a.get("nom"), "etat": a.get("etat", "inconnu")} for a in etat["agents"]]
    commun = contexte.dossier.commun_db
    return {
        "version": etat["version"],
        "superviseur": {"en_marche": etat["superviseur"]["en_marche"]},
        "commandes_disponibles": etat["commandes_disponibles"],
        "agents": agents,
        "etats": dict(Counter(str(a["etat"]) for a in agents)),
        "approbations_en_attente": _compter(
            commun, "SELECT COUNT(*) FROM demande_approbation WHERE reponse IS NULL"
        ),
        "alertes_ouvertes": _compter(
            commun, "SELECT COUNT(*) FROM alerte WHERE resolue_le IS NULL"
        ),
    }


def ajouter_routes_bureau(app: FastAPI, contexte: ContexteApi) -> None:
    """Routes ``/api/bureau/*`` ; le contrôle du jeton est fait par le middleware."""

    @app.get("/api/bureau/resume")
    async def resume_bureau() -> dict[str, Any]:
        return await asyncio.to_thread(resume, contexte)

    @app.post("/api/bureau/sauvegarde", status_code=201)
    async def point_avant_mise_a_jour(demande: PointAvantMiseAJour) -> dict[str, Any]:
        if contexte.points is None:
            raise HTTPException(503, "Points de sauvegarde indisponibles.")
        service = contexte.points()
        nom = f"avant mise à jour {demande.version_actuelle} vers {demande.version_cible}"
        try:
            r = await asyncio.to_thread(
                lambda: service.creer(nom, type="mise_a_jour", declencheur="bureau")
            )
        except Exception as exc:  # secret détecté, disque plein, dépôt verrouillé…
            raise HTTPException(409, f"Point non créé : {exc}") from exc
        return {"id": r.id, "nom": r.nom, "etiquette": r.etiquette, "commit": r.commit}

    @app.post("/api/bureau/arreter", status_code=202)
    async def arreter_superviseur() -> dict[str, Any]:
        if contexte.arreter is None:
            raise HTTPException(503, "Le superviseur ne tourne pas dans ce processus.")
        contexte.arreter()
        return {"arret": True}

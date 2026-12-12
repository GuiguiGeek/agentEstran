"""Emplacement des données dans l'interface (ADR 0077).

Toutes sous ``/api/emplacement`` :

- ``GET`` : dossier actuel et par défaut, taille, place libre, demande en attente, dernier
  déplacement, emplacements proposés (autres disques assez grands) ;
- ``POST /verifier`` : contrôle d'un dossier saisi (vide, accessible en écriture, place) ;
- ``POST /deplacer`` : note la demande puis arrête le superviseur ; le déplacement se fait au
  lancement suivant, avant l'ouverture des bases. L'application de bureau relance le cœur
  d'elle-même (code de sortie 75) ; un service aussi ; sinon, il faut relancer Estran ;
- ``DELETE /demande`` : annule une demande pas encore exécutée ;
- ``POST /ouvrir`` : ouvre le dossier dans l'explorateur de fichiers de la machine.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from estran.modules.plateforme import emplacement as em

if TYPE_CHECKING:
    from estran.api.donnees import ContexteApi

__all__ = ["VARIABLE_BUREAU", "ajouter_routes_emplacement"]

#: Posée par l'application de bureau sur le cœur qu'elle lance : elle le relance seule. Le nom
#: ne commence pas par ``ESTRAN_`` (préfixe des surcharges de ``estran.yaml``).
VARIABLE_BUREAU = "BUREAU_ESTRAN"
DELAI_ARRET_S = 1.0


class Saisie(BaseModel):
    chemin: str = Field(min_length=1, max_length=1000)


def _plateforme(contexte: ContexteApi) -> Any:
    if contexte.plateforme is not None:
        return contexte.plateforme
    from estran.modules.plateforme import PlateformeLocale

    return PlateformeLocale()


def _redemarrage(contexte: ContexteApi) -> str:
    if contexte.arreter is None:
        return "manuel"
    return "automatique" if os.environ.get(VARIABLE_BUREAU) else "service"


def etat(contexte: ContexteApi) -> dict[str, Any]:
    plateforme = _plateforme(contexte)
    defaut: Path = plateforme.dossier_donnees_defaut()
    choisi: Path = plateforme.dossier_donnees()
    actuel = contexte.dossier.racine
    modifiable = os.path.normcase(str(actuel.resolve())) == os.path.normcase(str(choisi.resolve()))
    octets, fichiers = em.taille_dossier(actuel) if actuel.is_dir() else (0, 0)
    libre = em.place_libre(actuel)
    return {
        "dossier": str(actuel),
        "defaut": str(defaut),
        "choisi": not em.meme_dossier(actuel, defaut),
        "systeme": plateforme.nom,
        "taille_octets": octets,
        "fichiers": fichiers,
        "libre_octets": libre,
        "modifiable": modifiable,
        "raison": None
        if modifiable
        else (
            "Le dossier de données est fixé par « dossier_donnees » dans estran.yaml ou par "
            "l'option --racine : changez-le là."
        ),
        "demande": em.demande_en_attente(defaut),
        "dernier": em.dernier_resultat(defaut),
        "redemarrage": _redemarrage(contexte),
        "propositions": [vars(p) for p in em.propositions(plateforme.nom, actuel, defaut, octets)],
    }


def ajouter_routes_emplacement(app: FastAPI, contexte: ContexteApi) -> None:
    def verifier(chemin: str) -> tuple[em.Verification, Path, Path]:
        plateforme = _plateforme(contexte)
        try:
            cible = em.normaliser_cible(chemin)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        defaut = plateforme.dossier_donnees_defaut()
        return em.verifier_cible(contexte.dossier.racine, cible, defaut), cible, defaut

    @app.get("/api/emplacement")
    async def lire() -> dict[str, Any]:
        return await asyncio.to_thread(etat, contexte)

    @app.post("/api/emplacement/verifier")
    async def verifier_saisie(saisie: Saisie) -> dict[str, Any]:
        verification, _, _ = await asyncio.to_thread(verifier, saisie.chemin)
        return verification.en_dict()

    @app.post("/api/emplacement/deplacer", status_code=202)
    async def deplacer(saisie: Saisie) -> dict[str, Any]:
        infos = await asyncio.to_thread(etat, contexte)
        if not infos["modifiable"]:
            raise HTTPException(409, infos["raison"])
        verification, cible, defaut = await asyncio.to_thread(verifier, saisie.chemin)
        if not verification.ok:
            raise HTTPException(422, " ".join(verification.erreurs))
        demande = em.demander_deplacement(defaut, contexte.dossier.racine, cible)
        redemarrage = _redemarrage(contexte)
        if contexte.arreter is not None:
            # Laisser partir la réponse avant d'arrêter le superviseur.
            asyncio.get_running_loop().call_later(DELAI_ARRET_S, contexte.arreter)
        return {"demande": demande, "redemarrage": redemarrage}

    @app.delete("/api/emplacement/demande")
    async def annuler() -> dict[str, Any]:
        defaut = _plateforme(contexte).dossier_donnees_defaut()
        return {"annulee": em.annuler_demande(defaut)}

    @app.post("/api/emplacement/ouvrir")
    async def ouvrir() -> dict[str, Any]:
        plateforme = _plateforme(contexte)
        try:
            await asyncio.to_thread(em.ouvrir_dossier, contexte.dossier.racine, plateforme.nom)
        except OSError as exc:
            raise HTTPException(500, f"Impossible d'ouvrir le dossier : {exc}") from None
        return {"ouvert": str(contexte.dossier.racine)}

"""Tâches planifiées : créer, modifier, activer et supprimer un déclencheur (ADR 0060).

- ``GET /api/planification/declencheurs`` : définitions lues dans le fichier, superviseur
  en marche ou non ;
- ``POST /api/planification/declencheurs`` : ``{nom, declencheur}``, nom libre refusé s'il
  existe déjà ;
- ``PUT /api/planification/declencheurs/{nom}`` : remplace la définition ;
- ``PUT /api/planification/declencheurs/{nom}/actif`` : ``{actif}`` ;
- ``DELETE /api/planification/declencheurs/{nom}``.

Chaque écriture passe par :func:`estran.api.configuration.enregistrer` : validation par le
modèle de ``planification.yaml`` (erreurs en français, rattachées au champ), commentaires du
fichier gardés, version précédente dans ``config/.precedent/``. Le superviseur relit le fichier
à chaud ; l'interface n'a donc pas besoin qu'il tourne pour écrire.
"""

from __future__ import annotations

import asyncio
import copy
import re
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from estran.api import configuration
from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["ajouter_routes_taches"]

_NOM = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")


class NouveauDeclencheur(BaseModel):
    nom: str = Field(min_length=1, max_length=100)
    declencheur: dict[str, Any]


class Activation(BaseModel):
    actif: bool


def ajouter_routes_taches(app: FastAPI, contexte: Any) -> None:
    def lire() -> dict[str, Any]:
        try:
            valeur = configuration.decrire(contexte.config, "planification")["valeur"]
        except ErreurConfiguration as exc:
            raise HTTPException(409, str(exc)) from None
        donnees = copy.deepcopy(valeur) if isinstance(valeur, dict) else {}
        if not isinstance(donnees.get("declencheurs"), dict):
            donnees["declencheurs"] = {}
        return donnees

    def ecrire(donnees: dict[str, Any], nom: str) -> dict[str, Any]:
        resultat = configuration.enregistrer(contexte.config, "planification", donnees)
        if not resultat["enregistre"]:
            # Chemins rendus relatifs au déclencheur, pour les rattacher aux champs du formulaire.
            prefixe = ["declencheurs", nom]
            erreurs = [
                {**e, "chemin": e["chemin"][2:] if e["chemin"][:2] == prefixe else e["chemin"]}
                for e in resultat["erreurs"]
            ]
            details = " ; ".join(
                f"{'.'.join(map(str, e['chemin']))} : {e['message']}"
                if e["chemin"]
                else e["message"]
                for e in erreurs
            )
            raise HTTPException(422, f"Tâche refusée : {details}")
        return {"nom": nom, "enregistre": True}

    def existant(donnees: dict[str, Any], nom: str) -> dict[str, Any]:
        trouve = donnees["declencheurs"].get(nom)
        if not isinstance(trouve, dict):
            raise HTTPException(404, f"Tâche planifiée inconnue : {nom}.")
        return trouve

    @app.get("/api/planification/declencheurs")
    async def definitions() -> dict[str, Any]:
        donnees = await asyncio.to_thread(lire)
        return {"fichier": "config/planification.yaml", "declencheurs": donnees["declencheurs"]}

    @app.post("/api/planification/declencheurs", status_code=201)
    async def creer(demande: NouveauDeclencheur) -> dict[str, Any]:
        nom = demande.nom.strip()
        if not _NOM.match(nom):
            raise HTTPException(
                422, "Nom invalide : minuscules, chiffres, - et _ seulement (ex. revue-du-soir)."
            )

        def faire() -> dict[str, Any]:
            donnees = lire()
            if nom in donnees["declencheurs"]:
                raise HTTPException(409, f"Une tâche « {nom} » existe déjà.")
            donnees["declencheurs"][nom] = demande.declencheur
            return ecrire(donnees, nom)

        return await asyncio.to_thread(faire)

    @app.put("/api/planification/declencheurs/{nom}")
    async def modifier(nom: str, declencheur: dict[str, Any]) -> dict[str, Any]:
        def faire() -> dict[str, Any]:
            donnees = lire()
            existant(donnees, nom)
            donnees["declencheurs"][nom] = declencheur
            return ecrire(donnees, nom)

        return await asyncio.to_thread(faire)

    @app.put("/api/planification/declencheurs/{nom}/actif")
    async def activer(nom: str, activation: Activation) -> dict[str, Any]:
        def faire() -> dict[str, Any]:
            donnees = lire()
            existant(donnees, nom)["actif"] = activation.actif
            return ecrire(donnees, nom)

        return await asyncio.to_thread(faire)

    @app.delete("/api/planification/declencheurs/{nom}")
    async def supprimer(nom: str) -> dict[str, Any]:
        def faire() -> dict[str, Any]:
            donnees = lire()
            existant(donnees, nom)
            del donnees["declencheurs"][nom]
            ecrire(donnees, nom)
            return {"nom": nom, "supprime": True}

        return await asyncio.to_thread(faire)

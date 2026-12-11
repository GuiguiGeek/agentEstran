"""Tâches planifiées : créer, modifier, activer et supprimer un déclencheur (ADR 0072).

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
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from estran.api import configuration
from estran.interfaces.erreurs import ErreurConfiguration

__all__ = [
    "ErreurTache",
    "activer",
    "ajouter_routes_taches",
    "creer",
    "lire",
    "remplacer",
    "supprimer",
]

_NOM = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")


class NouveauDeclencheur(BaseModel):
    nom: str = Field(min_length=1, max_length=100)
    declencheur: dict[str, Any]


class Activation(BaseModel):
    actif: bool


class ErreurTache(Exception):
    """Refus d'une écriture, avec le code HTTP qui lui correspond."""

    def __init__(self, statut: int, message: str) -> None:
        super().__init__(message)
        self.statut = statut


def lire(dossier: Path) -> dict[str, Any]:
    """Contenu de ``planification.yaml`` (copie modifiable), ``declencheurs`` toujours présent."""
    try:
        valeur = configuration.decrire(dossier, "planification")["valeur"]
    except ErreurConfiguration as exc:
        raise ErreurTache(409, str(exc)) from None
    donnees = copy.deepcopy(valeur) if isinstance(valeur, dict) else {}
    if not isinstance(donnees.get("declencheurs"), dict):
        donnees["declencheurs"] = {}
    return donnees


def ecrire(dossier: Path, donnees: dict[str, Any], nom: str, *, essai: bool = False) -> None:
    """Valide puis écrit (sauf ``essai``) ; refus expliqué, champs relatifs au déclencheur."""
    if essai:
        erreurs = configuration.valider_saisie(dossier, "planification", donnees)
    else:
        erreurs = configuration.enregistrer(dossier, "planification", donnees)["erreurs"]
    if erreurs:
        prefixe = ["declencheurs", nom]
        details = " ; ".join(
            f"{'.'.join(map(str, e['chemin'][2:] if e['chemin'][:2] == prefixe else e['chemin']))}"
            f" : {e['message']}"
            if e["chemin"]
            else e["message"]
            for e in erreurs
        )
        raise ErreurTache(422, f"Tâche refusée : {details}")


def existant(donnees: dict[str, Any], nom: str) -> dict[str, Any]:
    trouve = donnees["declencheurs"].get(nom)
    if not isinstance(trouve, dict):
        raise ErreurTache(404, f"Tâche planifiée inconnue : {nom}.")
    return trouve


def verifier_nom(nom: str) -> str:
    nom = nom.strip()
    if not _NOM.match(nom):
        raise ErreurTache(
            422, "Nom invalide : minuscules, chiffres, - et _ seulement (ex. revue-du-soir)."
        )
    return nom


def creer(dossier: Path, nom: str, declencheur: dict[str, Any], *, essai: bool = False) -> None:
    nom = verifier_nom(nom)
    donnees = lire(dossier)
    if nom in donnees["declencheurs"]:
        raise ErreurTache(409, f"Une tâche « {nom} » existe déjà.")
    donnees["declencheurs"][nom] = declencheur
    ecrire(dossier, donnees, nom, essai=essai)


def remplacer(dossier: Path, nom: str, declencheur: dict[str, Any], *, essai: bool = False) -> None:
    donnees = lire(dossier)
    existant(donnees, nom)
    donnees["declencheurs"][nom] = declencheur
    ecrire(dossier, donnees, nom, essai=essai)


def activer(dossier: Path, nom: str, actif: bool, *, essai: bool = False) -> None:
    donnees = lire(dossier)
    existant(donnees, nom)["actif"] = actif
    ecrire(dossier, donnees, nom, essai=essai)


def supprimer(dossier: Path, nom: str, *, essai: bool = False) -> None:
    donnees = lire(dossier)
    existant(donnees, nom)
    del donnees["declencheurs"][nom]
    ecrire(dossier, donnees, nom, essai=essai)


def ajouter_routes_taches(app: FastAPI, contexte: Any) -> None:
    async def faire(action: Any, *args: Any) -> None:
        try:
            await asyncio.to_thread(action, contexte.config, *args)
        except ErreurTache as exc:
            raise HTTPException(exc.statut, str(exc)) from None

    @app.get("/api/planification/declencheurs")
    async def definitions() -> dict[str, Any]:
        try:
            donnees = await asyncio.to_thread(lire, contexte.config)
        except ErreurTache as exc:
            raise HTTPException(exc.statut, str(exc)) from None
        return {"fichier": "config/planification.yaml", "declencheurs": donnees["declencheurs"]}

    @app.post("/api/planification/declencheurs", status_code=201)
    async def route_creer(demande: NouveauDeclencheur) -> dict[str, Any]:
        await faire(creer, demande.nom, demande.declencheur)
        return {"nom": demande.nom.strip(), "enregistre": True}

    @app.put("/api/planification/declencheurs/{nom}")
    async def route_modifier(nom: str, declencheur: dict[str, Any]) -> dict[str, Any]:
        await faire(remplacer, nom, declencheur)
        return {"nom": nom, "enregistre": True}

    @app.put("/api/planification/declencheurs/{nom}/actif")
    async def route_activer(nom: str, activation: Activation) -> dict[str, Any]:
        await faire(activer, nom, activation.actif)
        return {"nom": nom, "enregistre": True}

    @app.delete("/api/planification/declencheurs/{nom}")
    async def route_supprimer(nom: str) -> dict[str, Any]:
        await faire(supprimer, nom)
        return {"nom": nom, "supprime": True}

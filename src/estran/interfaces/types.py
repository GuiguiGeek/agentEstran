"""Modèles de données échangés entre modules (ET-CTR-05).

Ce sont des modèles Pydantic sérialisables en JSON. Ils sont volontairement
minimaux : chaque lot les complétera au fil des besoins.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Niveau(StrEnum):
    """Niveaux de modèles utilisés par le routeur."""

    LEGER = "leger"
    STANDARD = "standard"
    EXPERT = "expert"


class EtatCarte(StrEnum):
    """États du cycle de vie d'une carte du kanban."""

    A_FAIRE = "a_faire"
    EN_COURS = "en_cours"
    EN_VALIDATION = "en_validation"
    TERMINE = "termine"
    BLOQUE = "bloque"
    ANNULE = "annule"


class Carte(BaseModel):
    id: str
    projet: str
    titre: str
    description: str = ""
    etat: EtatCarte = EtatCarte.A_FAIRE
    priorite: int = 3
    niveau: Niveau | None = None
    criteres: list[str] = Field(default_factory=list)


class MessageModele(BaseModel):
    """Un message de la conversation envoyée à un modèle."""

    role: str
    contenu: str | list[dict[str, Any]]


class ReponseModele(BaseModel):
    contenu: str
    appels_outils: list[dict[str, Any]] = Field(default_factory=list)
    tokens_entree: int = 0
    tokens_sortie: int = 0
    cout: float = 0.0


class DecisionRoutage(BaseModel):
    niveau: Niveau
    modele: str
    confiance: float
    motif: str


class Verdict(BaseModel):
    valide: bool
    score: float
    motif: str


class Portion(BaseModel):
    """Portion d'un document indexé par le RAG."""

    id: str
    source: str
    chemin: str
    position: int
    texte: str
    titres: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)


class ResultatRecherche(BaseModel):
    portion_id: str
    score: float


class DecisionApprobation(StrEnum):
    AUTORISE = "autorise"
    INTERDIT = "interdit"
    A_APPROUVER = "a_approuver"


class Evenement(BaseModel):
    """Événement ou span de télémétrie (ET-OBS-01)."""

    id_trace: str
    id_parent: str | None = None
    module: str
    nom: str
    debut: datetime
    fin: datetime | None = None
    attributs: dict[str, Any] = Field(default_factory=dict)
    statut: str = "ok"

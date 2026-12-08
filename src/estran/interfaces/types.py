"""Modèles de données échangés entre modules (ET-CTR-05).

Ce sont des modèles Pydantic sérialisables en JSON. Ils sont volontairement
minimaux : chaque lot les complétera au fil des besoins.
"""

import secrets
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
    """États du cycle de vie d'une carte du kanban (EF-KAN-02, section 3)."""

    A_FAIRE = "a_faire"
    EN_COURS = "en_cours"
    EN_ATTENTE_APPROBATION = "en_attente_approbation"
    EN_VALIDATION = "en_validation"
    TERMINE = "termine"
    BLOQUE = "bloque"
    ANNULE = "annule"


class ModeValidation(StrEnum):
    """Façon de valider une carte avant « Terminé » (EF-KAN-06)."""

    AUTO_EVALUATION = "auto_evaluation"
    TESTS = "tests"
    HUMAIN = "humain"


class Acteur(StrEnum):
    """Qui demande une transition : l'agent qui travaille ou le propriétaire."""

    AGENT = "agent"
    PROPRIETAIRE = "proprietaire"


class Carte(BaseModel):
    """Carte du kanban (EF-KAN-03).

    ``projet`` est le nom du projet. La priorité va de 1 (la plus haute) à 5. ``niveau`` est
    un nom de niveau du routeur, paramétrable (EF-ROUT-01). Les champs à partir de
    ``nb_escalades`` sont tenus par le kanban et ignorés à la création.
    """

    id: str = ""
    projet: str
    titre: str
    description: str = ""
    etat: EtatCarte = EtatCarte.A_FAIRE
    priorite: int = Field(default=3, ge=1, le=5)
    niveau: str | None = None
    budget: float | None = None
    echeance: datetime | None = None
    criteres: list[str] = Field(default_factory=list)
    mode_validation: ModeValidation | None = None
    auteur: str = "proprietaire"
    agent: str | None = None
    parent: str | None = None
    dependances: list[str] = Field(default_factory=list)
    nb_escalades: int = 0
    rang: int = 0
    motif: str | None = None
    verrou_agent: str | None = None
    verrou_echeance: datetime | None = None
    revision: int = 0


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
    #: SHA-256 du texte : une portion inchangée n'est pas retraitée (spécifications 7.1).
    empreinte: str = ""


class ResultatRecherche(BaseModel):
    portion_id: str
    score: float


class DecisionApprobation(StrEnum):
    AUTORISE = "autorise"
    INTERDIT = "interdit"
    A_APPROUVER = "a_approuver"


class StatutEvenement(StrEnum):
    OK = "ok"
    ERREUR = "erreur"
    ANNULE = "annule"


def nouvel_id_span() -> str:
    """Identifiant de span au format OpenTelemetry : 8 octets en hexadécimal."""
    return secrets.token_hex(8)


def nouvel_id_trace() -> str:
    """Identifiant de trace au format OpenTelemetry : 16 octets en hexadécimal."""
    return secrets.token_hex(16)


class Evenement(BaseModel):
    """Span ou événement ponctuel de télémétrie (ET-OBS-01, EF-MON-01 et 02).

    Un span couvre une opération (``fin`` renseignée à sa clôture) ; un événement ponctuel a
    ``fin == debut``. Les spans d'une même trace s'imbriquent par ``id_parent`` : boucle,
    puis tour, puis appel de modèle ou d'outil. Le nom suit la règle ``<module>.<opération>``.
    """

    id_trace: str = Field(default_factory=nouvel_id_trace)
    id_span: str = Field(default_factory=nouvel_id_span)
    id_parent: str | None = None
    module: str
    nom: str
    debut: datetime
    fin: datetime | None = None
    attributs: dict[str, Any] = Field(default_factory=dict)
    statut: StatutEvenement = StatutEvenement.OK

    @property
    def duree_ms(self) -> float | None:
        if self.fin is None:
            return None
        return (self.fin - self.debut).total_seconds() * 1000

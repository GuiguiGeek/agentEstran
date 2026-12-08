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
    """Un message de la conversation envoyée à un modèle.

    ``appels_outils`` porte les appels demandés par un message ``assistant`` (format de
    ``ReponseModele.appels_outils`` : ``id``, ``nom``, ``arguments``) ; ``id_appel`` relie un
    message ``tool`` (résultat d'outil) à l'appel qu'il satisfait.
    """

    role: str
    contenu: str | list[dict[str, Any]]
    appels_outils: list[dict[str, Any]] = Field(default_factory=list)
    id_appel: str | None = None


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


class StatutAction(StrEnum):
    """Cycle d'une action à effet externe dans le journal (ET-BCL-01).

    « Prévue » avant toute exécution, « en cours » juste avant l'appel, puis « faite » ou
    « échouée ». Au redémarrage, une action restée « en cours » devient « inconnue » : on ne
    sait pas si l'effet a eu lieu, elle part en vérification ou en approbation.
    """

    PREVUE = "prevue"
    EN_COURS = "en_cours"
    FAITE = "faite"
    ECHOUEE = "echouee"
    INCONNUE = "inconnue"


class StatutBoucle(StrEnum):
    """Issue d'une boucle (une tentative de traitement d'une carte)."""

    EN_COURS = "en_cours"
    #: Validée : la carte est terminée.
    TERMINEE = "terminee"
    #: Validation refusée : la carte repart au niveau supérieur ou se bloque.
    ECHOUEE = "echouee"
    #: Attend le propriétaire (approbation d'une action ou validation humaine).
    SUSPENDUE = "suspendue"
    #: Coupe-circuit, budget atteint ou erreur permanente : carte « Bloqué ».
    INTERROMPUE = "interrompue"
    #: Le bail a été perdu : une autre boucle a repris la carte.
    ABANDONNEE = "abandonnee"


class ActionJournal(BaseModel):
    """Une ligne du journal d'actions, à ajout seul (spécifications techniques 5.1)."""

    id: str
    boucle: str
    outil: str
    parametres: dict[str, Any] = Field(default_factory=dict)
    cle_idempotence: str
    statut: StatutAction = StatutAction.PREVUE
    resultat: str | None = None


class PointReprise(BaseModel):
    """Dernière étape terminée d'une boucle et l'état sérialisé qui permet d'en repartir."""

    boucle: str
    etape: str
    contexte: dict[str, Any] = Field(default_factory=dict)
    actions_en_cours: list[str] = Field(default_factory=list)
    date: datetime | None = None


class Recu(BaseModel):
    """Reçu d'une boucle (EF-KAN-08, EF-TDB-06) : ce qu'elle a coûté et produit.

    ``decisions`` et ``sources`` se rempliront avec la bible (lot 2) et le RAG (lot 3).
    """

    carte: str
    boucle: str
    statut: StatutBoucle
    motif: str = ""
    niveau: str | None = None
    modeles: list[str] = Field(default_factory=list)
    debut: datetime
    fin: datetime
    duree_s: float = 0.0
    tours: int = 0
    tokens_entree: int = 0
    tokens_sortie: int = 0
    cout: float = 0.0
    actions: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    verdict: Verdict | None = None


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

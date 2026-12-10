"""Profils d'agents, salons du forum et règles du bus (lot 6, ADR 0027).

Ce module ne fait que des règles pures et la lecture de ``config/agents.yaml`` (relu à
chaud) ; le bus lui-même vit dans ``estran.modules.bus``.

- :class:`ProfilAgent` : le profil d'un agent (EF-AGT-01). Rôle, description, compétences,
  projets et abonnements alimentent l'annuaire et le bus ; ``modeles``, ``outils`` et
  ``canaux`` sont tenus ici et appliqués par leurs modules (routeur, outils, canaux). Les
  règles d'approbation et les budgets d'un agent restent dans ``politique.yaml`` et
  ``budgets.yaml``, qui les règlent déjà par agent.
- :class:`LimitesBus` : quotas, taille, ping-pong et délégation (EF-FOR-04, EF-COO-03).
- :func:`concerne` : un message est-il pour cette identité (ET-BUS-03) ?
- :func:`allers_retours` : compte les alternances entre deux auteurs (ET-BUS-04).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from estran.core.ressources import ConfigRessource, ressources_par_defaut
from estran.core.yaml_source import lire_yaml, valider
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.types import (
    AUTEUR_PROPRIETAIRE,
    EspaceMessage,
    MessageBus,
)

__all__ = [
    "SALON_GENERAL",
    "Abonnements",
    "ConfigAgents",
    "ConfigResumes",
    "ConfigSousAgents",
    "LimitesBus",
    "ProfilAgent",
    "Salon",
    "allers_retours",
    "charger_agents",
    "cle_canal",
    "concerne",
    "dossier_profils",
    "fichiers_profils",
    "normaliser_mot",
]

SALON_GENERAL = "general"
_NOM_SALON = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def normaliser_mot(mot: str) -> str:
    """Mot-clé comparable : minuscules, sans accents ni ``#`` de tête."""
    sans_accents = unicodedata.normalize("NFKD", mot).encode("ascii", "ignore").decode()
    return sans_accents.strip().lstrip("#").lower()


class Salon(_Strict):
    """Salon thématique du forum (EF-FOR-01)."""

    nom: str
    description: str = ""

    @field_validator("nom")
    @classmethod
    def _nom(cls, valeur: str) -> str:
        if not _NOM_SALON.match(valeur):
            raise ValueError(
                "nom de salon : minuscules, chiffres, « - » ou « _ », 63 caractères au plus"
            )
        return valeur


class Abonnements(_Strict):
    """Ce qu'un agent reçoit du forum (EF-FOR-03)."""

    salons: list[str] = Field(default_factory=lambda: [SALON_GENERAL])
    mots_cles: list[str] = Field(default_factory=list)


class ProfilAgent(_Strict):
    """Profil d'un agent (EF-AGT-01)."""

    titre: str = ""
    role: str = "generaliste"
    description: str = ""
    #: Compétences publiées dans l'annuaire (EF-AGT-06).
    competences: list[str] = Field(default_factory=list)
    projets: list[str] = Field(default_factory=list)
    #: Modèle par niveau (nom du registre) ; vide : affectations de roles.yaml.
    modeles: dict[str, str] = Field(default_factory=dict)
    #: Outils permis ; vide : ceux que la politique autorise.
    outils: list[str] = Field(default_factory=list)
    #: Canaux vers le propriétaire ; vide : ceux d'estran.yaml.
    canaux: list[str] = Field(default_factory=list)
    abonnements: Abonnements = Field(default_factory=Abonnements)
    accepte_delegations: bool = True
    #: L'agent peut lancer des sous-agents à contexte neuf (EF-COO-02, ADR 0029).
    sous_agents: bool = True
    #: Suspendu par la configuration : le superviseur ne le lance pas (EF-AGT-05, ADR 0036).
    suspendu: bool = False
    #: Priorité dans les files des ressources partagées, 1 la plus haute (EF-AGT-04).
    priorite: int = Field(default=3, ge=1, le=5)
    #: Quota par ressource partagée, en secondes d'usage par heure glissante.
    quotas: dict[str, int] = Field(default_factory=dict)


class ConfigSousAgents(_Strict):
    """Sous-agents éphémères (EF-COO-02, ET-BUS-08, ADR 0029)."""

    actif: bool = True
    #: Durée maximale d'une mission ; au-delà, le processus enfant est arrêté.
    delai_s: int = Field(default=600, ge=10, le=86_400)
    #: Plafond de coût d'une mission ; jamais plus que ce qui reste du budget de la carte.
    plafond_cout: float = Field(default=0.5, gt=0)
    #: Sous-agents simultanés par agent.
    simultanes: int = Field(default=2, ge=1, le=16)


class ConfigResumes(_Strict):
    """Résumés périodiques du forum par le modèle du rôle « resume_forum » (EF-FOR-05)."""

    actif: bool = True
    #: Écart minimal entre deux résumés d'un même salon.
    intervalle_minutes: int = Field(default=60, ge=1)
    #: Nouveaux messages nécessaires pour justifier un résumé.
    messages_min: int = Field(default=5, ge=1)
    #: Messages au plus par résumé (les plus récents).
    messages_max: int = Field(default=200, ge=1, le=2000)
    #: Vérification par chaque agent des salons auxquels il est abonné.
    verification_s: int = Field(default=60, ge=5)


class LimitesBus(_Strict):
    """Garde-fous du bus, appliqués par le bus lui-même (ET-BUS-04)."""

    #: Messages par agent et par heure, forum et canaux directs confondus (EF-FOR-04).
    messages_par_heure: int = Field(default=60, ge=1)
    #: Taille maximale du contenu d'un message, en caractères.
    taille_max: int = Field(default=8000, ge=100)
    #: Ping-pong : au-delà de N allers-retours entre deux agents sur un fil en M minutes,
    #: le fil est coupé (EF-COO-03).
    ping_pong_allers_retours: int = Field(default=6, ge=2)
    ping_pong_minutes: int = Field(default=10, ge=1)
    #: Profondeur de délégation maximale (EF-COO-03).
    profondeur_delegation: int = Field(default=2, ge=1, le=10)
    #: Délai par défaut d'une requête (EF-DIR-02).
    delai_requete_s: int = Field(default=3600, ge=1)
    #: Période de relève du bus par les agents.
    intervalle_releve_s: float = Field(default=2.0, gt=0, le=60)
    #: Période à laquelle un agent sans travail regarde le kanban partagé (EF-COO-04) :
    #: chaque regard lit trois colonnes de son kanban (ADR 0053).
    intervalle_kanban_partage_s: float = Field(default=15.0, gt=0, le=3600)


class ConfigAgents(_Strict):
    """Contenu de ``config/agents.yaml``."""

    version_format: int = 1
    salons: list[Salon] = Field(
        default_factory=lambda: [Salon(nom=SALON_GENERAL, description="Discussions communes")]
    )
    limites: LimitesBus = Field(default_factory=LimitesBus)
    sous_agents: ConfigSousAgents = Field(default_factory=ConfigSousAgents)
    resumes: ConfigResumes = Field(default_factory=ConfigResumes)
    #: Ressources partagées de la machine et leur capacité (EF-AGT-04, ADR 0040).
    ressources: dict[str, ConfigRessource] = Field(default_factory=ressources_par_defaut)
    agents: dict[str, ProfilAgent] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _coherence(self) -> ConfigAgents:
        noms = [s.nom for s in self.salons]
        if len(set(noms)) != len(noms):
            raise ValueError("salons : un nom apparaît deux fois")
        connus = set(noms)
        for nom, profil in self.agents.items():
            inconnus = sorted(set(profil.abonnements.salons) - connus)
            if inconnus:
                raise ValueError(f"agents.{nom}.abonnements : salon inconnu {', '.join(inconnus)}")
            sans_file = sorted(set(profil.quotas) - set(self.ressources))
            if sans_file:
                raise ValueError(f"agents.{nom}.quotas : ressource inconnue {', '.join(sans_file)}")
        return self

    def profil(self, agent: str) -> ProfilAgent:
        """Profil de l'agent ; un agent sans profil a le profil par défaut."""
        return self.agents.get(agent) or ProfilAgent()

    def salon_existe(self, nom: str) -> bool:
        return any(s.nom == nom for s in self.salons)


def dossier_profils(fichier: Path) -> Path:
    """Dossier ``agents.d`` à côté d'``agents.yaml`` : un profil par fichier ``<nom>.yaml``,
    écrit par ``estran agents creer`` ou le tableau de bord (EF-AGT-05, ADR 0036)."""
    return fichier.parent / "agents.d"


def fichiers_profils(fichier: Path) -> list[Path]:
    dossier = dossier_profils(fichier)
    return sorted(dossier.glob("*.yaml")) if dossier.is_dir() else []


def charger_agents(fichier: Path) -> ConfigAgents:
    """Charge ``agents.yaml`` et les profils d'``agents.d/`` ; absent, un salon « general »
    et des profils par défaut. Un même agent ne peut pas être décrit aux deux endroits."""
    config = valider(lire_yaml(fichier), ConfigAgents) if fichier.is_file() else ConfigAgents()
    ajouts: dict[str, ProfilAgent] = {}
    for chemin in fichiers_profils(fichier):
        nom = chemin.stem
        if nom in config.agents:
            raise ErreurConfiguration(
                f"{chemin} : l'agent « {nom} » est déjà décrit dans {fichier.name} ; "
                "garder un seul des deux profils."
            )
        ajouts[nom] = valider(lire_yaml(chemin), ProfilAgent)
    if not ajouts:
        return config
    donnees = config.model_dump()
    donnees["agents"] = {**donnees["agents"], **{n: p.model_dump() for n, p in ajouts.items()}}
    try:
        return ConfigAgents.model_validate(donnees)
    except ValidationError as exc:
        raise ErreurConfiguration(f"{dossier_profils(fichier)} : {exc}") from exc


def cle_canal(membres: Iterable[str]) -> str:
    """Clé d'un canal direct : un seul canal par groupe de membres, quel que soit l'ordre."""
    return "+".join(sorted(set(membres)))


def concerne(
    message: MessageBus,
    identite: str,
    *,
    salons: Sequence[str] = (),
    mots_cles: Sequence[str] = (),
    membres_canal: Sequence[str] = (),
) -> bool:
    """Le message est-il distribué à ``identite`` (EF-FOR-03, EF-DIR-05, ET-BUS-03) ?

    - jamais ses propres messages, ni un message modéré ;
    - le propriétaire reçoit tout (il lit tous les canaux) ;
    - direct : les membres du canal et les destinataires ;
    - forum : un destinataire nommé, un salon suivi, un mot-clé suivi, ou la réponse à
      l'une de ses requêtes (``meta.pour``).
    """
    if message.auteur == identite or message.modere:
        return False
    if identite == AUTEUR_PROPRIETAIRE:
        return True
    if identite in message.destinataires or message.meta.get("pour") == identite:
        return True
    if message.espace is EspaceMessage.DIRECT:
        return identite in membres_canal
    if message.canal in salons:
        return True
    suivis = {normaliser_mot(m) for m in mots_cles}
    return any(normaliser_mot(m) in suivis for m in message.mots_cles)


def allers_retours(auteurs: Sequence[str], a: str, b: str) -> int:
    """Nombre de passages de parole entre ``a`` et ``b`` dans la suite ``auteurs``.

    Les messages des autres auteurs sont ignorés ; « a b a b » compte trois passages.
    """
    passages = 0
    precedent: str | None = None
    for auteur in auteurs:
        if auteur not in (a, b):
            continue
        if precedent is not None and auteur != precedent:
            passages += 1
        precedent = auteur
    return passages

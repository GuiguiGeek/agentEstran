"""Sous-agents à contexte neuf pour une mission courte (EF-COO-02, ET-BUS-08, ADR 0029).

Un agent confie une mission courte à un sous-agent : un processus enfant éphémère qui part
d'un contexte vide, traite la mission comme une carte de son propre kanban temporaire, rend
un épisode structuré (résultat, décisions, actions, coût) puis disparaît avec tout son
contexte.

Ce module tient les règles pures et l'outil ``sous_agent`` ; le lancement du processus vit
dans ``estran.modules.superviseur.sous_agent``.

- Profil réduit, jamais élargi : les outils sont ceux de l'agent parent, restreints à la
  liste demandée ; le sous-agent n'a ni outils de coordination, ni mémoire, ni sous-agents
  (profondeur 1). La politique d'approbation est celle du parent ; une action qui attendrait
  l'approbation du propriétaire est refusée au sous-agent, qui le signale dans son épisode.
- Budget : la mission est plafonnée par ``sous_agents.plafond_cout`` et par ce qui reste du
  budget de la carte du parent ; sa consommation est rattachée à cette carte et payée par
  qui paie la carte (le demandeur pour une carte déléguée).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from estran.core.budgets import GardienBudgets
from estran.core.evenements import signaler
from estran.core.multi_agents import ConfigAgents
from estran.interfaces.outils import PolitiqueApprobation
from estran.interfaces.stockage import Kanban
from estran.interfaces.types import (
    CategorieAction,
    DecisionApprobation,
    Evaluation,
    StatutEvenement,
)

__all__ = [
    "OUTILS_EXCLUS",
    "Episode",
    "LanceurSousAgents",
    "Mission",
    "OutilSousAgent",
    "PolitiqueSousAgent",
    "StatutEpisode",
    "plafond_mission",
    "restreindre_outils",
]

#: Outils jamais donnés à un sous-agent : coordination, mémoire et sous-agents eux-mêmes
#: (ils agissent hors du contexte éphémère), kanban et canaux du parent.
OUTILS_EXCLUS = frozenset({
    "sous_agent", "deleguer", "annuaire", "publier_forum", "ecrire_agents", "lire_messages",
    "partager_carte", "rappel", "competence", "creer_carte", "lister_cartes",
    "notifier_proprietaire", "envoyer_message_agent",
    # Git : le sous-agent ne publie ni n'intègre ; il rend sa branche au parent (ADR 0094).
    "git_publier", "git_integrer",
})  # fmt: skip

#: Longueur maximale du résultat rendu au parent, en caractères.
RESULTAT_MAX = 8000


class StatutEpisode(StrEnum):
    REUSSI = "reussi"
    ECHEC = "echec"
    #: Le sous-agent a eu besoin de ce qu'il n'a pas (approbation, budget épuisé).
    BLOQUE = "bloque"
    DELAI = "delai"


class Mission(BaseModel):
    """Ce que le parent confie au sous-agent ; transmise au processus enfant en JSON."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    parent: str
    titre: str
    consignes: str
    criteres: list[str] = Field(default_factory=list)
    #: Outils permis ; ``None`` : tous ceux du parent (hors exclus).
    outils: list[str] | None = None
    plafond_cout: float = Field(gt=0)
    niveau: str | None = None
    projet: str | None = None
    #: Carte du parent : la consommation du sous-agent lui est rattachée.
    carte_parent: str | None = None
    #: Agent qui paie (le parent, ou le demandeur d'une carte déléguée).
    payeur: str
    delai_s: int = Field(ge=1)


class Episode(BaseModel):
    """Ce que le sous-agent rend avant de disparaître (ET-BUS-08)."""

    model_config = ConfigDict(extra="forbid")

    mission: str
    statut: StatutEpisode
    resultat: str = ""
    motif: str = ""
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    cout: float = 0.0
    tokens_entree: int = 0
    tokens_sortie: int = 0
    tours: int = 0
    duree_s: float = 0.0
    outils: list[str] = Field(default_factory=list)
    #: Par dépôt touché : branche éphémère (``None`` si aucun commit), commit de départ,
    #: commits, fichiers modifiés et travail non enregistré perdu (ADR 0094).
    git: list[dict[str, Any]] = Field(default_factory=list)

    def resume(self) -> dict[str, Any]:
        """Ce que garde le reçu du parent : sans le résultat complet."""
        return {
            "mission": self.mission, "statut": self.statut.value, "motif": self.motif,
            "cout": self.cout, "tours": self.tours, "duree_s": self.duree_s,
            "actions": len(self.actions), "outils": list(self.outils),
            "git": [
                {"depot": g.get("depot"), "branche": g.get("branche"),
                 "commits": len(g.get("commits") or [])}
                for g in self.git
            ],
        }  # fmt: skip


class LanceurSousAgents(Protocol):
    """Lance un sous-agent et attend son épisode (le lanceur ne lève pas : un échec du
    processus devient un épisode en échec)."""

    async def lancer(self, mission: Mission) -> Episode: ...


def restreindre_outils(
    disponibles: Sequence[str], demandes: Sequence[str] | None
) -> tuple[list[str], list[str]]:
    """Outils du sous-agent et outils demandés refusés : jamais plus que le parent."""
    permis = [n for n in disponibles if n not in OUTILS_EXCLUS]
    if demandes is None:
        return sorted(permis), []
    voulus = {str(n) for n in demandes}
    return sorted(voulus & set(permis)), sorted(voulus - set(permis))


def plafond_mission(demande: float | None, config: float, reste_carte: float | None) -> float:
    """Plafond d'une mission : le plus petit de la demande, de la config et du reste."""
    plafond = min(config, demande) if demande is not None and demande > 0 else config
    if reste_carte is not None:
        plafond = min(plafond, reste_carte)
    return max(0.0, plafond)


class PolitiqueSousAgent:
    """Politique du parent, sans attente : ce qui demanderait le propriétaire est refusé.

    Un sous-agent ne peut pas attendre une approbation (son contexte serait détruit avant la
    réponse) : il rend la main au parent, qui refera l'action en passant par le circuit
    d'approbation habituel.
    """

    def __init__(self, politique: PolitiqueApprobation, outils: Sequence[str]) -> None:
        self._politique = politique
        self._outils = frozenset(outils)

    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Evaluation:
        if str(action.get("outil")) not in self._outils:
            return Evaluation(
                decision=DecisionApprobation.INTERDIT, motif="Outil hors de la mission."
            )
        evaluation = await self._politique.evaluer(action, contexte)
        if evaluation.decision is DecisionApprobation.A_APPROUVER:
            return evaluation.model_copy(
                update={
                    "decision": DecisionApprobation.INTERDIT,
                    "motif": (
                        "Un sous-agent ne peut pas attendre l'approbation du propriétaire : "
                        "décris l'action dans ton résultat, l'agent parent la demandera. "
                        + evaluation.motif
                    ).strip(),
                }
            )
        return evaluation

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        return outil in self._outils and self._politique.outil_permis(outil, agent, projet)


class OutilSousAgent:
    """Outil ``sous_agent`` : confier une mission courte à un sous-agent à contexte neuf."""

    def __init__(
        self,
        agent: str,
        lanceur: LanceurSousAgents,
        config: Callable[[], ConfigAgents],
        outils_parent: Callable[[], Sequence[str]],
        *,
        kanban: Kanban | None = None,
        budgets: GardienBudgets | None = None,
        imputation: Callable[[str | None], str | None] | None = None,
    ) -> None:
        self.agent = agent
        self._lanceur = lanceur
        self._config = config
        self._outils_parent = outils_parent
        self._kanban = kanban
        self._budgets = budgets
        self._imputation = imputation
        self._simultanes: asyncio.Semaphore | None = None
        self._limite = 0

    def decrire(self) -> dict[str, Any]:
        return {
            "nom": "sous_agent",
            "description": (
                "Confie une mission courte et bien délimitée à un sous-agent qui part d'un "
                "contexte vide (il ne voit ni ta conversation ni ta mémoire : donne-lui tout "
                "ce qu'il faut). Il rend un épisode : résultat, actions, coût (imputé à ta "
                "carte). Il n'a que les outils demandés parmi les tiens, ne peut pas attendre "
                "d'approbation ni lancer d'autres sous-agents. Attend sa fin. Sur un dépôt "
                "git déjà préparé, il travaille dans un arbre à lui (plusieurs sous-agents "
                "en parallèle sans collision) et rend une branche estran/sa-… : la relire "
                "avec git_etat (branche) puis l'intégrer avec git_integrer."
            ),
            "parametres": {
                "type": "object",
                "properties": {
                    "titre": {"type": "string", "description": "Titre court de la mission."},
                    "consignes": {
                        "type": "string",
                        "description": "Tout ce que le sous-agent doit savoir et faire.",
                    },
                    "criteres": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Critères d'acceptation du résultat.",
                    },
                    "outils": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Outils permis (parmi les tiens) ; absent : tous.",
                    },
                    "plafond_cout": {
                        "type": "number",
                        "description": "Coût maximal ; borné par la config et ta carte.",
                    },
                    "niveau": {"type": "string", "enum": ["leger", "standard", "expert"]},
                },
                "required": ["titre", "consignes"],
            },
            "categories": [CategorieAction.LECTURE.value],
            "plateformes": ["*"],
            # Ses outils écrivent peut-être : jamais dans la recherche proactive (ADR 0033).
            "hors_proactif": True,
        }

    def _semaphore(self, simultanes: int) -> asyncio.Semaphore:
        if self._simultanes is None or self._limite != simultanes:
            self._simultanes = asyncio.Semaphore(simultanes)
            self._limite = simultanes
        return self._simultanes

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        config = self._config()
        if not config.sous_agents.actif or not config.profil(self.agent).sous_agents:
            return "Erreur : les sous-agents sont désactivés pour cet agent (agents.yaml)."
        outils, refuses = restreindre_outils(
            list(self._outils_parent()), _liste(parametres.get("outils"))
        )
        if refuses:
            return f"Erreur : outils indisponibles pour un sous-agent : {', '.join(refuses)}."
        id_carte = contexte.get("carte")
        reste: float | None = None
        if self._budgets is not None and self._kanban is not None and id_carte:
            reste = await self._budgets.reste_carte(await self._kanban.lire(str(id_carte)))
        demande = parametres.get("plafond_cout")
        plafond = plafond_mission(
            float(demande) if isinstance(demande, int | float) else None,
            config.sous_agents.plafond_cout, reste,
        )  # fmt: skip
        if plafond <= 0:
            return "Erreur : le budget de la carte est épuisé, pas de sous-agent possible."
        payeur = self._imputation(id_carte) if self._imputation and id_carte else None
        mission = Mission(
            parent=self.agent, titre=str(parametres.get("titre") or "Mission")[:200],
            consignes=str(parametres.get("consignes") or ""),
            criteres=[str(c) for c in parametres.get("criteres") or []],
            outils=outils, plafond_cout=plafond,
            niveau=str(parametres["niveau"]) if parametres.get("niveau") else None,
            projet=contexte.get("projet"), carte_parent=str(id_carte) if id_carte else None,
            payeur=payeur or self.agent, delai_s=config.sous_agents.delai_s,
        )  # fmt: skip
        async with self._semaphore(config.sous_agents.simultanes):
            signaler("sous_agent.lancement", mission=mission.id, outils=outils, plafond=plafond)
            episode = await self._lanceur.lancer(mission)
        signaler(
            "sous_agent.episode", mission=mission.id, statut_episode=episode.statut.value,
            cout=episode.cout,
            statut=StatutEvenement.OK if episode.statut is StatutEpisode.REUSSI
            else StatutEvenement.ERREUR,
        )  # fmt: skip
        # La boucle ajoute ce coût à celui de la carte et garde le résumé dans le reçu.
        contexte["cout_annexe"] = episode.cout
        contexte["episode"] = episode.resume()
        return {
            "mission": mission.id, "statut": episode.statut.value, "motif": episode.motif,
            "resultat": episode.resultat[:RESULTAT_MAX], "decisions": episode.decisions,
            "actions": episode.actions, "cout": round(episode.cout, 6), "tours": episode.tours,
            **({"git": episode.git} if episode.git else {}),
        }  # fmt: skip


def _liste(valeur: Any) -> list[str] | None:
    if valeur is None:
        return None
    if isinstance(valeur, str):
        return [valeur]
    if isinstance(valeur, Sequence | Mapping):
        return [str(v) for v in valeur]
    return None

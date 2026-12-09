"""Ressources partagées des agents d'une machine (EF-AGT-04, ADR 0040) : règles pures.

L'embedding local, le modèle local et le CPU (exécutions en bac à sable) sont partagés
par tous les agents de la machine. Chacun passe par une file dans ``commun.db`` :

- une **capacité** par ressource : combien d'usages à la fois ;
- une **priorité** par agent (1 la plus haute, comme les cartes), dans son profil ;
- un **quota** par agent et par ressource : secondes d'usage par heure glissante. Un agent
  au-delà de son quota n'est servi que si aucun autre agent n'attend : la ressource ne
  reste jamais inutilisée (file « work-conserving »), mais les autres passent devant.

Entre deux demandes de même rang, la plus ancienne passe d'abord (pas de famine).
Ce module ne fait que le choix ; la file elle-même vit dans ``estran.modules.ressources``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "CPU",
    "EMBEDDING",
    "MODELE_LOCAL",
    "ConfigRessource",
    "Demande",
    "choisir",
    "ressources_par_defaut",
]

EMBEDDING = "embedding"
MODELE_LOCAL = "modele_local"
CPU = "cpu"


class ConfigRessource(BaseModel):
    """Une ressource partagée."""

    model_config = ConfigDict(extra="forbid")

    #: Usages simultanés.
    capacite: int = Field(default=1, ge=1, le=64)
    #: Durée sans nouvelles d'un processus au-delà de laquelle son jeton est écarté.
    bail_s: int = Field(default=60, ge=5, le=3600)


def ressources_par_defaut() -> dict[str, ConfigRessource]:
    return {
        EMBEDDING: ConfigRessource(capacite=1),
        MODELE_LOCAL: ConfigRessource(capacite=1),
        CPU: ConfigRessource(capacite=2),
    }


@dataclass(frozen=True)
class Demande:
    """Un jeton en attente, vu par la règle de choix."""

    id: str
    agent: str
    priorite: int
    demande_le: datetime


def choisir(
    attente: Sequence[Demande],
    usage_s: Mapping[str, float],
    quotas_s: Mapping[str, float | None],
) -> Demande | None:
    """Prochaine demande à servir : d'abord les agents dans leur quota, puis la priorité,
    puis l'ancienneté. ``usage_s`` : secondes consommées dans l'heure par agent ;
    ``quotas_s`` : quota de l'agent pour cette ressource (``None`` : sans quota)."""
    if not attente:
        return None

    def hors_quota(d: Demande) -> bool:
        quota = quotas_s.get(d.agent)
        return quota is not None and usage_s.get(d.agent, 0.0) >= quota

    return min(attente, key=lambda d: (hors_quota(d), d.priorite, d.demande_le, d.id))

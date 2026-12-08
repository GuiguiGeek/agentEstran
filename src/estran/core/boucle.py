"""Boucle agentique (squelette, lot 1).

Étapes prévues (spécifications techniques, section 6.1), chacune précédée de l'écriture
d'un point de reprise : sélection, préparation du contexte, routage, tours, validation,
curation asynchrone, clôture.
"""

from __future__ import annotations

from enum import StrEnum


class EtapeBoucle(StrEnum):
    SELECTION = "selection"
    PREPARATION = "preparation"
    ROUTAGE = "routage"
    TOURS = "tours"
    VALIDATION = "validation"
    CURATION = "curation"
    CLOTURE = "cloture"


class BoucleAgentique:
    """À implémenter au lot 1."""

    async def executer_une_carte(self) -> None:
        raise NotImplementedError("Boucle agentique : prévue au lot 1.")

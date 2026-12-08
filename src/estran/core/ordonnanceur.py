"""Ordonnanceur des cartes (ET-BUS-07, spécifications techniques 6.1, étape « sélection »).

Prend la carte éligible de plus haute priorité (dépendances terminées) et la verrouille par
mise à jour conditionnelle en base, à travers le contrat ``Kanban``. Une carte dont le bail a
expiré (agent arrêté en pleine boucle) est reprise en premier. Le contrôle du budget
disponible arrive avec les budgets (lot 4).
"""

from __future__ import annotations

from estran.interfaces.stockage import Kanban
from estran.interfaces.types import Carte

BAIL_PAR_DEFAUT_S = 300


class Ordonnanceur:
    def __init__(self, kanban: Kanban, agent: str, bail_s: int = BAIL_PAR_DEFAUT_S) -> None:
        self._kanban = kanban
        self._agent = agent
        self._bail_s = bail_s

    async def prochaine_carte(self, projet: str | None = None) -> Carte | None:
        """Carte prise et verrouillée pour cet agent, ou ``None`` s'il n'y a rien à faire."""
        return await self._kanban.prendre_prochaine(self._agent, self._bail_s, projet)

    async def renouveler_bail(self, id_carte: str) -> bool:
        """À appeler pendant une longue boucle ; faux si la carte a été reprise ailleurs."""
        return await self._kanban.verrouiller(id_carte, self._agent, self._bail_s)

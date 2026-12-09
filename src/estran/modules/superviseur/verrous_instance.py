"""Verrous d'instance tenus par le superviseur (ET-SAV-05, EF-MIG-05, ADR 0042).

Avant de lancer un agent, le superviseur prend son verrou dans le dépôt d'état
(``agents/<agent>/instance.lock``) ; il le renouvelle tant qu'il tourne et le libère à
l'arrêt. Le verrou voyage avec chaque point de sauvegarde et chaque envoi au distant : une
autre machine qui restaure cet état voit que l'agent tourne ici.

Un verrou valide d'une autre machine empêche le lancement (le superviseur réessaie avec son
délai croissant, jusqu'à la fin du bail). Un verrou périmé d'une autre machine ne se reprend
qu'après confirmation : ``estran migration reprendre <agent>`` ou l'interface.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from pathlib import Path

from estran.core.evenements import signaler
from estran.core.superviseur import LanceurAgent, ProcessusAgent
from estran.interfaces.types import StatutEvenement
from estran.persistance.sauvegarde.verrou import (
    IdentiteMachine,
    VerrouInstance,
    VerrouOccupe,
    VerrouPerime,
)

journal = logging.getLogger("estran.superviseur")

#: Renouvellement : bien avant la fin du bail de 10 minutes.
PERIODE_RENOUVELLEMENT_S = 180.0


class VerrouAilleurs(RuntimeError):
    """L'agent tourne (ou a tourné sans s'arrêter proprement) sur une autre machine."""


class VerrousInstance:
    """Verrous des agents lancés par ce superviseur."""

    def __init__(self, depot: Path, machine: IdentiteMachine) -> None:
        self.depot = depot
        self.machine = machine
        self._tenus: set[str] = set()
        self._verrou = threading.Lock()

    def _verrou_de(self, agent: str) -> VerrouInstance:
        return VerrouInstance(self.depot, agent, self.machine)

    def prendre(self, agent: str) -> None:
        try:
            self._verrou_de(agent).acquerir()
        except VerrouOccupe as exc:
            signaler("superviseur.verrou_instance", statut=StatutEvenement.ERREUR, agent=agent)
            raise VerrouAilleurs(str(exc)) from exc
        except VerrouPerime as exc:
            signaler("superviseur.verrou_instance", statut=StatutEvenement.ERREUR, agent=agent)
            raise VerrouAilleurs(
                f"{exc} Commande : « estran migration reprendre {agent} »."
            ) from exc
        with self._verrou:
            self._tenus.add(agent)

    def renouveler(self) -> None:
        with self._verrou:
            tenus = sorted(self._tenus)
        for agent in tenus:
            try:
                self._verrou_de(agent).renouveler()
            except VerrouOccupe as exc:
                journal.error("[%s] verrou d'instance perdu : %s", agent, exc)
                with self._verrou:
                    self._tenus.discard(agent)
            except OSError as exc:
                journal.warning("[%s] verrou d'instance non renouvelé : %s", agent, exc)

    def liberer_tous(self) -> None:
        with self._verrou:
            tenus, self._tenus = sorted(self._tenus), set()
        for agent in tenus:
            with contextlib.suppress(OSError):
                self._verrou_de(agent).liberer()

    async def executer(self, arret: asyncio.Event) -> None:
        while not arret.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(arret.wait(), PERIODE_RENOUVELLEMENT_S)
            if not arret.is_set():
                await asyncio.to_thread(self.renouveler)


class LanceurVerrouille:
    """Prend le verrou d'instance de l'agent avant de déléguer le lancement."""

    def __init__(self, lanceur: LanceurAgent, verrous: VerrousInstance) -> None:
        self._lanceur = lanceur
        self.verrous = verrous

    async def lancer(self, agent: str) -> ProcessusAgent:
        await asyncio.to_thread(self.verrous.prendre, agent)
        return await self._lanceur.lancer(agent)

"""Superviseur local : processus d'agents, verrou de machine, service (étape 1.6).

Les noms sont chargés à la demande (PEP 562) : un processus d'agent n'importe que
``agent.py``, sans le service du superviseur ni l'API web (FastAPI, uvicorn), soit une
quarantaine de mégaoctets de moins par agent (ADR 0052).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from estran.modules.superviseur.agent import FichiersConfig, executer_agent
    from estran.modules.superviseur.processus import LanceurLocal, ProcessusLocal
    from estran.modules.superviseur.service import Lancement, executer_superviseur, lire_etat
    from estran.modules.superviseur.verrou import VerrouOccupe, VerrouSuperviseur

_ORIGINES = {
    "FichiersConfig": "agent",
    "executer_agent": "agent",
    "LanceurLocal": "processus",
    "ProcessusLocal": "processus",
    "Lancement": "service",
    "executer_superviseur": "service",
    "lire_etat": "service",
    "VerrouOccupe": "verrou",
    "VerrouSuperviseur": "verrou",
}

__all__ = [
    "FichiersConfig",
    "Lancement",
    "LanceurLocal",
    "ProcessusLocal",
    "VerrouOccupe",
    "VerrouSuperviseur",
    "executer_agent",
    "executer_superviseur",
    "lire_etat",
]


def __getattr__(nom: str) -> Any:
    module = _ORIGINES.get(nom)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {nom!r}")
    return getattr(importlib.import_module(f"{__name__}.{module}"), nom)

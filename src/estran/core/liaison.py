"""Liaison entre le superviseur et ses agents (étape 1.6).

Chaque agent est un processus enfant. Les deux côtés échangent des messages JSON, un par
ligne : l'agent écrit sur sa sortie standard, le superviseur sur l'entrée standard de
l'agent. Ce transport fonctionne à l'identique sous Windows, Linux et macOS ; le WebSocket
local authentifié des spécifications techniques (2.2) le remplacera avec le broker du lot 6
sans changer les messages.

Agent vers superviseur :

- ``battement`` : l'agent est vivant (``etat``, ``carte`` en cours) ;
- ``evenement`` : un span de télémétrie, versé dans le bus du superviseur ;
- ``config`` : issue d'un rechargement (``statut`` appliquee ou refusee, ``erreur``) ;
- ``suspendu`` : coupe-circuit, l'agent attend le propriétaire (``motif``) ;
- ``arrete`` : arrêt propre terminé.

Superviseur vers agent :

- ``arreter`` (``delai_s``), ``recharger``, ``suspendre``, ``reprendre`` ;
- ``message`` (``texte``) : message du propriétaire, lu au prochain appel de modèle ;
- ``reveiller`` : relire le kanban sans attendre (carte créée par un déclencheur, battement
  de la planification, EF-PLA-04).

Une ligne qui n'est pas un message (bibliothèque bavarde) est traitée comme du journal.
"""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Any


class TypeMessage(StrEnum):
    BATTEMENT = "battement"
    EVENEMENT = "evenement"
    CONFIG = "config"
    SUSPENDU = "suspendu"
    ARRETE = "arrete"
    ARRETER = "arreter"
    RECHARGER = "recharger"
    SUSPENDRE = "suspendre"
    REPRENDRE = "reprendre"
    MESSAGE = "message"
    REVEILLER = "reveiller"


class EtatAgent(StrEnum):
    """État d'un agent vu par le superviseur (ET-OBS-08)."""

    #: Processus lancé, premier battement pas encore reçu.
    DEMARRAGE = "demarrage"
    #: Traite une carte.
    ACTIF = "actif"
    #: Vivant, sans carte à traiter.
    INACTIF = "inactif"
    #: Arrêté par le coupe-circuit, attend le propriétaire (EF-HUM-09).
    SUSPENDU = "suspendu"
    #: En cours d'arrêt propre.
    ARRET = "arret"
    #: Crash ou battement absent : relance programmée.
    REDEMARRAGE = "redemarrage"
    #: Arrêté.
    ARRETE = "arrete"


def encoder(type_: TypeMessage, **champs: Any) -> bytes:
    """Une ligne JSON terminée par un saut de ligne."""
    message = {"type": type_.value, **champs}
    return (json.dumps(message, ensure_ascii=False, default=str) + "\n").encode("utf-8")


def decoder(ligne: bytes | str) -> dict[str, Any] | None:
    """Le message porté par ``ligne``, ou ``None`` si ce n'en est pas un."""
    texte = ligne.decode("utf-8", errors="replace") if isinstance(ligne, bytes) else ligne
    texte = texte.strip()
    if not texte.startswith("{"):
        return None
    try:
        message = json.loads(texte)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("type") not in set(TypeMessage):
        return None
    return message

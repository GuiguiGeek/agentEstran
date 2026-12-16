"""Tiroirs d'outils : chargement à la demande des schémas (issue #134, ADR 0091).

Seul le **noyau** (fichiers, exécution, mémoire, plan, compétences, notification du
propriétaire) est présenté au modèle d'emblée. Les autres outils sont rangés par tiroir
(``web``, ``git``, ``coordination``, ``rag``, ``mcp:<serveur>``) ; le modèle en ouvre un avec
l'outil :data:`OUTIL_OUVRIR_TIROIR`, pour le reste de la boucle. Les droits restent vérifiés
deux fois : seuls les outils permis par ``politique.yaml`` comptent dans un tiroir (un tiroir
sans outil permis ne s'ouvre pas), et la politique juge encore chaque appel.

Fonctions pures : la boucle garde les tiroirs ouverts dans son point de reprise.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

__all__ = [
    "NOYAU",
    "OUTIL_OUVRIR_TIROIR",
    "TIROIRS_CONNUS",
    "definition_ouvrir_tiroir",
    "repartir",
    "tiroir_de",
]

OUTIL_OUVRIR_TIROIR = "ouvrir_tiroir"
NOYAU = "noyau"

#: Outils intégrés et leur tiroir ; un outil absent (plugin) reste dans le noyau.
_PAR_NOM: dict[str, str] = {
    "chercher_web": "web",
    "lire_page": "web",
    "git_preparer": "git",
    "git_etat": "git",
    "git_enregistrer": "git",
    "git_publier": "git",
    "git_integrer": "git",
    "chercher_documents": "rag",
    "lister_cartes": "coordination",
    "creer_carte": "coordination",
    "envoyer_message_agent": "coordination",
    "deleguer": "coordination",
    "annuaire": "coordination",
    "publier_forum": "coordination",
    "ecrire_agents": "coordination",
    "lire_messages": "coordination",
    "partager_carte": "coordination",
    "sous_agent": "coordination",
}

#: Ce que contient chaque tiroir, pour la description de l'outil.
TIROIRS_CONNUS: dict[str, str] = {
    "web": "recherche sur le web et lecture de pages",
    "git": "dépôts Git déclarés : préparer, état, enregistrer, publier, intégrer",
    "rag": "recherche dans les documents indexés (RAG)",
    "coordination": "kanban, autres agents, délégation, forum, sous-agents",
}


def tiroir_de(nom: str, description: Mapping[str, Any]) -> str:
    """Tiroir d'un outil : clé ``tiroir`` de sa fiche, serveur MCP, table, sinon noyau."""
    declare = description.get("tiroir")
    if isinstance(declare, str) and declare:
        return declare
    origine = str(description.get("origine") or "")
    if origine.startswith("mcp:"):
        return origine
    return _PAR_NOM.get(nom, NOYAU)


def repartir(
    descriptions: Mapping[str, Mapping[str, Any]], permis: Callable[[str], bool]
) -> dict[str, list[str]]:
    """Outils permis rangés par tiroir (noyau compris), noms triés."""
    tiroirs: dict[str, list[str]] = {}
    for nom in sorted(descriptions):
        if permis(nom):
            tiroirs.setdefault(tiroir_de(nom, descriptions[nom]), []).append(nom)
    return tiroirs


def _resume(tiroir: str, noms: Iterable[str]) -> str:
    contenu = TIROIRS_CONNUS.get(tiroir)
    if contenu is None and tiroir.startswith("mcp:"):
        contenu = f"outils du serveur MCP « {tiroir[4:]} »"
    liste = ", ".join(noms)
    return f"- {tiroir} : {contenu or 'outils'} ({liste})"


def definition_ouvrir_tiroir(fermes: Mapping[str, list[str]]) -> dict[str, Any]:
    """Définition de l'outil, au format des autres (nom, description, paramètres)."""
    lignes = "\n".join(_resume(t, n) for t, n in sorted(fermes.items()))
    return {
        "nom": OUTIL_OUVRIR_TIROIR,
        "description": (
            "Ouvre un tiroir d'outils pour le reste de la tâche : ses outils deviennent "
            "disponibles dès le tour suivant. N'ouvre que ce dont tu as besoin. Tiroirs :\n"
            + lignes
        ),
        "parametres": {
            "type": "object",
            "properties": {
                "nom": {"type": "string", "enum": sorted(fermes), "description": "Le tiroir."}
            },
            "required": ["nom"],
        },
    }

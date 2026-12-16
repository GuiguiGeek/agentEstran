"""Interpellation non bloquante du propriétaire (issue #138, volet 2, ADR 0092).

L'agent pose une question d'arbitrage avec ``interpeller_proprietaire`` sans figer sa carte :
la question devient une demande de nature « question » (``commun.db``, journal de contrôle
chaîné), visible dans « En attente de vous » et dans le fil de la conversation, et part sur
le canal du propriétaire. La boucle continue ; la réponse lui revient comme un message du
propriétaire (adressé à la carte), lu au prochain appel du modèle.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from estran.core.politique import ENGAGEMENTS
from estran.interfaces.types import DemandeApprobation

__all__ = [
    "CATEGORIES_QUESTION",
    "OUTIL_INTERPELLER",
    "definition_interpeller",
    "message_reponse",
    "message_sans_reponse",
    "texte_notification",
]

OUTIL_INTERPELLER = "interpeller_proprietaire"

#: Les cinq catégories d'engagement (ADR 0089) et l'arbitrage ordinaire.
CATEGORIES_QUESTION: Mapping[str, str] = {**ENGAGEMENTS, "arbitrage": "choix à arbitrer"}


def definition_interpeller() -> dict[str, Any]:
    return {
        "nom": OUTIL_INTERPELLER,
        "description": (
            "Pose une question d'arbitrage au propriétaire sans t'arrêter : elle s'affiche "
            "dans son interface et part sur son canal, et sa réponse t'arrive plus tard comme "
            "un message <message_proprietaire>. Continue ce qui n'en dépend pas. Utilise-la "
            "avant d'engager le propriétaire (date promise, montant, promesse ou contrat, avis "
            "sur une personne, décision irréversible) ou quand un choix t'appartient pas. Une "
            "question à la fois, courte et autonome."
        ),
        "parametres": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "La question, autonome."},
                "categorie": {
                    "type": "string",
                    "enum": list(CATEGORIES_QUESTION),
                    "description": "Ce que la réponse engage.",
                },
                "contexte": {
                    "type": "string",
                    "description": "Ce qu'il faut savoir pour répondre : options, enjeux.",
                },
            },
            "required": ["question", "categorie"],
        },
    }


def lire_arguments(arguments: Mapping[str, Any]) -> tuple[str, str, str]:
    """``(question, categorie, contexte)`` ; ``ValueError`` si la question manque."""
    question = str(arguments.get("question") or "").strip()
    if not question:
        raise ValueError("la question est vide")
    categorie = str(arguments.get("categorie") or "").strip()
    if categorie not in CATEGORIES_QUESTION:
        categorie = "arbitrage"
    contexte = str(arguments.get("contexte") or "").strip()
    return question[:2000], categorie, contexte[:4000]


def texte_notification(demande: DemandeApprobation) -> str:
    """Message envoyé sur le canal du propriétaire (Telegram, e-mail)."""
    categorie = CATEGORIES_QUESTION.get(str(demande.parametres.get("categorie")), "")
    lignes = [
        f"Question de {demande.agent} ({demande.id}), carte « {demande.titre_carte} » :",
        demande.raison,
    ]
    if categorie:
        lignes.append(f"Engage : {categorie}.")
    if demande.consequences:
        lignes.append(f"Contexte : {demande.consequences}")
    lignes.append(f"Répondez dans l'interface, ou : /repondre {demande.id} <votre réponse>")
    lignes.append("L'agent continue sans attendre.")
    return "\n".join(lignes)


def message_reponse(demande: DemandeApprobation) -> str:
    """Message remis à la boucle quand le propriétaire répond."""
    return (
        f"Réponse à ta question « {demande.raison} » (demande {demande.id}) : {demande.commentaire}"
    )


def message_sans_reponse(demande: DemandeApprobation) -> str:
    """Message remis à la boucle quand la question expire sans réponse."""
    return (
        f"Pas de réponse du propriétaire à ta question « {demande.raison} » (demande "
        f"{demande.id}) dans le délai. Ne prends pas d'engagement à sa place : choisis "
        "l'option la plus prudente et réversible, et dis-le dans ton résultat."
    )

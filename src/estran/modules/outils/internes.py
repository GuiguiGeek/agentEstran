"""Outils internes : RAG, kanban, messagerie, notification (EF-OUT-03).

Le rappel de la mémoire et de la bible est l'outil ``rappel`` du lot 2
(:class:`estran.core.memoire.OutilRappel`). Chaque outil n'est inscrit que si sa ressource
existe : la messagerie inter-agents (lot 6) se branche ici sans changer le cœur.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar

from estran.core.outils import baliser
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import Carte, CategorieAction, EtatCarte
from estran.modules.outils.base import OutilBase, RessourcesOutils

__all__ = [
    "ChercherDocuments",
    "CreerCarte",
    "EnvoyerMessageAgent",
    "ListerCartes",
    "NotifierProprietaire",
]

C = CategorieAction


def _json(valeur: Any) -> str:
    return json.dumps(valeur, ensure_ascii=False, indent=1, default=str)


class _Lecture(OutilBase):
    CATEGORIES = (C.LECTURE,)

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        return str(await self.executer(parametres, contexte))


#: EF-RAG-09 : toute réponse fondée sur le RAG cite ses sources.
CONSIGNE_CITATION = (
    "Cite dans ta réponse chaque extrait utilisé : source, chemin (et titres) et date "
    "d'indexation, par exemple [depot/docs/plan.md, indexé le 2026-12-08]."
)


class ChercherDocuments(_Lecture):
    NOM = "chercher_documents"
    DESCRIPTION = (
        "Cherche dans les documents indexés (dossiers, dépôts, sites) : recherche "
        "sémantique, par hashtags et plein texte. Rend des extraits sourcés : la réponse "
        "doit citer chaque source utilisée (document, emplacement, date d'indexation)."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "requete": {"type": "string"},
            "resultats_max": {"type": "integer", "minimum": 1, "maximum": 30, "default": 8},
        },
        "required": ["requete"],
    }

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.rag is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        assert self.r.rag is not None
        moteur = self.r.rag()
        k = self.entier(parametres, "resultats_max", 8, 1, 30)
        texte = await moteur.contexte(self.texte(parametres, "requete"), budget_tokens=4000, k=k)
        if not texte:
            return "Aucun document pertinent."
        return f"{CONSIGNE_CITATION}\n{texte}"


class ListerCartes(_Lecture):
    NOM = "lister_cartes"
    DESCRIPTION = "Liste les cartes du kanban du projet courant (ou d'un autre projet)."
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "etat": {"type": "string", "enum": [e.value for e in EtatCarte]},
            "projet": {"type": "string"},
        },
    }

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.kanban is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        assert self.r.kanban is not None
        projet = self.texte(parametres, "projet", requis=False) or contexte.get("projet")
        etat_texte = self.texte(parametres, "etat", requis=False)
        try:
            etat = EtatCarte(etat_texte) if etat_texte else None
        except ValueError:
            raise ErreurPermanente(f"État inconnu : {etat_texte}.") from None
        cartes = await self.r.kanban.lister(projet, etat)
        lignes = [
            f"- {c.id} [{c.etat.value}] P{c.priorite} {c.titre}"
            + (f" (parent {c.parent})" if c.parent else "")
            for c in cartes[:200]
        ]
        return baliser("kanban", "\n".join(lignes) or "Aucune carte.", projet=str(projet))


class CreerCarte(OutilBase):
    NOM = "creer_carte"
    DESCRIPTION = (
        "Crée une carte dans le kanban du projet courant, par exemple une sous-tâche de la "
        "carte en cours (parent par défaut)."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "titre": {"type": "string"},
            "description": {"type": "string"},
            "criteres": {"type": "array", "items": {"type": "string"}},
            "priorite": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
            "sous_tache": {"type": "boolean", "default": True},
        },
        "required": ["titre"],
    }
    CATEGORIES = (C.ECRITURE,)

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.kanban is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        assert self.r.kanban is not None
        projet = contexte.get("projet")
        if not projet:
            raise ErreurPermanente("Aucun projet courant.")
        criteres = parametres.get("criteres") or []
        if not isinstance(criteres, list):
            raise ErreurPermanente("« criteres » : liste de textes attendue.")
        carte = Carte(
            projet=projet,
            titre=self.texte(parametres, "titre")[:500],
            description=self.texte(parametres, "description", requis=False),
            criteres=[str(c) for c in criteres],
            priorite=self.entier(parametres, "priorite", 3, 1, 5),
            auteur=self.r.agent,
            parent=contexte.get("carte") if parametres.get("sous_tache", True) else None,
        )
        identifiant = await self.r.kanban.creer(carte)
        return f"Carte créée : {identifiant} ({carte.titre})."


class NotifierProprietaire(OutilBase):
    NOM = "notifier_proprietaire"
    DESCRIPTION = (
        "Envoie une courte notification au propriétaire (Telegram, sinon e-mail), seulement "
        "pour un blocage ou une information urgente en cours de travail. Jamais pour livrer "
        "le résultat ni pour annoncer la fin de la tâche : le livrable va dans ta réponse "
        "finale et le propriétaire reçoit le reçu. Pas pour demander une approbation."
    )
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"texte": {"type": "string", "maxLength": 3500}},
        "required": ["texte"],
    }
    # Destinataire unique et fixe (le propriétaire, par ses canaux autorisés) : pas un envoi
    # externe au sens de l'ADR 0020, mais une écriture visible hors de l'agent.
    CATEGORIES = (C.ECRITURE,)
    # Le destinataire est le propriétaire lui-même : rien à protéger, et le contrôleur jugeait
    # la notification « non conforme » parce qu'elle ne contenait pas le livrable (ADR 0057).
    CONTROLE_INDEPENDANT = False

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.canal is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        assert self.r.canal is not None
        texte = self.texte(parametres, "texte")[:3500]
        entete = f"[{self.r.agent}] " + (
            f"{contexte.get('titre')} : " if contexte.get("titre") else ""
        )
        await self.r.canal.envoyer(entete + texte)
        return f"Notification envoyée par {self.r.canal.nom}."


class EnvoyerMessageAgent(OutilBase):
    NOM = "envoyer_message_agent"
    DESCRIPTION = "Envoie un message direct à un autre agent d'Estran."
    PARAMETRES: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"destinataire": {"type": "string"}, "texte": {"type": "string"}},
        "required": ["destinataire", "texte"],
    }
    CATEGORIES = (C.ECRITURE,)

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        return ressources.bus is not None

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        assert self.r.bus is not None
        message = await self.r.bus.envoyer_direct(
            [self.texte(parametres, "destinataire")],
            self.texte(parametres, "texte"),
            meta={"projet": contexte.get("projet"), "carte": contexte.get("carte")},
        )
        identifiant = getattr(message, "id", "")
        return f"Message envoyé ({identifiant})."

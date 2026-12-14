"""Tout faire par une demande : catalogue d'actions, compréhension et exécution (ADR 0073).

- ``POST /api/demandes`` : ``{texte}`` → ``reponse`` (texte pour le propriétaire),
  ``proposition`` (carte à confier à un agent, comme ``/api/demandes/proposer``) et
  ``actions`` proposées, chacune décrite en clair et vérifiée à blanc (``erreur`` si elle
  échouerait). Rien n'est écrit.
- ``POST /api/demandes/executer`` : ``{actions: [{action, parametres}]}`` → résultat de chaque
  action, dans l'ordre ; une action refusée n'empêche pas les suivantes.

Chaque action du catalogue a ses paramètres validés par un modèle Pydantic, une description
en français, une vérification à blanc et une exécution qui passe par les mêmes fonctions que
l'interface classique (configuration commentée et sauvegardée, gestion des agents, kanban,
bible, sources du RAG, points de sauvegarde). Le modèle ne voit que le nom et la forme des
actions ; il ne peut rien exécuter lui-même.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ValidationError

from estran.api import configuration, taches
from estran.api.demandes import ServiceDemandes
from estran.core.evenements import signaler
from estran.core.pilotage import ActionDemandee, Outil, consignes_pilotage, lire_pilotage
from estran.core.registre_modeles import Role
from estran.core.repartition import (
    _MENTION,
    CarteProposee,
    PropositionRepartition,
    Repartiteur,
    lire_repartition,
    titre_par_defaut,
)
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente, ErreurTemporaire
from estran.interfaces.types import MessageModele

__all__ = ["CATALOGUE", "Pilotage", "ajouter_routes_pilotage", "preferer"]

journal = logging.getLogger("estran.api.pilotage")


class Refus(Exception):
    """Une action impossible, expliquée au propriétaire."""


# --- Paramètres des actions ----------------------------------------------------------------


class _P(BaseModel):
    model_config = {"extra": "forbid"}


class PConfier(_P):
    agent: str
    titre: str = ""
    projet: str = ""
    priorite: int = 3
    criteres: list[str] = Field(default_factory=list)
    motif: str = ""
    confiance: float = 0.5


class PTache(_P):
    nom: str
    declencheur: dict[str, Any]


class PModifierTache(_P):
    nom: str
    modifications: dict[str, Any]


class PActiverTache(_P):
    nom: str
    actif: bool


class PNomTache(_P):
    nom: str


class PAgent(_P):
    nom: str
    titre: str = ""
    role: str = "generaliste"
    description: str = ""
    competences: list[str] = Field(default_factory=list)
    projets: list[str] = Field(default_factory=list)


class PCloner(_P):
    source: str
    nom: str


class PSuspendre(_P):
    nom: str
    motif: str = ""


class PNomAgent(_P):
    nom: str


class PMessage(_P):
    agent: str
    texte: str = Field(min_length=1)


class PSource(_P):
    agent: str
    nom: str
    type: Literal["dossier", "depot", "web"]
    cible: str | list[str]


class PRetirerSource(_P):
    agent: str
    nom: str


class PBible(_P):
    agent: str
    projet: str
    enonce: str = Field(min_length=1)
    justification: str = ""
    nature: Literal["decision", "note"] = "decision"


class PReglage(_P):
    fichier: str
    chemin: str = Field(min_length=1)
    valeur: Any


class PSauvegarde(_P):
    nom: str = Field(min_length=1)


class PDeplacer(_P):
    agent: str
    carte: str
    vers: Literal["a_faire", "en_cours", "bloque", "termine", "annule"]
    motif: str = ""


# --- Catalogue -----------------------------------------------------------------------------


@dataclass(frozen=True)
class TypeAction:
    nom: str
    resume: str
    forme: str
    modele: type[_P]
    decrire: Callable[[Any, Any], str]
    #: Exécute (``essai`` faux) ou vérifie à blanc (``essai`` vrai) ; rend un message.
    faire: Callable[[Any, Any, bool], Awaitable[str]]
    #: Action qui supprime ou touche à la sécurité : l'interface la signale.
    sensible: bool = False

    def outil(self) -> Outil:
        return Outil(nom=self.nom, resume=self.resume, parametres=self.forme)


def _quand(d: dict[str, Any]) -> str:
    if d.get("type") == "cron":
        fuseau = f" ({d['fuseau']})" if d.get("fuseau") else ""
        return f"selon l'horaire « {d.get('cron')} »{fuseau}"
    if d.get("type") == "intervalle":
        return f"toutes les {d.get('intervalle')}"
    if d.get("type") == "manuel":
        return "quand vous la lancez"
    return f"sur événement « {d.get('type')} »"


def _fusion(base: dict[str, Any], ajout: dict[str, Any]) -> dict[str, Any]:
    resultat = copy.deepcopy(base)
    for cle, valeur in ajout.items():
        if isinstance(valeur, dict) and isinstance(resultat.get(cle), dict):
            resultat[cle] = _fusion(resultat[cle], valeur)
        else:
            resultat[cle] = valeur
    return resultat


async def _tache(fonction: Callable[..., Any], *args: Any, essai: bool) -> None:
    try:
        await asyncio.to_thread(fonction, *args, essai=essai)
    except taches.ErreurTache as exc:
        raise Refus(str(exc)) from None


def _gestion(ctx: Any) -> Any:
    if ctx.gestion is None:
        raise Refus("Gestion des agents indisponible : le superviseur ne tourne pas.")
    return ctx.gestion


def _agent_connu(ctx: Any, nom: str) -> None:
    try:
        ctx.verifier_agent(nom)
    except KeyError:
        raise Refus(f"Agent inconnu : {nom}.") from None


async def _creer_tache(ctx: Any, p: PTache, essai: bool) -> str:
    await _tache(taches.creer, ctx.config, p.nom, p.declencheur, essai=essai)
    return f"Tâche « {p.nom} » créée."


async def _modifier_tache(ctx: Any, p: PModifierTache, essai: bool) -> str:
    def nouvelle() -> dict[str, Any]:
        try:
            donnees = taches.lire(ctx.config)
            return _fusion(taches.existant(donnees, p.nom), p.modifications)
        except taches.ErreurTache as exc:
            raise Refus(str(exc)) from None

    await _tache(
        taches.remplacer, ctx.config, p.nom, await asyncio.to_thread(nouvelle), essai=essai
    )
    return f"Tâche « {p.nom} » modifiée."


async def _activer_tache(ctx: Any, p: PActiverTache, essai: bool) -> str:
    await _tache(taches.activer, ctx.config, p.nom, p.actif, essai=essai)
    return f"Tâche « {p.nom} » {'activée' if p.actif else 'désactivée'}."


async def _supprimer_tache(ctx: Any, p: PNomTache, essai: bool) -> str:
    await _tache(taches.supprimer, ctx.config, p.nom, essai=essai)
    return f"Tâche « {p.nom} » supprimée."


async def _lancer_tache(ctx: Any, p: PNomTache, essai: bool) -> str:
    if ctx.planification is None:
        raise Refus("Lancement impossible : le superviseur ne tourne pas.")
    if essai:
        await _tache(lambda dossier, essai: taches.existant(taches.lire(dossier), p.nom),
                     ctx.config, essai=True)  # fmt: skip
        return ""
    try:
        await ctx.planification.deposer(p.nom, "manuel", {})
    except ErreurConfiguration as exc:
        raise Refus(str(exc)) from None
    return f"Tâche « {p.nom} » lancée : sa carte sera créée au prochain tour."


async def _creer_agent(ctx: Any, p: PAgent, essai: bool) -> str:
    from estran.core.multi_agents import ProfilAgent

    gestion = _gestion(ctx)
    if p.nom in ctx.dossier.agents_existants():
        raise Refus(f"L'agent « {p.nom} » existe déjà.")
    try:
        profil = ProfilAgent(**p.model_dump(exclude={"nom"}))
    except ValidationError as exc:
        raise Refus(str(exc)) from None
    if not essai:
        await _operation(lambda: gestion.creer(p.nom, profil))
    return f"Agent « {p.nom} » créé."


async def _operation(action: Callable[[], Any]) -> Any:
    try:
        return await asyncio.to_thread(action)
    except (ErreurConfiguration, ErreurPermanente, ValueError, OSError) as exc:
        raise Refus(str(exc)) from None


async def _cloner_agent(ctx: Any, p: PCloner, essai: bool) -> str:
    gestion = _gestion(ctx)
    _agent_connu(ctx, p.source)
    if p.nom in ctx.dossier.agents_existants():
        raise Refus(f"L'agent « {p.nom} » existe déjà.")
    if not essai:
        await _operation(lambda: gestion.cloner(p.source, p.nom))
    return f"Agent « {p.nom} » créé à partir de « {p.source} »."


async def _suspendre_agent(ctx: Any, p: PSuspendre, essai: bool) -> str:
    gestion = _gestion(ctx)
    _agent_connu(ctx, p.nom)
    if not essai:
        await _operation(
            lambda: gestion.suspendre(p.nom, p.motif or "Demandé par le propriétaire.")
        )
    return f"Agent « {p.nom} » suspendu."


async def _reprendre_agent(ctx: Any, p: PNomAgent, essai: bool) -> str:
    gestion = _gestion(ctx)
    _agent_connu(ctx, p.nom)
    if not essai:
        await _operation(lambda: gestion.reprendre(p.nom))
    return f"Agent « {p.nom} » repris."


async def _supprimer_agent(ctx: Any, p: PNomAgent, essai: bool) -> str:
    gestion = _gestion(ctx)
    _agent_connu(ctx, p.nom)
    if not essai:
        corbeille = await _operation(lambda: gestion.supprimer(p.nom))
        return f"Agent « {p.nom} » mis à la corbeille ({corbeille})."
    return ""


async def _message_agent(ctx: Any, p: PMessage, essai: bool) -> str:
    from estran.core.liaison import TypeMessage

    _agent_connu(ctx, p.agent)
    if ctx.commander is None:
        raise Refus("Message impossible : le superviseur ne tourne pas.")
    if not essai and not await ctx.commander(p.agent, TypeMessage.MESSAGE, {"texte": p.texte}):
        raise Refus(f"L'agent {p.agent} ne tourne pas en ce moment.")
    return f"Message transmis à {p.agent}."


async def _ajouter_source(ctx: Any, p: PSource, essai: bool) -> str:
    from estran.modules.rag.sources import Source, inscrire

    _agent_connu(ctx, p.agent)
    try:
        source = Source(agent=p.agent, nom=p.nom, type=p.type, cible=p.cible)
    except ValidationError as exc:
        raise Refus(str(exc)) from None
    if not essai:
        await _operation(lambda: inscrire(ctx.config, source))
    return f"Source « {p.nom} » ajoutée aux connaissances de {p.agent} ; elle sera indexée."


async def _retirer_source(ctx: Any, p: PRetirerSource, essai: bool) -> str:
    from estran.modules.rag.sources import charger, retirer

    connues = await _operation(lambda: charger(ctx.config).sources)
    if not any((s.agent, s.nom) == (p.agent, p.nom) for s in connues):
        raise Refus(f"Source inconnue : {p.nom} ({p.agent}).")
    if not essai:
        await _operation(lambda: retirer(ctx.config, p.agent, p.nom))
    return f"Source « {p.nom} » retirée des sources de {p.agent}."


async def _noter_bible(ctx: Any, p: PBible, essai: bool) -> str:
    from estran.interfaces.types import EntreeBible, NatureEntreeBible

    _agent_connu(ctx, p.agent)
    if not essai:
        await ctx.magasin("bible", p.agent).ajouter(
            EntreeBible(
                projet=p.projet, nature=NatureEntreeBible(p.nature), enonce=p.enonce,
                justification=p.justification, auteur="proprietaire",
            )
        )  # fmt: skip
    return f"Entrée ajoutée à la bible du projet « {p.projet} »."


def _poser(donnees: dict[str, Any], chemin: str, valeur: Any) -> Any:
    """Pose ``valeur`` au chemin pointé ``a.b.c`` ; rend l'ancienne valeur."""
    cles = chemin.split(".")
    noeud: Any = donnees
    for cle in cles[:-1]:
        if isinstance(noeud, list) and cle.isdigit():
            idx = int(cle)
            if not (0 <= idx < len(noeud)):
                raise Refus(f"Indice hors bornes dans « {chemin} » : {idx}.")
            noeud = noeud[idx]
            continue
        if not isinstance(noeud, dict):
            raise Refus(f"Chemin « {chemin} » introuvable.")
        noeud = noeud.setdefault(cle, {})
    derniere = cles[-1]
    if isinstance(noeud, list) and derniere.isdigit():
        idx = int(derniere)
        if not (0 <= idx < len(noeud)):
            raise Refus(f"Indice hors bornes dans « {chemin} » : {idx}.")
        ancien = noeud[idx]
        noeud[idx] = valeur
        return ancien
    if not isinstance(noeud, dict):
        raise Refus(f"Chemin « {chemin} » introuvable.")
    ancien = noeud.get(derniere)
    noeud[derniere] = valeur
    return ancien


async def _modifier_reglage(ctx: Any, p: PReglage, essai: bool) -> str:
    if p.fichier not in configuration.FICHIERS:
        raise Refus(f"Fichier de configuration inconnu : {p.fichier}.")

    def faire() -> str:
        try:
            donnees = copy.deepcopy(configuration.decrire(ctx.config, p.fichier)["valeur"])
        except ErreurConfiguration as exc:
            raise Refus(str(exc)) from None
        _poser(donnees, p.chemin, p.valeur)
        if essai:
            erreurs = configuration.valider_saisie(ctx.config, p.fichier, donnees)
            resultat: dict[str, Any] = {"erreurs": erreurs}
        else:
            resultat = configuration.enregistrer(ctx.config, p.fichier, donnees)
        if resultat["erreurs"]:
            raise Refus(
                "Réglage refusé : "
                + " ; ".join(
                    f"{'.'.join(map(str, e['chemin']))} : {e['message']}"
                    for e in resultat["erreurs"]
                )
            )
        suite = (
            " (redémarrage du superviseur nécessaire)" if resultat.get("redemarrage_requis") else ""
        )
        return f"Réglage « {p.chemin} » de {p.fichier}.yaml enregistré{suite}."

    return await asyncio.to_thread(faire)


def _decrire_reglage(ctx: Any, p: PReglage) -> str:
    fichier = configuration.FICHIERS.get(p.fichier)
    titre = fichier.titre if fichier else p.fichier
    try:
        donnees: Any = configuration.decrire(ctx.config, p.fichier)["valeur"]
        for cle in p.chemin.split("."):
            donnees = donnees[int(cle)] if isinstance(donnees, list) else donnees.get(cle)
        actuel = f" (actuellement {json.dumps(donnees, ensure_ascii=False)})"
    except Exception:
        actuel = ""
    valeur = json.dumps(p.valeur, ensure_ascii=False)
    return f"Dans « {titre} », régler {p.chemin} sur {valeur}{actuel}."


async def _sauvegarde(ctx: Any, p: PSauvegarde, essai: bool) -> str:
    if ctx.points is None:
        raise Refus("Points de sauvegarde indisponibles ici.")
    if essai:
        return ""
    service = ctx.points()
    point = await _operation(lambda: service.creer(p.nom.strip(), type="manuel",
                                                   declencheur="interface"))  # fmt: skip
    return f"Point de sauvegarde « {point.nom} » créé."


async def _deplacer(ctx: Any, p: PDeplacer, essai: bool) -> str:
    from estran.interfaces.erreurs import CarteIntrouvable, ConflitConcurrent, TransitionInterdite
    from estran.interfaces.types import EtatCarte

    _agent_connu(ctx, p.agent)
    kanban = ctx.kanban(p.agent)
    try:
        carte = await kanban.lire(p.carte)
    except CarteIntrouvable:
        raise Refus(f"Carte introuvable : {p.carte}.") from None
    if essai:
        return ""
    try:
        await kanban.transitionner(p.carte, EtatCarte(p.vers), motif=p.motif or None)
    except (TransitionInterdite, ConflitConcurrent) as exc:
        raise Refus(str(exc)) from None
    return f"Carte « {carte.titre} » déplacée."


ETATS = {
    "a_faire": "À faire",
    "en_cours": "En cours",
    "en_attente_approbation": "En attente d'approbation",
    "en_validation": "En validation",
    "bloque": "Bloqué",
    "termine": "Terminé",
    "annule": "Annulé",
}

CATALOGUE: dict[str, TypeAction] = {
    t.nom: t
    for t in [
        TypeAction(
            "confier",
            "confier un travail à un agent : crée une carte dans son kanban",
            '{"agent": nom, "titre": "court et actif", "projet": "nom", "priorite": 1-5, '
            '"criteres": ["vérifiable"], "motif": "pourquoi cet agent", "confiance": 0-1}',
            PConfier,
            lambda c, p: f"Confier « {p.titre} » à {p.agent}.",
            lambda c, p, e: _rien(),
        ),
        TypeAction(
            "creer_tache_planifiee",
            "créer une tâche qui crée une carte à intervalles réguliers",
            '{"nom": "minuscules-et-tirets", "declencheur": {"type": "cron"|"intervalle"|'
            '"manuel", "cron": "m h * * jours (ex. 0 8 * * mon-fri)", "fuseau": "Europe/Paris", '
            '"intervalle": "6h", "agent": nom, "actif": true, "carte": {"projet": "nom", '
            '"titre": "Revue du {date}", "description": "consignes", "priorite": 3, '
            '"echeance": "4h", "criteres": ["…"]}}}',
            PTache,
            lambda c, p: (
                f"Créer la tâche planifiée « {p.nom} » : {_quand(p.declencheur)}, elle créera la "
                f"carte « {(p.declencheur.get('carte') or {}).get('titre', '?')} » pour "
                f"{p.declencheur.get('agent', '?')}."
            ),
            _creer_tache,
        ),
        TypeAction(
            "modifier_tache_planifiee",
            "modifier une partie d'une tâche planifiée",
            '{"nom": nom, "modifications": {champs à changer, même forme que declencheur}}',
            PModifierTache,
            lambda c, p: (
                f"Modifier la tâche « {p.nom} » : "
                f"{json.dumps(p.modifications, ensure_ascii=False)}."
            ),
            _modifier_tache,
        ),
        TypeAction(
            "activer_tache_planifiee",
            "activer ou désactiver une tâche planifiée",
            '{"nom": nom, "actif": true|false}',
            PActiverTache,
            lambda c, p: f"{'Activer' if p.actif else 'Désactiver'} la tâche « {p.nom} ».",
            _activer_tache,
        ),
        TypeAction(
            "supprimer_tache_planifiee",
            "supprimer une tâche planifiée",
            '{"nom": nom}',
            PNomTache,
            lambda c, p: f"Supprimer la tâche planifiée « {p.nom} ».",
            _supprimer_tache,
            sensible=True,
        ),
        TypeAction(
            "lancer_tache_planifiee",
            "lancer tout de suite une tâche planifiée",
            '{"nom": nom}',
            PNomTache,
            lambda c, p: f"Lancer maintenant la tâche « {p.nom} ».",
            _lancer_tache,
        ),
        TypeAction(
            "creer_agent",
            "créer un nouvel agent",
            '{"nom": "minuscules", "titre": "…", "role": "generaliste", "description": "…", '
            '"competences": ["…"], "projets": ["…"]}',
            PAgent,
            lambda c, p: (
                f"Créer l'agent « {p.nom} »"
                + (f" ({p.titre})" if p.titre else "")
                + (f" : {p.description}" if p.description else "")
                + "."
            ),
            _creer_agent,
        ),
        TypeAction(
            "cloner_agent",
            "créer un agent en copiant le profil d'un autre",
            '{"source": nom, "nom": "nouveau"}',
            PCloner,
            lambda c, p: f"Créer l'agent « {p.nom} » en copiant « {p.source} ».",
            _cloner_agent,
        ),
        TypeAction(
            "suspendre_agent",
            "suspendre un agent",
            '{"nom": nom, "motif": "…"}',
            PSuspendre,
            lambda c, p: f"Suspendre l'agent « {p.nom} ».",
            _suspendre_agent,
        ),
        TypeAction(
            "reprendre_agent",
            "reprendre un agent suspendu",
            '{"nom": nom}',
            PNomAgent,
            lambda c, p: f"Reprendre l'agent « {p.nom} ».",
            _reprendre_agent,
        ),
        TypeAction(
            "supprimer_agent",
            "mettre à la corbeille un agent suspendu",
            '{"nom": nom}',
            PNomAgent,
            lambda c, p: f"Mettre l'agent « {p.nom} » à la corbeille.",
            _supprimer_agent,
            sensible=True,
        ),
        TypeAction(
            "message_agent",
            "envoyer un message à un agent en marche",
            '{"agent": nom, "texte": "…"}',
            PMessage,
            lambda c, p: f"Écrire à {p.agent} : « {p.texte} ».",
            _message_agent,
        ),
        TypeAction(
            "ajouter_source",
            "ajouter une source de connaissances (dossier, dépôt git, site web)",
            '{"agent": nom, "nom": "court", "type": "dossier"|"depot"|"web", '
            '"cible": "chemin, adresse du dépôt ou URL"}',
            PSource,
            lambda c, p: (
                f"Ajouter la source « {p.nom} » ({p.type} : {p.cible}) aux "
                f"connaissances de {p.agent}."
            ),
            _ajouter_source,
        ),
        TypeAction(
            "retirer_source",
            "retirer une source de connaissances",
            '{"agent": nom, "nom": nom}',
            PRetirerSource,
            lambda c, p: f"Retirer la source « {p.nom} » de {p.agent}.",
            _retirer_source,
            sensible=True,
        ),
        TypeAction(
            "noter_bible",
            "noter une décision ou une note dans la bible d'un projet",
            '{"agent": nom, "projet": "nom", "enonce": "…", "justification": "…", '
            '"nature": "decision"|"note"}',
            PBible,
            lambda c, p: (
                f"Noter dans la bible du projet « {p.projet} » ({p.agent}) : « {p.enonce} »."
            ),
            _noter_bible,
        ),
        TypeAction(
            "modifier_reglage",
            "changer un réglage d'un fichier de configuration (modèles, rôles, routage, budgets, "
            "règles, outils, alertes, recherche proactive, agents…)",
            '{"fichier": "budgets"|"roles"|"routage"|"modeles"|"politique"|"outils"|"alertes"|'
            '"proactif"|"agents"|"sources"|"estran", "chemin": "cle.sous_cle", "valeur": …}',
            PReglage,
            _decrire_reglage,
            _modifier_reglage,
            sensible=True,
        ),
        TypeAction(
            "creer_sauvegarde",
            "créer un point de sauvegarde nommé",
            '{"nom": "…"}',
            PSauvegarde,
            lambda c, p: f"Créer le point de sauvegarde « {p.nom} ».",
            _sauvegarde,
        ),
        TypeAction(
            "deplacer_carte",
            "changer l'état d'une carte du kanban",
            '{"agent": nom, "carte": id, "vers": "a_faire"|"en_cours"|"bloque"|"termine"|'
            '"annule", "motif": "…"}',
            PDeplacer,
            lambda c, p: f"Passer la carte {p.carte} de {p.agent} à « {ETATS[p.vers]} ».",
            _deplacer,
        ),
    ]
}


async def _rien() -> str:
    return ""


# --- État résumé pour le modèle ------------------------------------------------------------


async def resume_etat(ctx: Any, service: ServiceDemandes) -> str:
    """Ce que le modèle doit savoir pour répondre et proposer des actions justes."""
    lignes: list[str] = []
    config = service.config_agents()
    etat = ctx.etat()
    lignes.append("Agents :")
    for suivi in etat["agents"]:
        profil = config.profil(suivi["nom"])
        lignes.append(
            f"- {suivi['nom']} ({suivi.get('etat')}) : {profil.titre or profil.role}. "
            f"{profil.description}".rstrip()
        )
    try:
        declencheurs = (await asyncio.to_thread(taches.lire, ctx.config))["declencheurs"]
    except taches.ErreurTache:
        declencheurs = {}
    lignes.append("Tâches planifiées :" if declencheurs else "Tâches planifiées : aucune")
    for nom, d in declencheurs.items():
        carte = d.get("carte") or {}
        lignes.append(
            f"- {nom} ({'active' if d.get('actif', True) else 'désactivée'}) : {_quand(d)}, "
            f"carte « {carte.get('titre')} » pour {d.get('agent')}"
        )
    try:
        from estran.modules.rag.sources import charger

        sources = await asyncio.to_thread(lambda: charger(ctx.config).sources)
    except Exception:
        sources = []
    lignes.append(
        "Sources de connaissances : "
        + (", ".join(f"{s.nom} ({s.type}, {s.agent})" for s in sources) or "aucune")
    )
    noms = [a["nom"] for a in etat["agents"]]
    cartes_agent: list[tuple[str, Any]] = []
    for nom_agent in noms:
        for c in await service.cartes([nom_agent]):
            if c.etat.value not in ("termine", "annule"):
                cartes_agent.append((nom_agent, c))
    lignes.append(
        "Projets : " + (", ".join(sorted({c.projet for _, c in cartes_agent})) or "aucun")
    )
    lignes.append("Cartes ouvertes :" if cartes_agent else "Cartes ouvertes : aucune")
    for nom_agent, c in cartes_agent[:20]:
        etat_libelle = ETATS.get(c.etat.value, c.etat.value)
        lignes.append(f"- {c.id} ({c.agent or nom_agent}, {etat_libelle}) : {c.titre}")
    lignes.append(
        "Fichiers de configuration : "
        + ", ".join(f"{f.nom} ({f.titre})" for f in configuration.FICHIERS.values())
    )
    return "\n".join(lignes)


# --- Routes --------------------------------------------------------------------------------


class Demande(BaseModel):
    texte: str = Field(min_length=1, max_length=20_000)


class AExecuter(BaseModel):
    actions: list[ActionDemandee] = Field(min_length=1, max_length=20)


async def preparer(ctx: Any, action: ActionDemandee) -> dict[str, Any]:
    """Action décrite et vérifiée à blanc, pour l'interface."""
    sortie: dict[str, Any] = {"action": action.action, "parametres": action.parametres}
    type_ = CATALOGUE.get(action.action)
    if type_ is None:
        return {**sortie, "description": action.action, "erreur": "Action inconnue."}
    sortie["sensible"] = type_.sensible
    try:
        p = type_.modele.model_validate(action.parametres)
    except ValidationError as exc:
        return {**sortie, "description": type_.resume, "erreur": f"Paramètres invalides : {exc}"}
    sortie["description"] = type_.decrire(ctx, p)
    try:
        await type_.faire(ctx, p, True)
    except Refus as exc:
        sortie["erreur"] = str(exc)
    return sortie


def _contient_mention(texte: str, noms: set[str]) -> bool:
    return any(m.group(1) in noms for m in _MENTION.finditer(texte))


def preferer(
    p: PropositionRepartition,
    texte: str,
    candidats: list[Any],
    agent: str | None,
    *,
    impose: bool = False,
) -> None:
    """Impose ou privilégie un agent (sauf mention @nom explicite dans le texte)."""
    if not agent or agent == p.agent or not any(c.nom == agent for c in candidats):
        return
    if _contient_mention(texte, {c.nom for c in candidats}):
        return
    p.agent = agent
    p.decideur = "impose" if impose else "suite"
    p.motif = (
        "Agent choisi explicitement par le propriétaire."
        if impose
        else "Suite de la conversation : même agent que la tâche précédente."
    )
    p.confiance = 1.0


@dataclass(frozen=True)
class Pilotage:
    """Ce que les conversations (ADR 0078) réutilisent du pilotage."""

    analyser: Callable[..., Awaitable[dict[str, Any]]]
    faire: Callable[[list[ActionDemandee]], Awaitable[list[dict[str, Any]]]]


def ajouter_routes_pilotage(app: FastAPI, contexte: Any, service: ServiceDemandes) -> Pilotage:
    outils = [t.outil() for t in CATALOGUE.values()]

    async def comprendre(
        texte: str, *, historique: str = "", agent_precedent: str | None = None
    ) -> tuple[Any, Any]:
        """Lecture du modèle (ou ``None``) et appel brut, pour le coût."""
        generateur = service.generateur()
        if generateur is None:
            return None, None
        consignes = consignes_pilotage(outils, await resume_etat(contexte, service))
        blocs: list[str] = []
        if historique:
            blocs.append(f"<historique>\n{historique}\n</historique>")
        if agent_precedent:
            blocs.append(f"<agent_precedent>{agent_precedent}</agent_precedent>")
        blocs.append(f"<demande>\n{texte}\n</demande>")
        contenu_utilisateur = "\n\n".join(blocs)
        try:
            appel = await generateur.generer_pour_role(
                Role.REPARTITION,
                [
                    MessageModele(role="system", contenu=consignes),
                    MessageModele(role="user", contenu=contenu_utilisateur),
                ],
                parametres={"temperature": 0},
            )
        except (ErreurTemporaire, ErreurPermanente) as exc:
            journal.warning("Pilotage sans modèle : %s", exc)
            return None, None
        return lire_pilotage(appel.reponse.contenu, list(CATALOGUE)), appel

    async def proposition(
        texte: str, confier: ActionDemandee | None, candidats: list[Any]
    ) -> PropositionRepartition:
        noms = [c.nom for c in candidats]
        projets = await service.projets(noms)
        lu = lire_repartition(json.dumps(confier.parametres), noms) if confier else None
        # Agent cité (@nom) ou réponse inutilisable : le répartiteur sans modèle décide.
        if lu is None or _contient_mention(texte, set(noms)):
            p = await Repartiteur().proposer(texte, candidats, projets)
            if lu is not None:
                p.carte.titre = lu["titre"] or p.carte.titre
                p.carte.criteres = lu["criteres"] or p.carte.criteres
            return p
        profil = next(c for c in candidats if c.nom == lu["agent"])
        return PropositionRepartition(
            agent=lu["agent"], decideur="modele",
            motif=lu["motif"] or "Choisi par le modèle de pilotage.", confiance=lu["confiance"],
            carte=CarteProposee(
                projet=lu["projet"] or (profil.projets[0] if profil.projets else "general"),
                titre=lu["titre"] or titre_par_defaut(texte), description=texte,
                priorite=lu["priorite"], criteres=lu["criteres"],
            ),
            candidats=candidats,
        )  # fmt: skip

    @app.post("/api/demandes")
    async def demander(demande: Demande) -> dict[str, Any]:
        return await analyser(demande.texte)

    async def analyser(
        texte: str,
        *,
        historique: str = "",
        agent_force: str | None = None,
        agent_precedent: str | None = None,
        agent_prefere: str | None = None,
    ) -> dict[str, Any]:
        """Réponse, carte proposée et actions pour une demande ; rien n'est écrit.

        ``agent_force`` : agent imposé explicitement par le propriétaire.
        ``agent_precedent`` : agent de la tâche précédente dans la conversation (transmis au
        modèle à titre indicatif et utilisé en repli si le modèle est indisponible).
        ``agent_prefere`` : alias rétrocompatible de ``agent_precedent``."""
        texte = texte.strip()
        if not texte:
            raise HTTPException(422, "La demande est vide.")
        force = agent_force
        precedent = (
            agent_precedent
            if agent_precedent is not None
            else (agent_prefere if agent_force is None else None)
        )
        candidats = service.candidats()
        lecture, appel = await comprendre(texte, historique=historique, agent_precedent=precedent)
        if lecture is not None and not lecture.actions and not lecture.reponse:
            lecture = None
        if lecture is None:
            # Pas de modèle ou réponse illisible : la demande est confiée à un agent.
            if not candidats:
                raise HTTPException(409, "Aucun agent disponible : créez ou reprenez un agent.")
            seule = await Repartiteur().proposer(texte, candidats, await service.projets(
                [c.nom for c in candidats]))  # fmt: skip
            if force:
                preferer(seule, texte, candidats, force, impose=True)
            elif precedent:
                preferer(seule, texte, candidats, precedent)
            if appel is not None:
                seule.motif += " (réponse du modèle illisible)"
                await service.imputer(
                    seule.agent, seule.carte.projet, appel.modele, appel.reponse.cout or 0.0
                )
            return {"reponse": "", "proposition": seule.model_dump(mode="json"), "actions": [],
                    "modele": appel.modele if appel else None}  # fmt: skip
        confier = next((a for a in lecture.actions if a.action == "confier"), None)
        autres = [a for a in lecture.actions if a.action != "confier"]
        p = await proposition(texte, confier, candidats) if confier and candidats else None
        if p is not None and force:
            preferer(p, texte, candidats, force, impose=True)
        reponse = appel.reponse
        await service.imputer(
            p.agent if p else "proprietaire", p.carte.projet if p else None, appel.modele,
            reponse.cout or 0.0, reponse.tokens_entree, reponse.tokens_sortie,
        )  # fmt: skip
        actions = [await preparer(contexte, a) for a in autres]
        signaler(
            "pilotage.demande",
            actions=[a["action"] for a in actions], confier=p.agent if p else None,
            modele=appel.modele, cout=reponse.cout,
        )  # fmt: skip
        return {
            "reponse": lecture.reponse,
            "proposition": p.model_dump(mode="json") if p else None,
            "actions": actions,
            "modele": appel.modele,
        }

    @app.post("/api/demandes/executer")
    async def executer(demande: AExecuter) -> dict[str, Any]:
        return {"resultats": await faire(demande.actions)}

    async def faire(actions: list[ActionDemandee]) -> list[dict[str, Any]]:
        """Exécute les actions dans l'ordre ; une action refusée n'empêche pas les suivantes."""
        resultats = []
        for action in actions:
            type_ = CATALOGUE.get(action.action)
            if type_ is None or action.action == "confier":
                resultats.append({"action": action.action, "ok": False,
                                  "message": "Action inconnue ici."})  # fmt: skip
                continue
            try:
                p = type_.modele.model_validate(action.parametres)
                message = await type_.faire(contexte, p, False)
                ok = True
            except ValidationError as exc:
                ok, message = False, f"Paramètres invalides : {exc}"
            except Refus as exc:
                ok, message = False, str(exc)
            signaler("pilotage.action", action=action.action, ok=ok, message=message)
            resultats.append({"action": action.action, "ok": ok, "message": message})
        return resultats

    return Pilotage(analyser=analyser, faire=faire)

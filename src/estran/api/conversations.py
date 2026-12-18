"""Conversations de l'accueil : demandes, réponses et tâches dans un même fil (ADR 0078).

- ``GET /api/conversations?recherche=&limite=`` : conversations récentes, avec l'état de leur
  dernière tâche et le nombre d'accords attendus ; les cartes créées ailleurs (kanban,
  Telegram, tâche planifiée) y sont d'abord rattachées ;
- ``POST /api/conversations`` : ``{texte, agent?}`` ouvre une conversation et y envoie la
  première demande ;
- ``GET /api/conversations/{id}`` : échanges, chaque tâche suivie en direct (état, dernières
  actions, accords, livrable, fichiers) ;
- ``POST /api/conversations/{id}/messages`` : ``{texte, agent?}`` ; remis à l'agent si la
  dernière tâche tourne encore, sinon traité comme une nouvelle demande qui reprend le
  contexte de la conversation ;
- ``POST /api/conversations/{id}/actions`` : ``{echange, actions}`` fait les actions cochées
  d'une réponse ;
- ``POST /api/conversations/{id}/taches/{echange}/agent`` : ``{agent}`` confie à un autre
  agent une tâche pas encore commencée ;
- ``PATCH /api/conversations/{id}`` : ``{titre?, archivee?}`` ;
- ``GET /api/conversations/de-carte/{agent}/{carte}`` : conversation d'une carte (lien du
  kanban).

Une demande confiée à un agent devient aussitôt une carte : la conversation dit à qui et
propose d'en changer tant que la carte n'a pas commencé. Les actions sur l'installation
(tâche planifiée, réglage…) attendent toujours d'être cochées.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from estran.api import vues
from estran.api.donnees import LIBELLES_ETATS, carte_vers_dict
from estran.api.monitoring import est_proposition
from estran.api.pilotage import Pilotage
from estran.core.evenements import signaler
from estran.core.liaison import TypeMessage
from estran.core.pilotage import ActionDemandee
from estran.core.preuves import MARQUE_CONTEXTE_CONVERSATION
from estran.interfaces.erreurs import (
    CarteIntrouvable,
    ConflitConcurrent,
    ErreurConfiguration,
    TransitionInterdite,
)
from estran.interfaces.types import Carte, EtatCarte
from estran.modules.conversations import Conversation, Echange, titre_de
from estran.persistance.identifiants import horodatage_ulid

__all__ = ["ajouter_routes_conversations", "contexte_conversation"]

journal = logging.getLogger("estran.api.conversations")

#: États où une tâche tourne encore : un message de suite lui est remis.
ETATS_EN_COURS = frozenset(
    {EtatCarte.EN_COURS, EtatCarte.EN_VALIDATION, EtatCarte.EN_ATTENTE_APPROBATION}
)
#: Longueur d'un livrable repris dans le contexte d'une nouvelle tâche.
LONGUEUR_CONTEXTE_LIVRABLE = 1500
#: Nombre maximal d'échanges récents examinés pour le contexte de conversation.
ECHANGES_CONTEXTE = 12
#: Plafond total en caractères du bloc de contexte produit.
LONGUEUR_CONTEXTE_MAX = 8000
PREFIXE_DECLENCHEUR = "declencheur:"


class EnvoiMessage(BaseModel):
    texte: str = Field(min_length=1, max_length=20_000)
    agent: str | None = Field(default=None, max_length=63)


class ActionsAFaire(BaseModel):
    echange: str
    actions: list[ActionDemandee] = Field(min_length=1, max_length=20)


class ChangementAgent(BaseModel):
    agent: str = Field(min_length=1, max_length=63)


class ModificationConversation(BaseModel):
    titre: str | None = Field(default=None, max_length=200)
    archivee: bool | None = None


def contexte_conversation(
    conversation: Conversation,
    echanges: list[Echange],
    livrables: dict[str, str],
    *,
    limite_echanges: int = ECHANGES_CONTEXTE,
    longueur_max: int = LONGUEUR_CONTEXTE_MAX,
) -> str:
    """Rappel borné des échanges précédents, transmis au pilotage et aux nouvelles tâches."""
    lignes: list[str] = []
    for e in echanges[-limite_echanges:]:
        if e.nature == "texte" and e.texte:
            lignes.append(f"- Propriétaire : {e.texte.strip()}")
        elif e.nature == "reponse" and e.texte:
            lignes.append(f"- Estran : {e.texte.strip()}")
        elif e.nature == "bilan" and e.texte:
            lignes.append(f"- Actions exécutées : {e.texte.strip()}")
        elif e.nature == "tache" and e.carte:
            titre = e.donnees.get("titre") or "tâche"
            livrable = livrables.get(e.carte)
            if livrable:
                if len(livrable) > LONGUEUR_CONTEXTE_LIVRABLE:
                    livrable = livrable[:LONGUEUR_CONTEXTE_LIVRABLE].rstrip() + " …"
                lignes.append(f"- Résultat de « {titre} » ({e.agent}) :\n{livrable}")
            else:
                lignes.append(f"- Tâche confiée à {e.agent} : « {titre} » (sans livrable final)")
    if not lignes:
        return ""
    # Repère que le curateur sait couper : ce rappel n'est pas la parole du propriétaire.
    entete = f"{MARQUE_CONTEXTE_CONVERSATION}{conversation.titre} » (échanges précédents) :\n"
    selection: list[str] = []
    total = len(entete)
    for ligne in reversed(lignes):
        ajout = len(ligne) + (1 if selection else 0)
        if selection and total + ajout > longueur_max:
            break
        selection.append(ligne)
        total += ajout
    selection.reverse()
    return entete + "\n".join(selection)


def ajouter_routes_conversations(app: FastAPI, contexte: Any, pilotage: Pilotage) -> None:
    def registre() -> Any:
        return contexte.magasin("conversations")

    signatures: dict[str, tuple[int, str]] = {}
    verrou = asyncio.Lock()
    verrous_actions: dict[str, asyncio.Lock] = {}

    async def rattacher() -> None:
        """Rattache à une conversation chaque carte du propriétaire créée hors de l'accueil :
        une conversation par carte, ou une par tâche planifiée."""
        async with verrou:
            agents = contexte.dossier.agents_existants()
            changes = []
            for agent in agents:
                signature = await asyncio.to_thread(contexte.signature_kanban, agent)
                if signatures.get(agent) != signature:
                    changes.append((agent, signature))
            if not changes:
                return
            reg = registre()
            connues = await reg.cartes_rattachees()
            for agent, signature in changes:
                for carte in await contexte.kanban(agent).lister():
                    if (agent, carte.id) in connues or carte.parent or est_proposition(carte):
                        continue
                    if carte.etat is EtatCarte.ANNULE:
                        continue
                    planifiee = carte.auteur.startswith(PREFIXE_DECLENCHEUR)
                    if carte.auteur != "proprietaire" and not planifiee:
                        continue
                    le = horodatage_ulid(carte.id)
                    if planifiee:
                        nom = carte.auteur[len(PREFIXE_DECLENCHEUR) :]
                        conv = await reg.obtenir(
                            f"planification:{nom}", f"Tâche planifiée : {nom}", "planification",
                            le=le,
                        )  # fmt: skip
                    else:
                        conv = await reg.obtenir(
                            f"carte:{agent}:{carte.id}", carte.titre, "carte", le=le
                        )
                    await reg.ajouter(
                        conv.id, "estran", "tache", "", agent=agent, carte=carte.id,
                        donnees={"titre": carte.titre, "origine": "planification" if planifiee
                                 else "kanban", "description": carte.description},
                        le=le,
                    )  # fmt: skip
                signatures[agent] = signature

    async def lire_carte(agent: str, id_carte: str) -> Carte | None:
        if agent not in contexte.dossier.agents_existants():
            return None
        try:
            carte: Carte = await contexte.kanban(agent).lire(id_carte)
        except CarteIntrouvable:
            return None
        return carte

    async def tache(echange: Echange) -> dict[str, Any]:
        """Suivi en direct d'une tâche : la carte, puis ce qu'elle a produit."""
        assert echange.agent and echange.carte
        carte = await lire_carte(echange.agent, echange.carte)
        if carte is None:
            return {"introuvable": True}
        suivi = await asyncio.to_thread(
            vues.suivi_carte, contexte.dossier, echange.agent, echange.carte
        )
        return {
            "carte": carte_vers_dict(carte),
            "libelle_etat": LIBELLES_ETATS[carte.etat],
            "en_cours": carte.etat in ETATS_EN_COURS,
            **suivi,
        }

    def echange_vers_dict(e: Echange) -> dict[str, Any]:
        return e.model_dump(mode="json", exclude={"conversation"})

    async def detail(id_conversation: str) -> dict[str, Any]:
        reg = registre()
        try:
            conversation = await reg.lire(id_conversation)
        except KeyError:
            raise HTTPException(404, "Conversation introuvable.") from None
        echanges = []
        for e in await reg.echanges(id_conversation):
            d = echange_vers_dict(e)
            if e.nature == "tache" and e.agent and e.carte:
                d["tache"] = await tache(e)
            echanges.append(d)
        return {"conversation": conversation.model_dump(mode="json"), "echanges": echanges}

    async def creer_carte(
        agent: str, proposition: dict[str, Any], contexte_texte: str, demande: str
    ) -> Carte:
        p = proposition["carte"]
        description = p.get("description") or ""
        if contexte_texte:
            description = f"{description}\n\n{contexte_texte}"
        tableau = contexte.kanban(agent)
        id_carte = await tableau.creer(
            Carte(
                projet=(p.get("projet") or "general").strip(),
                titre=(p.get("titre") or titre_de(description)).strip()[:500],
                description=description,
                priorite=int(p.get("priorite") or 3),
                criteres=[c.strip() for c in p.get("criteres") or [] if c.strip()],
                # Titre et description viennent du modèle de pilotage : seuls ces mots-ci
                # sont ceux du propriétaire, preuves admises par le curateur (ADR 0095).
                demande=demande,
            )
        )
        carte: Carte = await tableau.lire(id_carte)
        return carte

    async def derniere_tache(echanges: list[Echange]) -> tuple[Echange, Carte] | None:
        for e in reversed(echanges):
            if e.nature == "tache" and e.agent and e.carte:
                carte = await lire_carte(e.agent, e.carte)
                return (e, carte) if carte is not None else None
        return None

    async def envoyer(conversation: Conversation, demande: EnvoiMessage) -> None:
        reg = registre()
        precedents = await reg.echanges(conversation.id)
        texte = demande.texte.strip()
        if not texte:
            raise HTTPException(422, "Le message est vide.")
        agent_force = (demande.agent or "").strip() or None
        if agent_force and agent_force not in contexte.dossier.agents_existants():
            raise HTTPException(404, f"Agent inconnu : {agent_force}")
        await reg.ajouter(conversation.id, "proprietaire", "texte", texte,
                          donnees={"agent": agent_force} if agent_force else {})  # fmt: skip
        suite = await derniere_tache(precedents)

        # 1. La tâche précédente tourne encore : le message lui est remis.
        if suite is not None and contexte.commander is not None:
            echange, carte = suite
            if carte.etat in ETATS_EN_COURS and agent_force in (None, echange.agent):
                assert echange.agent
                if await contexte.commander(echange.agent, TypeMessage.MESSAGE, {"texte": texte}):
                    await reg.ajouter(
                        conversation.id, "estran", "transmis",
                        f"Message remis à {echange.agent}, qui travaille sur « {carte.titre} ».",
                        agent=echange.agent, carte=carte.id,
                    )  # fmt: skip
                    signaler("conversation.message", conversation=conversation.id, transmis=True)
                    return

        # 2. Nouvelle demande : réponse, actions proposées, et tâche confiée aussitôt.
        livrables: dict[str, str] = {}
        for e in precedents[-ECHANGES_CONTEXTE:]:
            if e.nature == "tache" and e.agent and e.carte:
                livrables.update(
                    await asyncio.to_thread(
                        vues.livrables_cartes,
                        contexte.dossier,
                        e.agent,
                        [e.carte],
                        LONGUEUR_CONTEXTE_LIVRABLE,
                    )
                )
        rappel = contexte_conversation(conversation, precedents, livrables)
        try:
            resultat = await pilotage.analyser(
                texte,
                historique=rappel,
                agent_force=agent_force,
                agent_precedent=suite[0].agent if suite else None,
            )
        except HTTPException as exc:
            await reg.ajouter(conversation.id, "estran", "reponse", str(exc.detail),
                              donnees={"erreur": True})  # fmt: skip
            return
        reponse = (resultat.get("reponse") or "").strip()
        actions = resultat.get("actions") or []
        proposition = resultat.get("proposition")
        if reponse or actions:
            await reg.ajouter(
                conversation.id, "estran", "reponse", reponse,
                donnees={"actions": actions, "modele": resultat.get("modele")},
            )  # fmt: skip
        if proposition:
            agent = proposition["agent"]
            try:
                carte = await creer_carte(agent, proposition, rappel, texte)
            except (ErreurConfiguration, ValueError) as exc:
                await reg.ajouter(conversation.id, "estran", "reponse",
                                  f"La tâche n'a pas pu être créée : {exc}",
                                  donnees={"erreur": True})  # fmt: skip
                return
            await reg.ajouter(
                conversation.id, "estran", "tache", "", agent=agent, carte=carte.id,
                donnees={
                    "titre": carte.titre, "origine": "conversation",
                    "decideur": proposition.get("decideur"), "motif": proposition.get("motif"),
                    "candidats": [c["nom"] for c in proposition.get("candidats") or []],
                },
            )  # fmt: skip
            if contexte.commander is not None:
                with contextlib.suppress(Exception):
                    await contexte.commander(agent, TypeMessage.REVEILLER, {})
        elif not reponse and not actions:
            await reg.ajouter(
                conversation.id, "estran", "reponse",
                "Je n'ai rien à proposer pour cette demande. Reformulez-la ou précisez-la.",
            )  # fmt: skip
        signaler(
            "conversation.message", conversation=conversation.id, transmis=False,
            confie=proposition["agent"] if proposition else None, actions=len(actions),
        )  # fmt: skip

    @app.get("/api/conversations")
    async def lister(
        recherche: str = Query("", max_length=200),
        limite: int = Query(30, ge=1, le=200),
        archivees: bool = False,
    ) -> dict[str, Any]:
        try:
            await rattacher()
        except Exception:  # le rattachement ne doit pas priver de la liste
            journal.warning("Rattachement des cartes aux conversations impossible", exc_info=True)
        reg = registre()
        conversations = await reg.lister(recherche=recherche, limite=limite, archivees=archivees)
        taches = await reg.taches([c.id for c in conversations])
        attente: dict[tuple[str, str], int] = {}
        for d in await contexte.magasin("approbations").en_attente():
            attente[(d.agent, d.carte)] = attente.get((d.agent, d.carte), 0) + 1
        resultat = []
        for c in conversations:
            liees = taches.get(c.id, [])
            etat = None
            if liees:
                carte = await lire_carte(*liees[-1])
                etat = carte.etat.value if carte else None
            resultat.append({
                **c.model_dump(mode="json"),
                "etat": etat,
                "libelle_etat": LIBELLES_ETATS[EtatCarte(etat)] if etat else None,
                "accords_attendus": sum(attente.get(t, 0) for t in liees),
                "taches": len(liees),
            })  # fmt: skip
        return {"conversations": resultat}

    @app.post("/api/conversations", status_code=201)
    async def creer(demande: EnvoiMessage) -> dict[str, Any]:
        texte = demande.texte.strip()
        if not texte:
            raise HTTPException(422, "Le message est vide.")
        agent_force = (demande.agent or "").strip() or None
        if agent_force and agent_force not in contexte.dossier.agents_existants():
            raise HTTPException(404, f"Agent inconnu : {agent_force}")
        conversation = await registre().creer(titre_de(texte))
        await envoyer(conversation, demande)
        return await detail(conversation.id)

    @app.get("/api/conversations/de-carte/{agent}/{id_carte}")
    async def de_carte(agent: str, id_carte: str) -> dict[str, Any]:
        await rattacher()
        id_conv = (await registre().cartes_rattachees()).get((agent, id_carte))
        if id_conv is None:
            raise HTTPException(404, "Cette carte n'appartient à aucune conversation.")
        return {"id": id_conv}

    @app.get("/api/conversations/{id_conversation}")
    async def lire(id_conversation: str) -> dict[str, Any]:
        return await detail(id_conversation)

    @app.patch("/api/conversations/{id_conversation}")
    async def modifier(id_conversation: str, m: ModificationConversation) -> dict[str, Any]:
        try:
            await registre().modifier(id_conversation, titre=m.titre, archivee=m.archivee)
        except KeyError:
            raise HTTPException(404, "Conversation introuvable.") from None
        return await detail(id_conversation)

    @app.post("/api/conversations/{id_conversation}/messages")
    async def message(id_conversation: str, demande: EnvoiMessage) -> dict[str, Any]:
        try:
            conversation = await registre().lire(id_conversation)
        except KeyError:
            raise HTTPException(404, "Conversation introuvable.") from None
        await envoyer(conversation, demande)
        return await detail(id_conversation)

    @app.post("/api/conversations/{id_conversation}/actions")
    async def actions(id_conversation: str, a_faire: ActionsAFaire) -> dict[str, Any]:
        verrou_conv = verrous_actions.setdefault(id_conversation, asyncio.Lock())
        async with verrou_conv:
            reg = registre()
            echanges = {e.id: e for e in await reg_echanges(id_conversation)}
            source = echanges.get(a_faire.echange)
            if source is None or source.nature != "reponse":
                raise HTTPException(404, "Réponse introuvable dans cette conversation.")
            if source.donnees.get("faites"):
                raise HTTPException(409, "Ces actions ont déjà été traitées.")
            proposees = [
                (a.get("action"), a.get("parametres"))
                for a in source.donnees.get("actions") or []
                if isinstance(a, dict)
            ]
            for action in a_faire.actions:
                if (action.action, action.parametres) not in proposees:
                    raise HTTPException(
                        422, f"Action non proposée dans cette réponse : {action.action}"
                    )
            resultats = await pilotage.faire(a_faire.actions)
            await reg.modifier_echange(source.id, donnees={"faites": True})
            faites = sum(1 for r in resultats if r.get("ok"))
            await reg.ajouter(
                id_conversation, "estran", "bilan",
                f"{faites} action{'s' if faites > 1 else ''} faite{'s' if faites > 1 else ''} "
                f"sur {len(resultats)}.",
                donnees={"resultats": resultats, "reponse": source.id},
            )  # fmt: skip
        return await detail(id_conversation)

    async def reg_echanges(id_conversation: str) -> list[Echange]:
        reg = registre()
        try:
            await reg.lire(id_conversation)
        except KeyError:
            raise HTTPException(404, "Conversation introuvable.") from None
        echanges: list[Echange] = await reg.echanges(id_conversation)
        return echanges

    @app.post("/api/conversations/{id_conversation}/taches/{id_echange}/agent")
    async def changer_agent(
        id_conversation: str, id_echange: str, changement: ChangementAgent
    ) -> dict[str, Any]:
        reg = registre()
        echange = next((e for e in await reg_echanges(id_conversation) if e.id == id_echange), None)
        if echange is None or echange.nature != "tache" or not echange.agent or not echange.carte:
            raise HTTPException(404, "Tâche introuvable dans cette conversation.")
        nouvel = changement.agent.strip()
        if nouvel == echange.agent:
            return await detail(id_conversation)
        if nouvel not in contexte.dossier.agents_existants():
            raise HTTPException(404, f"Agent inconnu : {nouvel}")
        ancienne = await lire_carte(echange.agent, echange.carte)
        if ancienne is None:
            raise HTTPException(404, "Carte introuvable.")
        if ancienne.etat is not EtatCarte.A_FAIRE:
            raise HTTPException(
                409, "La tâche a déjà commencé : envoyez plutôt une nouvelle demande avec @agent."
            )
        try:
            await contexte.kanban(echange.agent).transitionner(
                ancienne.id, EtatCarte.ANNULE, motif=f"Confiée à {nouvel} depuis la conversation."
            )
        except (TransitionInterdite, ConflitConcurrent) as exc:
            raise HTTPException(409, str(exc)) from None
        tableau = contexte.kanban(nouvel)
        id_carte = await tableau.creer(
            ancienne.model_copy(
                update={
                    "id": "",
                    "etat": EtatCarte.A_FAIRE,
                    "agent": None,
                    "revision": 0,
                    "verrou_agent": None,
                    "verrou_echeance": None,
                    "motif": None,
                    "nb_escalades": 0,
                    "dependances": [],
                    "parent": None,
                }
            )
        )
        await reg.modifier_echange(
            echange.id, agent=nouvel, carte=id_carte,
            donnees={"remplace": {"agent": echange.agent, "carte": ancienne.id},
                     "decideur": "proprietaire", "motif": "Agent choisi par vous."},
        )  # fmt: skip
        if contexte.commander is not None:
            with contextlib.suppress(Exception):
                await contexte.commander(nouvel, TypeMessage.REVEILLER, {})
        return await detail(id_conversation)

"""Centre de contrôle du propriétaire, dans le processus du superviseur (lot 4, ADR 0021).

Seul le superviseur écoute les canaux (un seul lecteur de Telegram, qui refuse deux
relèves simultanées avec le même jeton). Le centre :

- reçoit les réponses aux demandes d'approbation (boutons, ou commandes ``/approuver``,
  ``/refuser``, ``/modifier``), les enregistre et remet la carte « En cours » : l'agent la
  reprend et lit la réponse (EF-HUM-04) ;
- fait expirer les demandes sans réponse, ce qui vaut refus (EF-HUM-05) ;
- débloque les cartes arrêtées par un plafond de période quand la période suivante
  commence (EF-BUD-03) ;
- exécute les commandes minimales (EF-HUM-07) : statut, kanban, nouvelle tâche, pause,
  reprise, arrêt, priorité, approbation, budget ;
- remet à la planification un message qui correspond à un déclencheur « message »
  (EF-PLA-01, étape 4.6), et transmet tout autre texte à l'agent, qui le lira au prochain
  appel de modèle (EF-HUM-08).

Les canaux ne remettent que les messages des expéditeurs autorisés (EF-HUM-10).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from estran.core.budgets import PREFIXE_MOTIF_BUDGET, GardienBudgets
from estran.core.evenements import signaler
from estran.core.interpellation import message_reponse, message_sans_reponse
from estran.core.liaison import TypeMessage
from estran.interfaces.communication import Canal
from estran.interfaces.erreurs import ConflitConcurrent, ErreurEstran, TransitionInterdite
from estran.interfaces.stockage import Kanban, RegistreApprobations
from estran.interfaces.types import (
    Acteur,
    Carte,
    DemandeApprobation,
    EtatCarte,
    MessageEntrant,
    NatureDemande,
    ReponseApprobation,
    StatutEvenement,
)

__all__ = ["AIDE", "CentreControle", "Pilote", "Planification", "decrire_demande"]


class Pilote(Protocol):
    """Ce que le centre attend du superviseur."""

    async def commander(self, agent: str, type_: TypeMessage, **champs: Any) -> bool: ...

    def arreter(self) -> None: ...

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]: ...


class Planification(Protocol):
    """Ce que le centre attend de la planification (étape 4.6)."""

    async def aiguiller(self, message: MessageEntrant) -> str | None: ...

    async def resume(self) -> str: ...


AIDE = """Commandes d'Estran :
/statut : état des agents, approbations en attente et budgets
/kanban [projet] : cartes en cours et à faire
/tache [@agent] <projet> <titre> : nouvelle carte
/priorite <carte> <1 à 5> : changer la priorité (1 = la plus haute)
/approbations : demandes en attente
/approuver <demande> ; /refuser <demande> [motif] ; /modifier <demande> <consigne>
/repondre <demande> <réponse> : répondre à une question d'un agent
/budget : consommation et plafonds
/declencheurs : tâches planifiées, prochaines échéances et coût mensuel estimé
/pause [@agent] ; /reprise [@agent] ; /arret : arrêter Estran
Tout autre message est transmis à l'agent (@agent pour en choisir un)."""

ETATS_VISIBLES = (
    EtatCarte.EN_COURS,
    EtatCarte.EN_ATTENTE_APPROBATION,
    EtatCarte.EN_VALIDATION,
    EtatCarte.A_FAIRE,
    EtatCarte.BLOQUE,
)

_NATURES = {
    "action": "Action à approuver",
    "action_inconnue": "Action interrompue par une panne",
    "validation_humaine": "Validation du résultat",
    "confirmation_budget": "Confirmation de démarrage (coût)",
    "question": "Question de l'agent (il continue sans attendre)",
}


def decrire_demande(demande: DemandeApprobation) -> str:
    """Texte d'une demande d'approbation (EF-HUM-04), sans mise en forme."""
    lignes = [
        f"{_NATURES.get(demande.nature.value, demande.nature.value)} : {demande.id}",
        f"Agent {demande.agent}, projet {demande.projet or '-'}",
        f"Carte : {demande.titre_carte or demande.carte}",
    ]
    if demande.outil:
        lignes.append(f"Action : {demande.outil}")
    if demande.parametres:
        parametres = ", ".join(f"{k} = {v!s:.200}" for k, v in demande.parametres.items())
        lignes.append(f"Paramètres : {parametres}")
    if demande.categories:
        lignes.append("Catégories : " + ", ".join(str(c) for c in demande.categories))
    if demande.raison:
        lignes.append(f"Raison : {demande.raison}")
    if demande.cout_estime is not None:
        lignes.append(f"Coût estimé : {demande.cout_estime:.4f}")
    if demande.consequences:
        lignes.append(f"Conséquences : {demande.consequences}")
    if demande.expiration is not None:
        expiration = demande.expiration.astimezone().strftime("%d/%m %H:%M")
        lignes.append(f"Sans réponse le {expiration}, la demande sera refusée.")
    return "\n".join(lignes)


def _maintenant() -> datetime:
    return datetime.now(UTC)


class CentreControle:
    """Traite ce que le propriétaire envoie et tient les échéances des approbations."""

    def __init__(
        self,
        *,
        pilote: Pilote,
        agents: Sequence[str],
        kanban: Callable[[str], Kanban],
        approbations: RegistreApprobations,
        canaux: Sequence[Canal] = (),
        budgets: GardienBudgets | None = None,
        horloge: Callable[[], datetime] = _maintenant,
        periode_s: float = 30.0,
        recharger: Callable[[], None] | None = None,
        planification: Planification | None = None,
    ) -> None:
        self._pilote = pilote
        self.planification = planification
        #: Liste partagée : le superviseur la tient à jour (agents créés ou retirés).
        self._agents = agents if isinstance(agents, list) else list(agents)
        self._kanban = kanban
        self._approbations = approbations
        self._canaux = {c.nom: c for c in canaux}
        self._budgets = budgets
        self._horloge = horloge
        self._periode = periode_s
        self._recharger = recharger
        #: Auteur → demande dont il doit écrire la consigne (bouton « Modifier »).
        self._consignes_attendues: dict[str, str] = {}

    # --- Boucles de fond ------------------------------------------------------------------

    async def executer(self, arret: asyncio.Event) -> None:
        """Écoute les canaux et tient les échéances jusqu'à l'arrêt."""
        taches = [
            asyncio.create_task(self._ecouter(canal), name=f"estran-canal-{nom}")
            for nom, canal in self._canaux.items()
        ]
        try:
            while not arret.is_set():
                await self.echeances()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(arret.wait(), self._periode)
        finally:
            for tache in taches:
                tache.cancel()
            for tache in taches:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await tache

    async def _ecouter(self, canal: Canal) -> None:
        delai = 1.0
        while True:
            try:
                async for message in canal.recevoir():
                    delai = 1.0
                    await self.traiter(message)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # canal coupé : on réessaie en espaçant
                signaler(
                    "controle.canal", canal=canal.nom, statut=StatutEvenement.ERREUR,
                    erreur=str(exc),
                )  # fmt: skip
            await asyncio.sleep(delai)
            delai = min(delai * 2, 300.0)

    async def echeances(self) -> None:
        """Expirations (EF-HUM-05) et déblocage des cartes arrêtées par un budget."""
        if self._recharger is not None:
            try:
                self._recharger()
            except ErreurEstran as exc:  # l'ancienne configuration reste active
                signaler("controle.rechargement", statut=StatutEvenement.ERREUR, erreur=str(exc))
        try:
            for demande in await self._approbations.expirer(self._horloge()):
                if demande.nature is NatureDemande.QUESTION:
                    await self._remettre_reponse(demande, message_sans_reponse(demande))
                    continue
                await self._reprendre_carte(demande)
                await self.notifier(
                    f"Demande {demande.id} expirée sans réponse : refusée "
                    f"(carte « {demande.titre_carte} »)."
                )
            await self._debloquer_budgets()
        except ErreurEstran as exc:
            signaler("controle.echeances", statut=StatutEvenement.ERREUR, erreur=str(exc))

    async def _debloquer_budgets(self) -> None:
        if self._budgets is None:
            return
        for agent in self._agents:
            kanban = self._kanban(agent)
            for carte in await kanban.lister(etat=EtatCarte.BLOQUE):
                if not (carte.motif or "").startswith(PREFIXE_MOTIF_BUDGET):
                    continue
                if await self._budgets.motif_blocage(agent, carte.projet) is None:
                    with contextlib.suppress(ConflitConcurrent, TransitionInterdite):
                        await kanban.transitionner(
                            carte.id, EtatCarte.A_FAIRE, acteur=Acteur.PROPRIETAIRE,
                            motif="Nouvelle période de budget.",
                        )  # fmt: skip
                        signaler("budget.deblocage", agent=agent, carte=carte.id)

    # --- Envoi ----------------------------------------------------------------------------

    async def notifier(self, texte: str, canal: str | None = None) -> None:
        cibles = [self._canaux[canal]] if canal in self._canaux else list(self._canaux.values())
        for cible in cibles:
            try:
                await cible.envoyer(texte)
                return
            except Exception as exc:
                signaler(
                    "controle.envoi", canal=cible.nom, statut=StatutEvenement.ERREUR,
                    erreur=str(exc),
                )  # fmt: skip

    async def alerter(self, texte: str, canaux: Sequence[str] | None = None) -> bool:
        """Envoie une alerte (EF-ALR-03) par le premier canal qui répond, dans l'ordre de
        ``canaux`` (``None`` : tous les canaux actifs, Telegram puis l'e-mail de secours).

        Un nom désigne aussi un canal combiné qui le contient (``telegram`` pour
        ``telegram+email``). Vrai si un canal a pris le message.
        """
        if canaux is None:
            cibles = list(self._canaux.values())
        else:
            cibles = []
            for nom in canaux:
                for canal in self._canaux.values():
                    if (nom == canal.nom or nom in canal.nom.split("+")) and canal not in cibles:
                        cibles.append(canal)
        for cible in cibles:
            try:
                await cible.envoyer(texte)
                return True
            except Exception as exc:
                signaler(
                    "controle.envoi", canal=cible.nom, statut=StatutEvenement.ERREUR,
                    erreur=str(exc),
                )  # fmt: skip
        return False

    # --- Réception ------------------------------------------------------------------------

    async def traiter(self, message: MessageEntrant) -> str:
        """Traite un message reçu et renvoie la réponse, aussi envoyée sur son canal."""
        try:
            reponse = await self._traiter(message)
        except (ErreurEstran, KeyError, ValueError) as exc:
            reponse = f"Impossible : {exc}"
        signaler("controle.message", canal=message.canal, commande=message.texte[:40])
        if reponse:
            await self.notifier(reponse, message.canal)
        return reponse

    async def _traiter(self, message: MessageEntrant) -> str:
        if message.demande is not None and message.reponse is not None:
            if message.reponse is ReponseApprobation.MODIFIEE and not message.texte:
                self._consignes_attendues[message.auteur] = message.demande
                return f"Écrivez la consigne pour la demande {message.demande}."
            return await self.repondre(
                message.demande, message.reponse, message.auteur, message.canal, message.texte
            )
        texte = message.texte.strip()
        attendue = self._consignes_attendues.pop(message.auteur, None)
        if attendue is not None and not texte.startswith("/"):
            return await self.repondre(
                attendue, ReponseApprobation.MODIFIEE, message.auteur, message.canal, texte
            )
        if not texte:
            return ""
        if not texte.startswith("/"):
            if self.planification is not None:
                reponse = await self.planification.aiguiller(message)
                if reponse is not None:
                    return reponse
            agent, reste = self._agent_cible(texte.split())
            if not reste:
                return "Message vide."
            if await self._pilote.commander(agent, TypeMessage.MESSAGE, texte=" ".join(reste)):
                return f"Transmis à {agent}, lu au prochain appel de modèle."
            return f"Agent {agent} injoignable pour l'instant."
        commande, *args = texte.split()
        commande = commande[1:].split("@")[0].lower()  # /statut@EstranBot
        return await self._commande(commande, args, message)

    def _agent_cible(self, mots: list[str]) -> tuple[str, list[str]]:
        if mots and mots[0].startswith("@") and mots[0][1:] in self._agents:
            return mots[0][1:], mots[1:]
        if not self._agents:
            raise ValueError("aucun agent configuré.")
        return self._agents[0], mots

    async def _commande(self, commande: str, args: list[str], message: MessageEntrant) -> str:
        auteur, canal = message.auteur, message.canal
        if commande in ("aide", "start", "help"):
            return AIDE
        if commande == "statut":
            return await self._statut()
        if commande == "kanban":
            return await self._lister_kanban(args[0] if args else None)
        if commande == "tache":
            return await self._nouvelle_tache(args)
        if commande == "priorite":
            return await self._priorite(args)
        if commande == "approbations":
            return await self._lister_approbations()
        if commande == "repondre":
            if len(args) < 2:
                return "Usage : /repondre <demande> <réponse>"
            return await self.repondre(
                args[0], ReponseApprobation.REPONDUE, auteur, canal, " ".join(args[1:])
            )
        if commande in ("approuver", "refuser", "modifier"):
            if not args:
                return f"Usage : /{commande} <demande> [texte]"
            reponse = {
                "approuver": ReponseApprobation.APPROUVEE,
                "refuser": ReponseApprobation.REFUSEE,
                "modifier": ReponseApprobation.MODIFIEE,
            }[commande]
            if reponse is ReponseApprobation.MODIFIEE and len(args) < 2:
                return "Usage : /modifier <demande> <consigne>"
            return await self.repondre(args[0], reponse, auteur, canal, " ".join(args[1:]))
        if commande == "budget":
            return await self._budget()
        if commande in ("declencheurs", "planification"):
            if self.planification is None:
                return "Planification indisponible ici (gérée par le superviseur)."
            return await self.planification.resume()
        if commande in ("pause", "reprise"):
            agents = [self._agent_cible(args)[0]] if args else self._agents
            type_ = TypeMessage.SUSPENDRE if commande == "pause" else TypeMessage.REPRENDRE
            faits = [a for a in agents if await self._pilote.commander(a, type_)]
            if not faits:
                return "Aucun agent joignable."
            verbe = "suspendu" if commande == "pause" else "repris"
            return f"{', '.join(faits)} : {verbe}."
        if commande == "arret":
            self._pilote.arreter()
            return "Arrêt propre d'Estran demandé."
        return f"Commande inconnue : /{commande}. /aide pour la liste."

    # --- Approbations ---------------------------------------------------------------------

    async def repondre(
        self, id_demande: str, reponse: ReponseApprobation, auteur: str, canal: str,
        commentaire: str = "",
    ) -> str:  # fmt: skip
        existante = await self._approbations.lire(id_demande)
        question = existante is not None and existante.nature is NatureDemande.QUESTION
        if question and (reponse is not ReponseApprobation.REPONDUE or not commentaire.strip()):
            return f"La demande {id_demande} est une question : /repondre {id_demande} <réponse>"
        if not question and reponse is ReponseApprobation.REPONDUE:
            return f"La demande {id_demande} attend un accord : /approuver ou /refuser."
        try:
            demande = await self._approbations.repondre(
                id_demande, reponse, auteur=auteur, canal=canal, commentaire=commentaire
            )
        except ConflitConcurrent as exc:
            return str(exc)
        if question:
            await self._remettre_reponse(demande, message_reponse(demande))
            signaler("controle.reponse", demande=demande.id, reponse=reponse.value)
            return f"Réponse transmise à {demande.agent} (carte « {demande.titre_carte} »)."
        await self._reprendre_carte(demande)
        signaler("controle.reponse", demande=demande.id, reponse=reponse.value)
        libelle = {
            ReponseApprobation.APPROUVEE: "approuvée",
            ReponseApprobation.REFUSEE: "refusée",
            ReponseApprobation.MODIFIEE: "refusée avec consigne",
            ReponseApprobation.EXPIREE: "expirée",
            ReponseApprobation.REPONDUE: "répondue",
        }[reponse]
        return f"Demande {demande.id} {libelle} ; la carte « {demande.titre_carte} » reprend."

    async def _remettre_reponse(self, demande: DemandeApprobation, texte: str) -> None:
        """Question non bloquante (ADR 0092) : la réponse va à la boucle de la carte, qui
        n'a jamais quitté « En cours »."""
        await self._pilote.commander(
            demande.agent, TypeMessage.MESSAGE, texte=texte, carte=demande.carte
        )

    async def _reprendre_carte(self, demande: DemandeApprobation) -> None:
        """Remet la carte « En cours » : l'agent la reprend et lit la réponse."""
        kanban = self._kanban(demande.agent)
        with contextlib.suppress(ConflitConcurrent, TransitionInterdite):
            carte = await kanban.lire(demande.carte)
            if carte.etat is EtatCarte.EN_ATTENTE_APPROBATION:
                await kanban.transitionner(
                    carte.id, EtatCarte.EN_COURS, acteur=Acteur.PROPRIETAIRE,
                    motif=f"Réponse à la demande {demande.id}.",
                )  # fmt: skip
        await self._pilote.commander(demande.agent, TypeMessage.REPRENDRE)

    async def _lister_approbations(self) -> str:
        demandes = await self._approbations.en_attente()
        if not demandes:
            return "Aucune demande en attente."
        return "\n\n".join(decrire_demande(d) for d in demandes)

    # --- Kanban ---------------------------------------------------------------------------

    async def _lister_kanban(self, projet: str | None) -> str:
        lignes: list[str] = []
        for agent in self._agents:
            cartes = [
                c for c in await self._kanban(agent).lister(projet) if c.etat in ETATS_VISIBLES
            ]
            if not cartes:
                continue
            lignes.append(f"Agent {agent} :")
            lignes += [_ligne_carte(c) for c in cartes[:30]]
        return "\n".join(lignes) or "Aucune carte ouverte."

    async def _nouvelle_tache(self, args: list[str]) -> str:
        agent, reste = self._agent_cible(args)
        if len(reste) < 2:
            return "Usage : /tache [@agent] <projet> <titre>"
        carte = Carte(projet=reste[0], titre=" ".join(reste[1:]), auteur="proprietaire")
        id_carte = await self._kanban(agent).creer(carte)
        await self._pilote.commander(agent, TypeMessage.REPRENDRE)
        return f"Carte {id_carte} créée pour {agent} dans {reste[0]}."

    async def _priorite(self, args: list[str]) -> str:
        if len(args) != 2 or not args[1].isdigit():
            return "Usage : /priorite <carte> <1 à 5>"
        for agent in self._agents:
            kanban = self._kanban(agent)
            try:
                carte = await kanban.lire(args[0])
            except ErreurEstran:
                continue
            await kanban.modifier(carte.id, {"priorite": int(args[1])})
            return f"Priorité de « {carte.titre} » : {args[1]}."
        return f"Carte introuvable : {args[0]}"

    # --- Statut et budget -----------------------------------------------------------------

    async def _statut(self) -> str:
        lignes = ["Agents :"]
        for nom, etat in sorted(self._pilote.etats_agents().items()):
            motif = etat.get("motif_suspension")
            lignes.append(f"- {nom} : {etat.get('etat')}" + (f" ({motif})" if motif else ""))
        attente = await self._approbations.en_attente()
        lignes.append(f"Approbations en attente : {len(attente)}")
        if self._budgets is not None:
            atteints = [e for e in await self._budgets.etats(tous=True) if e.fraction >= 0.8]
            lignes += [f"Budget : {e.decrire()}" for e in atteints]
        return "\n".join(lignes)

    async def _budget(self) -> str:
        if self._budgets is None:
            return "Aucun suivi de budget configuré."
        etats = await self._budgets.etats(tous=True)
        if not etats:
            return "Aucun plafond défini dans budgets.yaml."
        return "\n".join(e.decrire() for e in etats)


def _ligne_carte(carte: Carte) -> str:
    etat = carte.etat.value.replace("_", " ")
    return f"- [{etat}] P{carte.priorite} {carte.titre} ({carte.projet}, {carte.id})"

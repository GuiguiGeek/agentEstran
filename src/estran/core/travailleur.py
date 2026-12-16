"""Côté agent de la supervision (étape 1.6) : enchaîner les cartes sous le contrôle du
superviseur.

Le travailleur appelle :meth:`BoucleAgentique.executer_une_carte` en boucle et :

- envoie un battement à intervalle fixe, y compris pendant un long appel de modèle, pour
  que le superviseur détecte un agent mort ou figé (ET-ARC-02) ;
- espace ses recherches quand il n'y a rien à faire ou que les modèles sont indisponibles
  (délai doublé jusqu'à un plafond, remis au minimum après une carte traitée) ;
- se suspend après un coupe-circuit et attend que le propriétaire le relance (EF-HUM-09) ;
- applique un rechargement de configuration au début de la boucle suivante, jamais au
  milieu d'une carte ; une configuration refusée laisse l'ancienne active (ET-CFG-02) ;
- s'arrête proprement : le tour en cours a ``delai_s`` pour finir, sinon il est interrompu,
  ce qui équivaut à un crash dont la boucle sait reprendre (points de reprise, ET-ARC-03) ;
- mène jusqu'à ``simultanees`` boucles à la fois (EF-PLA-05, 1 par défaut) : chacune prend
  sa carte par le verrou du kanban, et un rechargement attend qu'aucune ne soit en cours ;
- quand aucune carte n'est éligible, lance au plus une session de recherche proactive à la
  fois (EF-PRO-01, ADR 0033) ; toute commande du superviseur (nouvelle carte, message,
  rechargement, suspension, arrêt) l'interrompt, et elle rend un rapport (EF-PRO-03, 04).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from estran.core.boucle import FileMessagesProprietaire, ResultatBoucle
from estran.core.config import ConfigSuperviseur
from estran.core.evenements import signaler
from estran.core.liaison import EtatAgent, TypeMessage
from estran.interfaces.types import StatutBoucle, StatutEvenement

__all__ = ["ExecuteurCartes", "LanceurProactif", "TravailleurAgent"]


class ExecuteurCartes(Protocol):
    """Ce que le travailleur attend de la boucle : :class:`BoucleAgentique` le fournit."""

    messages: FileMessagesProprietaire

    async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None: ...

    async def attendre_curations(self) -> None: ...


class LanceurProactif(Protocol):
    """Ce que le travailleur attend du mode proactif : :class:`RechercheProactive` le fournit.

    ``lancer`` rend ``None`` quand il n'y a pas de session à mener (rien dépensé).
    """

    async def lancer(self, interruption: asyncio.Event | None = None) -> object | None: ...

    async def carte_eligible(self) -> bool:
        """Vrai si une carte attend l'agent : la session en cours doit s'arrêter."""
        ...


Envoyer = Callable[..., None]
"""``envoyer(TypeMessage, **champs)`` : écrit un message pour le superviseur, sans bloquer."""


class TravailleurAgent:
    """Boucle de vie d'un processus d'agent."""

    def __init__(
        self,
        boucle: ExecuteurCartes,
        envoyer: Envoyer,
        config: ConfigSuperviseur | None = None,
        *,
        recharger: Callable[[], Awaitable[None]] | None = None,
        simultanees: int = 1,
        proactif: LanceurProactif | None = None,
    ) -> None:
        if simultanees < 1:
            raise ValueError("Au moins une boucle simultanée.")
        self.boucle = boucle
        self.simultanees = simultanees
        self.config = config or ConfigSuperviseur()
        self.etat = EtatAgent.DEMARRAGE
        self._en_cours = 0
        self._actifs = 0
        self.motif_suspension = ""
        self._envoyer = envoyer
        self._recharger = recharger
        self._generation_reveil = 0
        self._reveils: set[asyncio.Event] = set()
        self._arret = asyncio.Event()
        self._delai_arret = self.config.delai_arret_s
        self._recharge_demandee = False
        self._suspendu = False
        self._attente = self.config.attente_min_s
        self.proactif = proactif
        self._interruption_proactive: asyncio.Event | None = None
        #: Vérifications proactives en vol : asyncio ne garde qu'une référence faible aux
        #: tâches, une tâche sans autre référence peut disparaître avant d'avoir fini.
        self._verifications: set[asyncio.Task[None]] = set()

    # --- Commandes du superviseur (appelées dans la boucle d'événements) -----------------

    def commande(self, message: dict[str, Any]) -> None:
        type_ = message.get("type")
        if self._interruption_proactive is not None:
            if type_ == TypeMessage.REVEILLER:
                # Réveil périodique ou nouvelle carte : la session ne s'arrête que si une
                # carte est vraiment éligible (EF-PRO-03).
                self._lancer_verification()
            elif type_ != TypeMessage.REPRENDRE:
                # Message, rechargement, suspension ou arrêt priment sur la session.
                self._interruption_proactive.set()
        if type_ == TypeMessage.ARRETER:
            delai = message.get("delai_s")
            if isinstance(delai, int | float) and delai > 0:
                self._delai_arret = float(delai)
            self._arret.set()
        elif type_ == TypeMessage.RECHARGER:
            self._recharge_demandee = True
        elif type_ == TypeMessage.SUSPENDRE:
            self._suspendre("Suspendu par le propriétaire.")
        elif type_ == TypeMessage.REPRENDRE:
            if self._suspendu:
                self._suspendu = False
                self.motif_suspension = ""
                self._attente = self.config.attente_min_s
                signaler("superviseur.reprise")
        elif type_ == TypeMessage.MESSAGE:
            texte = message.get("texte")
            carte = message.get("carte")
            if isinstance(texte, str) and texte:
                # Adressé à une carte (réponse à une question, ADR 0092) : lu par sa boucle.
                self.boucle.messages.deposer(texte, carte if isinstance(carte, str) else None)
        elif type_ == TypeMessage.REVEILLER:
            # Nouvelle carte probable : la recherche suivante repart du délai minimal.
            self._attente = self.config.attente_min_s
        self._signaler_reveil()

    def reveiller(self) -> None:
        """Nouvelle carte arrivée (délégation, kanban partagé) : chercher sans attendre."""
        self._attente = self.config.attente_min_s
        if self._interruption_proactive is not None:
            # Une session proactive en cours s'arrête si la carte est éligible (EF-PRO-03).
            self._lancer_verification()
        self._signaler_reveil()

    def _signaler_reveil(self) -> None:
        self._generation_reveil += 1
        for evenement in list(self._reveils):
            evenement.set()

    def arreter(self, delai_s: float | None = None) -> None:
        """Arrêt propre demandé localement (signal, fin de l'entrée standard)."""
        self.commande({"type": TypeMessage.ARRETER, "delai_s": delai_s})

    # --- Boucle --------------------------------------------------------------------------

    async def executer(self) -> None:
        battements = asyncio.create_task(self._battre(), name="estran-battement")
        self._changer(EtatAgent.INACTIF)
        try:
            fils = [
                asyncio.create_task(self._fil(), name=f"estran-boucle-{i + 1}")
                for i in range(self.simultanees)
            ]
            try:
                await asyncio.gather(*fils)
            finally:
                for fil in fils:
                    fil.cancel()
            self._changer(EtatAgent.ARRET)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.boucle.attendre_curations(), self._delai_arret)
        finally:
            battements.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await battements
            self._changer(EtatAgent.ARRETE)
            self._envoyer(TypeMessage.ARRETE)

    async def _fil(self) -> None:
        """Une boucle de cartes ; ``simultanees`` fils tournent côte à côte."""
        while not self._arret.is_set():
            if self._recharge_demandee and self._en_cours == 0:
                await self._appliquer_rechargement()
            if self._suspendu:
                self._changer(EtatAgent.SUSPENDU)
                await self._patienter(None)
                continue
            if self._recharge_demandee:  # une autre boucle finit sa carte : on l'attend
                await self._patienter(self.config.attente_min_s)
                continue
            generation = self._generation_reveil
            attente, rien_a_faire = await self._une_carte()
            if (
                attente > 0
                and rien_a_faire
                and self._actifs == 0
                and await self._session_proactive()
            ):
                attente = 0
            if attente > 0:
                await self._patienter(attente, generation)

    async def _une_carte(self) -> tuple[float, bool]:
        """Traite au plus une carte ; rend ``(attente, rien_a_faire)``."""
        tache = asyncio.create_task(self.boucle.executer_une_carte())
        arret = asyncio.create_task(self._arret.wait())
        self._en_cours += 1
        self._actifs += 1
        try:
            await asyncio.wait({tache, arret}, return_when=asyncio.FIRST_COMPLETED)
            if not tache.done():
                # Arrêt demandé pendant une carte : le tour en cours a le délai pour finir.
                self._changer(EtatAgent.ARRET)
                await asyncio.wait({tache}, timeout=self._delai_arret)
                if not tache.done():
                    tache.cancel()
                    signaler("superviseur.interruption", delai_s=self._delai_arret)
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await tache
                    return 0, False
        finally:
            arret.cancel()
            self._en_cours -= 1
            self._actifs -= 1
        try:
            resultat = tache.result()
        except asyncio.CancelledError:
            return 0, False
        except Exception as exc:  # une erreur imprévue ne doit pas tuer l'agent
            signaler("superviseur.erreur_boucle", statut=StatutEvenement.ERREUR, erreur=repr(exc))
            return self._espacer(), False
        return self._apres(resultat), resultat is None

    async def _session_proactive(self) -> bool:
        """Une session proactive si aucune carte ni session n'est en cours ; vrai si menée."""
        if self.proactif is None or self._interruption_proactive is not None or self._actifs > 0:
            return False
        if self._suspendu or self._arret.is_set() or self._recharge_demandee:
            return False
        interruption = asyncio.Event()
        self._interruption_proactive = interruption
        tache = asyncio.create_task(self.proactif.lancer(interruption))
        arret = asyncio.create_task(self._arret.wait())
        self._en_cours += 1
        try:
            await asyncio.wait({tache, arret}, return_when=asyncio.FIRST_COMPLETED)
            if not tache.done():
                # Arrêt : la session a été prévenue par la commande ; délai pour son rapport.
                interruption.set()
                await asyncio.wait({tache}, timeout=self._delai_arret)
                if not tache.done():
                    tache.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await tache
                    return False
        finally:
            arret.cancel()
            self._en_cours -= 1
            self._interruption_proactive = None
        try:
            resultat = tache.result()
        except asyncio.CancelledError:
            return False
        except Exception as exc:  # une session ratée ne doit pas tuer l'agent
            signaler("proactif.erreur", statut=StatutEvenement.ERREUR, erreur=repr(exc))
            return False
        if resultat is None:
            return False
        self._attente = self.config.attente_min_s
        return True

    def _lancer_verification(self) -> None:
        tache = asyncio.ensure_future(self._verifier_proactif())
        self._verifications.add(tache)
        tache.add_done_callback(self._verifications.discard)

    async def _verifier_proactif(self) -> None:
        interruption = self._interruption_proactive
        if interruption is None or self.proactif is None:
            return
        try:
            eligible = await self.proactif.carte_eligible()
        except Exception:  # la vérification de chaque tour prendra le relais
            return
        if eligible:
            interruption.set()

    def _apres(self, resultat: ResultatBoucle | None) -> float:
        if resultat is None:
            if self._actifs == 0:
                self._changer(EtatAgent.INACTIF)
            return self._espacer()
        if self._actifs == 0:
            self._changer(EtatAgent.INACTIF)
        if resultat.statut is StatutBoucle.EN_COURS:
            # Modèles indisponibles ou conflit : la boucle reprendra de son dernier point.
            return self._espacer()
        if resultat.statut is StatutBoucle.INTERROMPUE and resultat.coupe_circuit:
            self._suspendre(resultat.motif)
            return 0
        self._attente = self.config.attente_min_s
        return 0

    def _espacer(self) -> float:
        attente = self._attente
        self._attente = min(self._attente * 2, self.config.attente_max_s)
        return attente

    def _suspendre(self, motif: str) -> None:
        if self._suspendu:
            return
        self._suspendu = True
        self.motif_suspension = motif
        signaler("superviseur.suspension", statut=StatutEvenement.ERREUR, motif=motif)
        self._envoyer(TypeMessage.SUSPENDU, motif=motif)

    async def _patienter(self, delai: float | None, generation: int | None = None) -> None:
        if self._arret.is_set():
            return
        if generation is not None and self._generation_reveil != generation:
            return
        evenement = asyncio.Event()
        self._reveils.add(evenement)
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(evenement.wait(), delai)
        finally:
            self._reveils.discard(evenement)

    async def _appliquer_rechargement(self) -> None:
        self._recharge_demandee = False
        if self._recharger is None:
            return
        try:
            await self._recharger()
        except Exception as exc:  # l'ancienne configuration reste active (ET-CFG-02)
            signaler("superviseur.rechargement", statut=StatutEvenement.ERREUR, erreur=str(exc))
            self._envoyer(TypeMessage.CONFIG, statut="refusee", erreur=str(exc))
            return
        signaler("superviseur.rechargement")
        self._envoyer(TypeMessage.CONFIG, statut="appliquee")

    # --- Battement -----------------------------------------------------------------------

    def _changer(self, etat: EtatAgent) -> None:
        if etat is not self.etat:
            self.etat = etat
            self._battement()

    @property
    def etat_publie(self) -> EtatAgent:
        """« Actif » tant qu'une carte est en traitement, sinon l'état courant."""
        if self._en_cours > 0 and self.etat is EtatAgent.INACTIF:
            return EtatAgent.ACTIF
        return self.etat

    def _battement(self) -> None:
        self._envoyer(
            TypeMessage.BATTEMENT,
            etat=self.etat_publie.value,
            motif=self.motif_suspension or None,
        )

    async def _battre(self) -> None:
        while True:
            self._battement()
            await asyncio.sleep(self.config.intervalle_battement_s)

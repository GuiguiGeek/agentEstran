"""Superviseur : lancer, surveiller et relancer les processus d'agents (étape 1.6).

Un superviseur par machine (verrou posé par l'appelant). Pour chaque agent il :

- lance un processus et lit ses messages (:mod:`estran.core.liaison`) ;
- le déclare mort quand le processus se termine ou que ses battements cessent plus de
  ``battement_max_s`` ; vérifié chaque seconde, un crash est détecté en moins de 10 s
  (ET-ARC-02). La boucle de l'agent reprend à son dernier point de reprise ;
- le relance après un délai qui double à chaque crash, plafonné, et revient au minimum
  après ``stabilite_s`` de fonctionnement sans incident ;
- tient son état à jour (actif, inactif, suspendu, redémarrage…, dernier battement,
  nombre de redémarrages, dernière erreur) pour la carte des composants (ET-OBS-08).

Il surveille aussi les fichiers de configuration relus à chaud : une modification est
entièrement validée par le superviseur, puis chaque agent l'applique au début de sa boucle
suivante ; invalide, elle est refusée, l'ancienne reste active et l'erreur est affichée dans
l'état (ET-CFG-02).

Avec ``agents_voulus``, il suit aussi la liste des agents à faire tourner (EF-AGT-05) : un
agent créé est lancé, un agent suspendu ou supprimé est arrêté proprement, sans toucher aux
autres (EF-AGT-03).

L'arrêt propre (ET-ARC-03) demande à chaque agent de finir son tour en ``delai_arret_s``,
puis termine de force ceux qui ne sont pas sortis ; l'appelant vide ensuite la télémétrie.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from estran.core.config import ConfigSuperviseur
from estran.core.evenements import bus, signaler
from estran.core.liaison import EtatAgent, TypeMessage
from estran.interfaces.types import Evenement, StatutEvenement

__all__ = [
    "EtatSuperviseur",
    "LanceurAgent",
    "PolitiqueRedemarrage",
    "ProcessusAgent",
    "SuiviAgent",
    "Superviseur",
]

journal = logging.getLogger("estran.superviseur")

#: Période de vérification des processus : avec ``battement_max_s`` à 8 s, un agent figé
#: est détecté en moins de 10 s.
PERIODE_VERIFICATION_S = 1.0
#: Délai de grâce après ``delai_arret_s`` avant de terminer un agent de force.
MARGE_ARRET_S = 5.0


class ProcessusAgent(Protocol):
    """Un processus d'agent lancé, vu par le superviseur."""

    @property
    def pid(self) -> int | None: ...

    def messages(self) -> AsyncIterator[dict[str, Any]]:
        """Messages reçus de l'agent, jusqu'à la fin de sa sortie."""
        ...

    async def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
        """Écrit une commande à l'agent ; sans effet si le processus est déjà sorti."""
        ...

    async def attendre(self) -> int:
        """Attend la fin du processus et rend son code de sortie."""
        ...

    def tuer(self) -> None:
        """Termine le processus sans attendre (agent figé, arrêt hors délai)."""
        ...


class LanceurAgent(Protocol):
    async def lancer(self, agent: str) -> ProcessusAgent: ...


@dataclass
class PolitiqueRedemarrage:
    """Délai croissant entre deux relances (ET-ARC-02)."""

    initial_s: float = 1.0
    maximum_s: float = 300.0
    stabilite_s: float = 60.0
    _prochain: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        self._prochain = self.initial_s

    def delai(self, duree_vie_s: float) -> float:
        """Délai avant la relance d'un processus qui a vécu ``duree_vie_s`` secondes."""
        if duree_vie_s >= self.stabilite_s:
            self._prochain = self.initial_s
        delai = self._prochain
        self._prochain = min(self._prochain * 2, self.maximum_s)
        return delai


def _horodatage() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class SuiviAgent:
    """État d'un agent tenu par le superviseur (ET-OBS-08)."""

    nom: str
    etat: EtatAgent = EtatAgent.DEMARRAGE
    pid: int | None = None
    demarre_le: str | None = None
    dernier_battement: str | None = None
    redemarrages: int = 0
    derniere_erreur: str | None = None
    motif_suspension: str | None = None
    prochaine_relance_s: float | None = None
    config_agent: str | None = None
    _battement_mono: float = field(default=0.0, repr=False)

    def vers_dict(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "etat": self.etat.value,
            "pid": self.pid,
            "demarre_le": self.demarre_le,
            "dernier_battement": self.dernier_battement,
            "redemarrages": self.redemarrages,
            "derniere_erreur": self.derniere_erreur,
            "motif_suspension": self.motif_suspension,
            "prochaine_relance_s": self.prochaine_relance_s,
            "config": self.config_agent,
        }


@dataclass
class EtatSuperviseur:
    """Ce que le superviseur publie : son état et celui de chaque agent."""

    pid: int
    demarre_le: str = field(default_factory=_horodatage)
    agents: dict[str, SuiviAgent] = field(default_factory=dict)
    config_erreur: str | None = None
    config_rechargee_le: str | None = None
    redemarrage_requis: bool = False
    arret: bool = False

    def vers_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "demarre_le": self.demarre_le,
            "mis_a_jour_le": _horodatage(),
            "arret": self.arret,
            "config": {
                "erreur": self.config_erreur,
                "rechargee_le": self.config_rechargee_le,
                "redemarrage_requis": self.redemarrage_requis,
            },
            "agents": {nom: suivi.vers_dict() for nom, suivi in sorted(self.agents.items())},
        }


def _signature(fichiers: Sequence[Path]) -> tuple[Any, ...]:
    """Empreinte des fichiers surveillés ; un dossier compte pour tous ses fichiers."""
    resultat: list[Any] = []
    for f in fichiers:
        try:
            if f.is_dir():
                resultat.append(
                    tuple(
                        (e.name, e.stat().st_mtime_ns, e.stat().st_size)
                        for e in sorted(f.iterdir())
                        if e.is_file()
                    )
                )
                continue
            st = f.stat()
        except OSError:
            resultat.append(None)
        else:
            resultat.append((st.st_mtime_ns, st.st_size))
    return tuple(resultat)


class Superviseur:
    """Pilote un processus par agent jusqu'à l'arrêt demandé."""

    def __init__(
        self,
        agents: Sequence[str],
        lanceur: LanceurAgent,
        config: ConfigSuperviseur | None = None,
        *,
        pid: int = 0,
        fichiers_a_chaud: Sequence[Path] = (),
        valider_config: Callable[[], object] | None = None,
        fichiers_redemarrage: Sequence[Path] = (),
        publier: Callable[[Mapping[str, Any]], None] | None = None,
        horloge: Callable[[], float] = time.monotonic,
        periode_verification_s: float = PERIODE_VERIFICATION_S,
        agents_voulus: Callable[[], tuple[Sequence[str], Mapping[str, str]]] | None = None,
    ) -> None:
        self.config = config or ConfigSuperviseur()
        self.etat = EtatSuperviseur(pid=pid, agents={n: SuiviAgent(n) for n in agents})
        self._lanceur = lanceur
        self._fichiers_a_chaud = tuple(fichiers_a_chaud)
        self._valider_config = valider_config
        self._fichiers_redemarrage = tuple(fichiers_redemarrage)
        self._publier = publier
        self._horloge = horloge
        self._periode = periode_verification_s
        self._processus: dict[str, ProcessusAgent] = {}
        self._arret = asyncio.Event()
        self._agents_voulus = agents_voulus
        #: Arrêt d'un seul agent (suspendu ou supprimé) et sa tâche de pilotage.
        self._arrets: dict[str, asyncio.Event] = {}
        self._taches: dict[str, asyncio.Task[None]] = {}

    # --- Pilotage ------------------------------------------------------------------------

    def arreter(self) -> None:
        """Demande l'arrêt propre (signal du système, interface)."""
        self._arret.set()

    async def commander(self, agent: str, type_: TypeMessage, **champs: Any) -> bool:
        """Transmet une commande (suspendre, reprendre, message…) à un agent vivant."""
        processus = self._processus.get(agent)
        if processus is None:
            return False
        await processus.envoyer(type_, **champs)
        return True

    def etats_agents(self) -> dict[str, dict[str, Any]]:
        """État publié de chaque agent (centre de contrôle, commande /statut)."""
        return {nom: suivi.vers_dict() for nom, suivi in self.etat.agents.items()}

    async def executer(self) -> None:
        signaler("superviseur.demarrage", agents=sorted(self.etat.agents))
        if self._agents_voulus is not None:
            await self.reconcilier()
        else:
            for nom in self.etat.agents:
                self._lancer_pilotage(nom)
        self.publier()
        surveillance = asyncio.create_task(self._surveiller_config(), name="estran-config")
        try:
            await self._arret.wait()
        finally:
            self.etat.arret = True
            self.publier()
            await asyncio.gather(*self._taches.values(), return_exceptions=True)
            surveillance.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await surveillance
            signaler("superviseur.arret")
            self.publier()

    def _lancer_pilotage(self, nom: str) -> None:
        self.etat.agents.setdefault(nom, SuiviAgent(nom))
        self._arrets[nom] = asyncio.Event()
        self._taches[nom] = asyncio.create_task(self._piloter(nom), name=f"estran-agent-{nom}")

    async def reconcilier(self) -> None:
        """Lance les agents voulus qui ne tournent pas, arrête les autres (EF-AGT-05)."""
        if self._agents_voulus is None or self._arret.is_set():
            return
        try:
            voulus, suspendus = self._agents_voulus()
        except Exception as exc:  # disque illisible : on garde l'existant
            signaler("superviseur.agents", statut=StatutEvenement.ERREUR, erreur=str(exc))
            return
        change = False
        for nom in voulus:
            tache = self._taches.get(nom)
            if tache is None or tache.done():
                journal.info("[%s] lancé.", nom)
                self._lancer_pilotage(nom)
                change = True
        a_arreter = [n for n in self._taches if n not in voulus]
        if a_arreter:
            await asyncio.gather(*(self._arreter_agent(nom, suspendus) for nom in a_arreter))
            change = True
        for nom, motif in suspendus.items():
            suivi = self.etat.agents.setdefault(nom, SuiviAgent(nom))
            if suivi.etat is not EtatAgent.SUSPENDU or suivi.motif_suspension != motif:
                suivi.etat, suivi.pid, suivi.motif_suspension = EtatAgent.SUSPENDU, None, motif
                change = True
        for nom in [n for n in self.etat.agents if n not in voulus and n not in suspendus]:
            del self.etat.agents[nom]
            change = True
        if change:
            signaler("superviseur.agents", agents=sorted(voulus), suspendus=sorted(suspendus))
            self.publier()

    async def _arreter_agent(self, nom: str, suspendus: Mapping[str, str]) -> None:
        self._arrets[nom].set()
        tache = self._taches.pop(nom)
        with contextlib.suppress(Exception):
            await tache
        self._arrets.pop(nom, None)
        if nom in suspendus:
            journal.info("[%s] suspendu : %s", nom, suspendus[nom])
        else:
            journal.info("[%s] retiré.", nom)

    def _arret_agent(self, nom: str) -> bool:
        return self._arret.is_set() or (nom in self._arrets and self._arrets[nom].is_set())

    async def _attendre_arret(self, nom: str) -> None:
        propre = self._arrets.get(nom)
        if propre is None:
            await self._arret.wait()
            return
        attentes = {asyncio.ensure_future(self._arret.wait()), asyncio.ensure_future(propre.wait())}
        try:
            await asyncio.wait(attentes, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for attente in attentes:
                attente.cancel()

    async def _piloter(self, nom: str) -> None:
        suivi = self.etat.agents[nom]
        politique = PolitiqueRedemarrage(
            self.config.redemarrage_initial_s,
            self.config.redemarrage_max_s,
            self.config.stabilite_s,
        )
        while not self._arret_agent(nom):
            debut = self._horloge()
            motif = await self._une_vie(suivi)
            if self._arret_agent(nom):
                break
            duree = self._horloge() - debut
            delai = politique.delai(duree)
            suivi.etat = EtatAgent.REDEMARRAGE
            suivi.pid = None
            suivi.redemarrages += 1
            suivi.derniere_erreur = motif
            suivi.prochaine_relance_s = delai
            journal.warning("[%s] %s Relance dans %.0f s.", nom, motif, delai)
            signaler(
                "superviseur.crash_agent",
                statut=StatutEvenement.ERREUR,
                agent=nom,
                motif=motif,
                relance_dans_s=delai,
            )
            self.publier()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._attendre_arret(nom), delai)
            suivi.prochaine_relance_s = None
        suivi.etat = EtatAgent.ARRETE
        suivi.pid = None
        self.publier()

    async def _une_vie(self, suivi: SuiviAgent) -> str:
        """Lance l'agent et le suit jusqu'à sa mort ou l'arrêt ; rend le motif de la fin."""
        try:
            processus = await self._lanceur.lancer(suivi.nom)
        except Exception as exc:
            return f"Lancement impossible : {exc}"
        self._processus[suivi.nom] = processus
        suivi.etat = EtatAgent.DEMARRAGE
        suivi.pid = processus.pid
        suivi.demarre_le = _horodatage()
        suivi.motif_suspension = None
        suivi._battement_mono = self._horloge()
        self.publier()
        lecture = asyncio.create_task(self._lire(suivi, processus))
        fin = asyncio.create_task(processus.attendre())
        arret = asyncio.create_task(self._attendre_arret(suivi.nom))
        motif = ""
        try:
            while True:
                await asyncio.wait(
                    {fin, arret}, timeout=self._periode, return_when=asyncio.FIRST_COMPLETED
                )
                if fin.done():
                    motif = f"Processus terminé (code {fin.result()})."
                    break
                if arret.done():
                    await self._arreter(suivi, processus, fin)
                    break
                silence = self._horloge() - suivi._battement_mono
                if silence > self.config.battement_max_s:
                    motif = f"Aucun battement depuis {silence:.0f} s : agent figé, terminé."
                    processus.tuer()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(fin), MARGE_ARRET_S)
                    break
        finally:
            arret.cancel()
            if not fin.done():
                processus.tuer()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(fin, MARGE_ARRET_S)
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(lecture, MARGE_ARRET_S)
            if not lecture.done():
                lecture.cancel()
            self._processus.pop(suivi.nom, None)
        return motif

    async def _arreter(
        self, suivi: SuiviAgent, processus: ProcessusAgent, fin: asyncio.Task[int]
    ) -> None:
        suivi.etat = EtatAgent.ARRET
        self.publier()
        await processus.envoyer(TypeMessage.ARRETER, delai_s=self.config.delai_arret_s)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(fin), self.config.delai_arret_s + MARGE_ARRET_S)
        if not fin.done():
            journal.warning("[%s] arrêt hors délai : processus terminé de force.", suivi.nom)
            signaler("superviseur.arret_force", statut=StatutEvenement.ERREUR, agent=suivi.nom)
            processus.tuer()

    async def _lire(self, suivi: SuiviAgent, processus: ProcessusAgent) -> None:
        async for message in processus.messages():
            self.recevoir(suivi, message)

    def recevoir(self, suivi: SuiviAgent, message: Mapping[str, Any]) -> None:
        """Traite un message d'agent (public pour les tests)."""
        type_ = message.get("type")
        if type_ == TypeMessage.EVENEMENT:
            with contextlib.suppress(Exception):
                bus().emettre(Evenement.model_validate(message.get("evenement")))
            return
        suivi._battement_mono = self._horloge()
        suivi.dernier_battement = _horodatage()
        if type_ == TypeMessage.BATTEMENT:
            etat = message.get("etat")
            if etat in set(EtatAgent) and suivi.etat is not EtatAgent.ARRET:
                ancien = suivi.etat
                suivi.etat = EtatAgent(etat)
                if suivi.etat is not EtatAgent.SUSPENDU:
                    suivi.motif_suspension = None
                if ancien is not suivi.etat:
                    self.publier()
        elif type_ == TypeMessage.SUSPENDU:
            journal.warning("[%s] suspendu : %s", suivi.nom, message.get("motif"))
            suivi.etat = EtatAgent.SUSPENDU
            suivi.motif_suspension = str(message.get("motif") or "")
            self.publier()
        elif type_ == TypeMessage.CONFIG:
            statut = message.get("statut")
            suivi.config_agent = str(statut)
            if statut == "refusee":
                journal.error("[%s] configuration refusée : %s", suivi.nom, message.get("erreur"))
                suivi.derniere_erreur = f"Configuration refusée : {message.get('erreur')}"
            self.publier()

    # --- Configuration relue à chaud (ET-CFG-02) -----------------------------------------

    async def _surveiller_config(self) -> None:
        a_chaud = _signature(self._fichiers_a_chaud)
        froid = _signature(self._fichiers_redemarrage)
        while True:
            await asyncio.sleep(self.config.surveillance_config_s)
            nouvelle = _signature(self._fichiers_a_chaud)
            if nouvelle != a_chaud:
                a_chaud = nouvelle
                await self.recharger()
            # Agents créés, suspendus, repris ou supprimés (EF-AGT-05).
            await self.reconcilier()
            nouvelle = _signature(self._fichiers_redemarrage)
            if nouvelle != froid:
                froid = nouvelle
                self.etat.redemarrage_requis = True
                journal.warning("estran.yaml modifié : redémarrer le superviseur pour l'appliquer.")
                signaler("superviseur.redemarrage_requis")
                self.publier()

    async def recharger(self) -> bool:
        """Valide la configuration à chaud puis demande aux agents de l'appliquer."""
        if self._valider_config is not None:
            try:
                self._valider_config()
            except Exception as exc:
                journal.error("Configuration refusée, l'ancienne reste active : %s", exc)
                self.etat.config_erreur = str(exc)
                signaler("superviseur.config", statut=StatutEvenement.ERREUR, erreur=str(exc))
                self.publier()
                return False
        self.etat.config_erreur = None
        self.etat.config_rechargee_le = _horodatage()
        for nom, processus in list(self._processus.items()):
            self.etat.agents[nom].config_agent = "demandee"
            await processus.envoyer(TypeMessage.RECHARGER)
        journal.info("Configuration validée, appliquée par les agents à leur prochaine boucle.")
        signaler("superviseur.config")
        self.publier()
        return True

    # --- Publication ---------------------------------------------------------------------

    def publier(self) -> None:
        if self._publier is None:
            return
        try:
            self._publier(self.etat.vers_dict())
        except Exception as exc:  # un disque plein ne doit pas arrêter la supervision
            signaler("superviseur.publication", statut=StatutEvenement.ERREUR, erreur=str(exc))

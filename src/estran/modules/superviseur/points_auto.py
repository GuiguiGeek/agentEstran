"""Points de sauvegarde automatiques du superviseur (EF-SAV-02, ET-CFG-03 ; recette 1.10).

La recette du lot 1 a constaté que ni le superviseur ni les agents ne créaient de point de
sauvegarde : seule la migration en passait un. Ce module, branché comme puits sur le bus du
superviseur (qui reçoit les événements de tous ses agents), crée un commit du dépôt d'état :

- à la fin de chaque carte (événement ``boucle.recu`` d'un agent), avec l'agent et la carte ;
- après chaque configuration rechargée avec succès (``superviseur.config``), ce qui
  historise et rend réversible toute modification de configuration (EF-MOD-08, ET-CFG-03) ;
- périodiquement, toutes les ``sauvegardes.intervalle_minutes`` (60 par défaut, donc au
  moins chaque jour), s'il n'y a pas eu d'autre point entre-temps.

``sauvegardes.automatiques: false`` coupe tout. Les demandes arrivées pendant qu'un point se
crée sont regroupées en un seul point suivant. Un échec est journalisé et signalé, jamais
propagé : la supervision des agents passe avant la sauvegarde. ``recevoir`` ne fait que poser
une demande (ET-OBS-02 : un puits ne bloque jamais).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from estran.core.config import ConfigSauvegardes
from estran.core.evenements import signaler
from estran.interfaces.types import Evenement, StatutEvenement
from estran.persistance.sauvegarde import PointsSauvegarde, ResultatPoint

journal = logging.getLogger("estran.superviseur")

#: Statuts de boucle qui concluent une carte (une boucle suspendue reprendra plus tard).
FINS_DE_CARTE = frozenset({"terminee", "echouee", "interrompue", "abandonnee"})


@dataclass(frozen=True)
class Demande:
    nom: str
    declencheur: str
    agent: str | None = None
    carte: str | None = None


class PointsAutomatiques:
    """Puits d'événements qui déclenche les points de sauvegarde automatiques."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(
        self,
        fabrique: Callable[[], PointsSauvegarde],
        config: ConfigSauvegardes,
        *,
        horloge: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fabrique = fabrique
        self.config = config
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._demande: Demande | None = None
        self._reveil: asyncio.Event | None = None
        self._boucle: asyncio.AbstractEventLoop | None = None
        self._dernier = horloge()
        self.crees: list[ResultatPoint] = []
        self.echecs = 0

    # --- Puits ----------------------------------------------------------------------------

    def recevoir(self, evenement: Evenement) -> None:
        if not self.config.automatiques:
            return
        attributs = evenement.attributs
        if evenement.nom == "boucle.recu":
            if attributs.get("statut_boucle") not in FINS_DE_CARTE:
                return
            agent, carte = attributs.get("agent"), attributs.get("carte")
            self.demander(Demande("fin de carte", "fin_de_carte", agent, carte))
        elif evenement.nom == "superviseur.config" and evenement.statut is StatutEvenement.OK:
            self.demander(Demande("configuration", "configuration"))

    async def vider(self) -> None:
        return None

    def demander(self, demande: Demande) -> None:
        """Pose une demande ; la plus récente l'emporte si un point est déjà en attente."""
        with self._verrou:
            self._demande = demande
        if self._boucle is not None and self._reveil is not None:
            with contextlib.suppress(RuntimeError):  # boucle déjà fermée à l'arrêt
                self._boucle.call_soon_threadsafe(self._reveil.set)

    # --- Exécution ------------------------------------------------------------------------

    async def executer(self, arret: asyncio.Event) -> None:
        """Tourne jusqu'à ``arret`` ; crée les points demandés et les points périodiques."""
        self._boucle = asyncio.get_running_loop()
        self._reveil = asyncio.Event()
        while not arret.is_set():
            attente = self._avant_periodique()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._attendre(arret), timeout=attente)
            if arret.is_set():
                break
            await self.traiter()

    async def _attendre(self, arret: asyncio.Event) -> None:
        assert self._reveil is not None
        attente_arret = asyncio.ensure_future(arret.wait())
        attente_reveil = asyncio.ensure_future(self._reveil.wait())
        try:
            await asyncio.wait({attente_arret, attente_reveil}, return_when="FIRST_COMPLETED")
        finally:
            attente_arret.cancel()
            attente_reveil.cancel()

    def _avant_periodique(self) -> float:
        reste = self.config.intervalle_minutes * 60 - (self._horloge() - self._dernier)
        return max(1.0, reste)

    async def traiter(self) -> ResultatPoint | None:
        """Crée le point demandé, ou le point périodique s'il est dû ; ``None`` sinon."""
        if self._reveil is not None:
            self._reveil.clear()
        with self._verrou:
            demande, self._demande = self._demande, None
        du = self._horloge() - self._dernier >= self.config.intervalle_minutes * 60
        if demande is None and self.config.automatiques and du:
            demande = Demande("periodique", "periodique")
        if demande is None:
            return None
        return await asyncio.to_thread(self._creer, demande)

    def _creer(self, demande: Demande) -> ResultatPoint | None:
        try:
            resultat = self._fabrique().creer(
                demande.nom, type="auto", declencheur=demande.declencheur,
                agent=demande.agent, carte=demande.carte,
            )  # fmt: skip
        except Exception as exc:
            self.echecs += 1
            journal.error("Point de sauvegarde automatique non créé : %s", exc)
            signaler("sauvegarde.automatique", statut=StatutEvenement.ERREUR,
                     declencheur=demande.declencheur, erreur=str(exc))  # fmt: skip
            return None
        finally:
            self._dernier = self._horloge()
        self.crees.append(resultat)
        signaler(
            "sauvegarde.automatique",
            declencheur=demande.declencheur,
            etiquette=resultat.etiquette,
            pause_ms=round(resultat.duree_pause_ms, 1),
        )
        return resultat


__all__ = ["FINS_DE_CARTE", "Demande", "PointsAutomatiques"]

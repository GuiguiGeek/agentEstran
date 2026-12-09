"""Envoi automatique du dépôt d'état vers son distant (EF-VER-07, ADR 0041).

Toutes les minutes, le superviseur relit les réglages du distant (une liaison faite depuis
l'interface prend effet sans redémarrage) et envoie si la fréquence choisie le demande et
qu'un nouveau point existe. Un échec est journalisé et signalé, jamais bloquant ; l'envoi
suivant reprend où le précédent s'est arrêté (objets LFS déjà envoyés retenus).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from pathlib import Path

from estran.core.config import ConfigDepotEtat
from estran.core.evenements import signaler
from estran.interfaces.systeme import Coffre
from estran.interfaces.types import StatutEvenement
from estran.persistance.sauvegarde.depot_git import DepotGit, ErreurDepot
from estran.persistance.sauvegarde.distant import BilanEnvoi, EtatSynchro
from estran.persistance.sauvegarde.reglages_distant import (
    ReglagesDistant,
    envoi_du,
    synchronisation,
)

journal = logging.getLogger("estran.superviseur")

PERIODE_S = 60.0


class SynchronisationAutomatique:
    def __init__(
        self,
        racine: Path,
        depot: Path,
        config: ConfigDepotEtat,
        coffre: Coffre | Callable[[], Coffre],
        *,
        periode_s: float = PERIODE_S,
    ) -> None:
        self.racine = racine
        self.depot = depot
        self.config = config
        self._coffre = coffre
        self.periode_s = periode_s
        self.envois: list[BilanEnvoi] = []
        self.echecs = 0

    @property
    def coffre(self) -> Coffre:
        return self._coffre() if callable(self._coffre) else self._coffre

    def _tete(self) -> str | None:
        try:
            depot = DepotGit.ouvrir(self.depot)
        except ErreurDepot:
            return None
        try:
            return depot.tete()
        finally:
            depot.fermer()

    def traiter(self) -> BilanEnvoi | None:
        """Envoie si c'est dû ; ``None`` sinon. Appelé dans un fil, jamais dans la boucle."""
        reglages = ReglagesDistant.charger(self.racine, self.config)
        if not reglages.url or not (self.depot / ".git").is_dir():
            return None
        if not envoi_du(reglages, EtatSynchro.charger(self.depot / ".git"), self._tete()):
            return None
        try:
            synchro = synchronisation(self.racine, self.depot, self.config, self.coffre)
            if synchro is None:
                return None
            bilan = synchro.pousser()
        except Exception as exc:
            self.echecs += 1
            journal.error("Envoi du dépôt d'état impossible : %s", exc)
            signaler("depot.synchronisation", statut=StatutEvenement.ERREUR, erreur=str(exc))
            return None
        self.envois.append(bilan)
        journal.info(
            "Dépôt d'état envoyé : %s référence(s), %s objet(s) LFS.",
            bilan.references,
            bilan.objets_lfs,
        )
        signaler(
            "depot.synchronisation",
            references=bilan.references,
            objets_lfs=bilan.objets_lfs,
            chiffre=bilan.chiffre,
        )
        return bilan

    async def executer(self, arret: asyncio.Event) -> None:
        while not arret.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(arret.wait(), self.periode_s)
            if not arret.is_set():
                await asyncio.to_thread(self.traiter)

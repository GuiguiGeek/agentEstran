"""Files des ressources partagées sur ``commun.db`` (EF-AGT-04, ADR 0040).

Chaque usage d'une ressource partagée (embedding local, modèle local, CPU) prend un jeton
dans la table ``jeton_ressource`` : il attend, est accordé dans la limite de la capacité de
la ressource selon la règle de :func:`estran.core.ressources.choisir` (quota, priorité,
ancienneté), puis est rendu. Les transactions sont courtes (``BEGIN IMMEDIATE``) et les
processus qui attendent repassent toutes les ``attente_s`` secondes.

Un processus qui meurt cesse de renouveler ses jetons : au-delà du bail de la ressource, ils
sont écartés et la file avance (pas de verrou orphelin). Les jetons finis restent une heure,
le temps de compter l'usage de chaque agent face à son quota.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from sqlalchemy import Engine, delete, event, select
from sqlalchemy.orm import Session, sessionmaker

from estran.core.evenements import signaler
from estran.core.multi_agents import ConfigAgents
from estran.core.ressources import Demande, choisir
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.commun import JetonRessource
from estran.persistance.schema.socle import maintenant

__all__ = ["EtatRessource", "FileRessourcesSQLite"]

R = TypeVar("R")
ATTENTE = "attente"
ACCORDE = "accorde"
FINI = "fini"
#: Fenêtre du quota.
HEURE = timedelta(hours=1)


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_transaction(connexion: Any) -> None:
    mode = "IMMEDIATE" if connexion.info.get("immediat") else "DEFERRED"
    connexion.exec_driver_sql(f"BEGIN {mode}")


@dataclass(frozen=True)
class EtatRessource:
    """Ce qu'affiche ``estran agents ressources``."""

    ressource: str
    capacite: int
    accordes: list[str]
    en_attente: list[str]
    usage_s: dict[str, float]


class FileRessourcesSQLite:
    """Files d'attente des ressources partagées de la machine."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {}

    def __init__(
        self,
        chemin: Path,
        config: Callable[[], ConfigAgents],
        *,
        attente_s: float = 0.2,
        horloge: Callable[[], datetime] = maintenant,
    ) -> None:
        self._config = config
        self._attente_s = attente_s
        self._horloge = horloge
        self._moteur: Engine = creer_moteur(chemin)
        event.listen(self._moteur, "connect", _pilotage_manuel)
        event.listen(self._moteur, "begin", _debut_transaction)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)

    def fermer(self) -> None:
        self._moteur.dispose()

    @contextmanager
    def _transaction(self, *, ecriture: bool = True) -> Iterator[Session]:
        with self._moteur.connect() as connexion:
            connexion.info["immediat"] = ecriture
            try:
                with self._sessions(bind=connexion) as session, session.begin():
                    yield session
            finally:
                connexion.info["immediat"] = False

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        def faire() -> R:
            with self._transaction(ecriture=True) as session:
                return operation(session, *args)

        return await asyncio.to_thread(faire)

    async def _executer_lecture(self, operation: Callable[..., R], *args: Any) -> R:
        def faire() -> R:
            with self._transaction(ecriture=False) as session:
                return operation(session, *args)

        return await asyncio.to_thread(faire)

    # --- Usage ----------------------------------------------------------------------------

    @asynccontextmanager
    async def utiliser(self, ressource: str, agent: str) -> AsyncIterator[None]:
        """Attend son tour pour ``ressource``, la tient pendant le bloc, puis la rend.

        Une ressource absente de la configuration n'a pas de file : le bloc s'exécute tout
        de suite."""
        config = self._config()
        reglage = config.ressources.get(ressource)
        if reglage is None:
            yield
            return
        priorite = config.profil(agent).priorite
        jeton = await self._executer(self._demander, ressource, agent, priorite)
        renouveler: asyncio.Task[None] | None = None
        debut = self._horloge()
        try:
            while not await self._executer(self._tenter, jeton, ressource):
                await asyncio.sleep(self._attente_s)
            attente_s = (self._horloge() - debut).total_seconds()
            signaler("ressources.accord", ressource=ressource, agent=agent, attente_s=attente_s)
            renouveler = asyncio.create_task(self._renouveler(jeton, reglage.bail_s / 3))
            yield
        finally:
            if renouveler is not None:
                renouveler.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await renouveler
            # Rendu même si la tâche est annulée : sinon la file attendrait la fin du bail.
            await asyncio.shield(self._executer(self._finir, jeton))

    async def _renouveler(self, jeton: str, periode_s: float) -> None:
        while True:
            await asyncio.sleep(periode_s)
            with contextlib.suppress(Exception):
                await self._executer(self._voir, jeton)

    async def etats(self) -> list[EtatRessource]:
        return await self._executer_lecture(self._etats)

    # --- Transactions ---------------------------------------------------------------------

    def _demander(self, session: Session, ressource: str, agent: str, priorite: int) -> str:
        maintenant_ = self._horloge()
        jeton = JetonRessource(
            ressource=ressource, agent=agent, priorite=priorite, etat=ATTENTE,
            vu_le=maintenant_, cree_le=maintenant_,
        )  # fmt: skip
        session.add(jeton)
        session.flush()
        return jeton.id

    def _voir(self, session: Session, jeton: str) -> None:
        ligne = session.get(JetonRessource, jeton)
        if ligne is not None and ligne.etat != FINI:
            ligne.vu_le = self._horloge()

    def _nettoyer(self, session: Session, ressource: str, bail: timedelta) -> None:
        maintenant_ = self._horloge()
        perimes = session.scalars(
            select(JetonRessource).where(
                JetonRessource.ressource == ressource,
                JetonRessource.etat != FINI,
                JetonRessource.vu_le < maintenant_ - bail,
            )
        )
        for ligne in perimes:
            if ligne.etat == ACCORDE and ligne.accorde_le is not None:
                ligne.duree_s = max(0.0, (ligne.vu_le - ligne.accorde_le).total_seconds())
            ligne.etat, ligne.fin_le = FINI, maintenant_
            signaler("ressources.perime", ressource=ressource, agent=ligne.agent)
        session.execute(
            delete(JetonRessource).where(
                JetonRessource.etat == FINI, JetonRessource.fin_le < maintenant_ - HEURE
            )
        )

    def _usages(self, session: Session, ressource: str) -> dict[str, float]:
        maintenant_ = self._horloge()
        usage: dict[str, float] = defaultdict(float)
        lignes = session.scalars(
            select(JetonRessource).where(
                JetonRessource.ressource == ressource,
                (JetonRessource.etat == ACCORDE)
                | ((JetonRessource.etat == FINI) & (JetonRessource.fin_le >= maintenant_ - HEURE)),
            )
        )
        for ligne in lignes:
            if ligne.etat == ACCORDE and ligne.accorde_le is not None:
                usage[ligne.agent] += max(0.0, (maintenant_ - ligne.accorde_le).total_seconds())
            else:
                usage[ligne.agent] += ligne.duree_s
        return dict(usage)

    def _tenter(self, session: Session, jeton: str, ressource: str) -> bool:
        config = self._config()
        reglage = config.ressources.get(ressource)
        ligne = session.get(JetonRessource, jeton)
        if ligne is None or ligne.etat == FINI:
            raise RuntimeError(f"Jeton de ressource perdu : {jeton}.")
        maintenant_ = self._horloge()
        ligne.vu_le = maintenant_
        if ligne.etat == ACCORDE or reglage is None:
            return True
        self._nettoyer(session, ressource, timedelta(seconds=reglage.bail_s))
        accordes = session.scalars(
            select(JetonRessource.id).where(
                JetonRessource.ressource == ressource, JetonRessource.etat == ACCORDE
            )
        ).all()
        if len(accordes) >= reglage.capacite:
            return False
        attente = [
            Demande(j.id, j.agent, j.priorite, j.cree_le)
            for j in session.scalars(
                select(JetonRessource).where(
                    JetonRessource.ressource == ressource, JetonRessource.etat == ATTENTE
                )
            )
        ]
        quotas: dict[str, float | None] = {}
        for d in attente:
            quota = config.profil(d.agent).quotas.get(ressource)
            quotas[d.agent] = float(quota) if quota is not None else None
        choisie = choisir(attente, self._usages(session, ressource), quotas)
        if choisie is None or choisie.id != jeton:
            return False
        ligne.etat, ligne.accorde_le = ACCORDE, maintenant_
        return True

    def _finir(self, session: Session, jeton: str) -> None:
        ligne = session.get(JetonRessource, jeton)
        if ligne is None or ligne.etat == FINI:
            return
        maintenant_ = self._horloge()
        if ligne.etat == ACCORDE and ligne.accorde_le is not None:
            ligne.duree_s = max(0.0, (maintenant_ - ligne.accorde_le).total_seconds())
        ligne.etat, ligne.fin_le = FINI, maintenant_

    def _etats(self, session: Session) -> list[EtatRessource]:
        config = self._config()
        resultat = []
        for nom, reglage in sorted(config.ressources.items()):
            lignes = list(
                session.scalars(
                    select(JetonRessource)
                    .where(JetonRessource.ressource == nom, JetonRessource.etat != FINI)
                    .order_by(JetonRessource.cree_le)
                )
            )
            resultat.append(
                EtatRessource(
                    nom,
                    reglage.capacite,
                    [j.agent for j in lignes if j.etat == ACCORDE],
                    [j.agent for j in lignes if j.etat == ATTENTE],
                    self._usages(session, nom),
                )
            )
        return resultat

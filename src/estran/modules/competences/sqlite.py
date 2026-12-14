"""Magasin de compétences sur SQLite : implémentation par défaut du contrat ``Competences``.

Une ligne par version dans ``commun.db``. Enregistrer un nom existant crée la version
suivante et marque la précédente « remplacée » (EF-CMPT-04) ; un contenu identique à la
version active ne crée rien. Les transactions commencent par ``BEGIN IMMEDIATE`` : deux
agents qui publient en même temps ne peuvent pas prendre le même numéro de version.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import Competence, StatutCompetence
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.commun import Competence as Ligne
from estran.persistance.schema.socle import maintenant

__all__ = ["CompetencesSQLite"]

R = TypeVar("R")
S = StatutCompetence


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_transaction(connexion: Any) -> None:
    mode = "IMMEDIATE" if connexion.info.get("immediat") else "DEFERRED"
    connexion.exec_driver_sql(f"BEGIN {mode}")


def _modele(ligne: Ligne) -> Competence:
    return Competence(
        id=ligne.id,
        nom=ligne.nom,
        version=ligne.version,
        description=ligne.description,
        contenu=ligne.contenu,
        agent=ligne.agent,
        partagee=ligne.partagee,
        statut=S(ligne.statut),
        remplacee_par=ligne.remplacee_par,
        origine=ligne.origine,
        sources=dict(ligne.sources),
        cree_le=ligne.cree_le,
        modifie_le=ligne.modifie_le,
    )


class CompetencesSQLite:
    """Compétences de toute l'installation, dans ``commun.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Competences": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        self._moteur: Engine = creer_moteur(chemin)
        event.listen(self._moteur, "connect", _pilotage_manuel)
        event.listen(self._moteur, "begin", _debut_transaction)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)
        self._horloge = horloge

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

    def _dans_transaction(
        self, operation: Callable[..., R], *args: Any, ecriture: bool = True
    ) -> R:
        with self._transaction(ecriture=ecriture) as session:
            return operation(session, *args)

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args, ecriture=True)

    async def _executer_lecture(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args, ecriture=False)

    # --- Contrat ---------------------------------------------------------------------------

    async def enregistrer(self, competence: Competence) -> Competence:
        return await self._executer(self._enregistrer, competence)

    async def lire(self, nom: str, version: int | None = None) -> Competence | None:
        return await self._executer_lecture(self._lire, nom, version)

    async def lister(
        self,
        agent: str | None = None,
        statuts: Sequence[StatutCompetence] | None = (StatutCompetence.ACTIVE,),
        avec_partagees: bool = True,
    ) -> list[Competence]:
        return await self._executer_lecture(self._lister, agent, statuts, avec_partagees)

    async def historique(self, nom: str) -> list[Competence]:
        return await self._executer_lecture(self._historique, nom)

    async def modifier(self, nom: str, changements: dict[str, Any]) -> Competence:
        return await self._executer(self._modifier, nom, changements)

    # --- Opérations -----------------------------------------------------------------------

    @staticmethod
    def _versions(session: Session, nom: str) -> list[Ligne]:
        return list(session.scalars(select(Ligne).where(Ligne.nom == nom).order_by(Ligne.version)))

    @staticmethod
    def _courante(versions: Sequence[Ligne]) -> Ligne | None:
        actives = [v for v in versions if v.statut == S.ACTIVE.value]
        if actives:
            return actives[-1]
        return versions[-1] if versions else None

    def _enregistrer(self, session: Session, c: Competence) -> Competence:
        versions = self._versions(session, c.nom)
        courante = self._courante(versions)
        agent, partagee = c.agent, c.partagee
        if courante is not None:
            if c.agent is not None and courante.agent not in (None, c.agent):
                raise ErreurPermanente(
                    f"La compétence « {c.nom} » appartient à l'agent {courante.agent}."
                )
            if c.agent is None:
                agent = courante.agent  # le propriétaire modifie sans changer d'auteur
            partagee = partagee or courante.partagee
            if courante.statut == S.ACTIVE.value and courante.contenu == c.contenu:
                return _modele(courante)
        ligne = Ligne(
            nom=c.nom,
            version=(versions[-1].version + 1) if versions else 1,
            description=c.description,
            contenu=c.contenu,
            agent=agent,
            partagee=partagee,
            statut=S.ACTIVE.value,
            origine=c.origine,
            sources=dict(c.sources),
            cree_le=self._horloge(),
            modifie_le=self._horloge(),
        )
        session.add(ligne)
        session.flush()
        for ancienne in versions:
            if ancienne.statut == S.ACTIVE.value:
                ancienne.statut = S.REMPLACEE.value
                ancienne.remplacee_par = ligne.id
                ancienne.modifie_le = self._horloge()
        return _modele(ligne)

    def _lire(self, session: Session, nom: str, version: int | None) -> Competence | None:
        versions = self._versions(session, nom)
        if version is not None:
            trouvee = next((v for v in versions if v.version == version), None)
        else:
            trouvee = self._courante(versions)
        return _modele(trouvee) if trouvee is not None else None

    def _lister(
        self,
        session: Session,
        agent: str | None,
        statuts: Sequence[StatutCompetence] | None,
        avec_partagees: bool,
    ) -> list[Competence]:
        requete = select(Ligne).order_by(Ligne.nom, Ligne.version)
        if statuts is not None:
            requete = requete.where(Ligne.statut.in_([s.value for s in statuts]))
        lignes = list(session.scalars(requete))
        if agent is not None:
            lignes = [
                x for x in lignes
                if x.agent in (None, agent) or (avec_partagees and x.partagee)
            ]  # fmt: skip
        return [_modele(x) for x in lignes]

    def _historique(self, session: Session, nom: str) -> list[Competence]:
        return [_modele(x) for x in self._versions(session, nom)]

    def _modifier(self, session: Session, nom: str, changements: dict[str, Any]) -> Competence:
        inconnus = set(changements) - {"statut", "partagee"}
        if inconnus:
            raise ErreurPermanente(f"Champs non modifiables : {', '.join(sorted(inconnus))}.")
        ligne = self._courante(self._versions(session, nom))
        if ligne is None:
            raise ErreurPermanente(f"Compétence introuvable : {nom}")
        if "statut" in changements:
            statut = S(changements["statut"])
            if statut is S.REMPLACEE:
                raise ErreurPermanente("Une version n'est remplacée que par une nouvelle.")
            ligne.statut = statut.value
        if "partagee" in changements:
            ligne.partagee = bool(changements["partagee"])
        ligne.modifie_le = self._horloge()
        return _modele(ligne)

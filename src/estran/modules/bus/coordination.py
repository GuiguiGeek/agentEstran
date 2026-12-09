"""Registre de coordination sur ``commun.db`` : délégations et kanban partagé (ADR 0028).

Une seule ligne par délégation, partagée par le demandeur et le destinataire : chacun la
fait avancer par mise à jour conditionnelle sur son état, ce qui rend chaque étape
idempotente (une requête relue deux fois ne crée qu'une carte, une réponse relue deux fois
qu'une carte de suite).

Le kanban partagé (EF-COO-01, ET-BUS-07) : une carte se prend par mise à jour
conditionnelle sur sa ``revision`` ; le bail se renouvelle tant que la copie locale n'est
pas finie ; un bail expiré rend la carte aux autres agents.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import Engine, event, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from estran.core.multi_agents import normaliser_mot
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import (
    CartePartagee,
    Delegation,
    EtatCartePartagee,
    EtatDelegation,
)
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.commun import CartePartagee as LigneCartePartagee
from estran.persistance.schema.commun import Consommation as LigneConsommation
from estran.persistance.schema.commun import Delegation as LigneDelegation
from estran.persistance.schema.socle import maintenant

__all__ = ["RegistreCoordinationSQLite"]

R = TypeVar("R")

_NON_FINALES = (EtatDelegation.ENVOYEE.value, EtatDelegation.ACCEPTEE.value)


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_immediat(connexion: Any) -> None:
    connexion.exec_driver_sql("BEGIN IMMEDIATE")


def _delegation(ligne: LigneDelegation) -> Delegation:
    return Delegation(
        requete=ligne.requete, demandeur=ligne.demandeur, destinataire=ligne.destinataire,
        projet=ligne.projet, carte_demandeur=ligne.carte_demandeur,
        carte_destinataire=ligne.carte_destinataire, titre=ligne.titre,
        profondeur=ligne.profondeur, chaine=list(ligne.chaine or []),
        etat=EtatDelegation(ligne.etat), echeance=ligne.echeance, resultat=ligne.resultat,
        cout=ligne.cout, reponse=ligne.reponse, carte_suite=ligne.carte_suite,
        cree_le=ligne.cree_le,
    )  # fmt: skip


def _carte(ligne: LigneCartePartagee) -> CartePartagee:
    return CartePartagee(
        id=ligne.id, projet=ligne.projet, titre=ligne.titre, description=ligne.description,
        priorite=ligne.priorite, criteres=list(ligne.criteres or []),
        competences=list(ligne.competences or []), auteur=ligne.auteur,
        etat=EtatCartePartagee(ligne.etat), preneur=ligne.preneur,
        bail_echeance=ligne.bail_echeance, carte_locale=ligne.carte_locale,
        resultat=ligne.resultat, cout=ligne.cout, revision=ligne.revision,
        cree_le=ligne.cree_le,
    )  # fmt: skip


class RegistreCoordinationSQLite:
    """Délégations et cartes partagées de l'installation."""

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        self._horloge = horloge
        self._moteur: Engine = creer_moteur(chemin)
        event.listen(self._moteur, "connect", _pilotage_manuel)
        event.listen(self._moteur, "begin", _debut_immediat)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)

    def fermer(self) -> None:
        self._moteur.dispose()

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    def _dans_transaction(self, operation: Callable[..., R], *args: Any) -> R:
        with self._transaction() as session:
            return operation(session, *args)

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args)

    # --- Délégations ----------------------------------------------------------------------

    async def enregistrer(self, delegation: Delegation) -> Delegation:
        """Crée la délégation, ou rend celle qui existe déjà pour cette requête."""
        try:
            return await self._executer(self._enregistrer, delegation)
        except IntegrityError:  # créée entre-temps par l'autre côté
            existante = await self.lire(delegation.requete)
            assert existante is not None
            return existante

    async def lire(self, requete: str) -> Delegation | None:
        return await self._executer(self._lire, requete)

    async def accepter(self, requete: str, carte: str) -> Delegation:
        return await self._executer(
            self._avancer, requete, (EtatDelegation.ENVOYEE.value,),
            {"etat": EtatDelegation.ACCEPTEE.value, "carte_destinataire": carte},
        )  # fmt: skip

    async def conclure(
        self, requete: str, etat: EtatDelegation, resultat: str, cout: float,
        reponse: str | None = None,
    ) -> Delegation:  # fmt: skip
        """Fixe l'issue ; sans effet si la délégation est déjà conclue."""
        if not etat.finale:
            raise ValueError("Une conclusion doit être un état final.")
        return await self._executer(
            self._avancer, requete, _NON_FINALES,
            {"etat": etat.value, "resultat": resultat, "cout": cout, "reponse": reponse},
        )  # fmt: skip

    async def noter_suite(self, requete: str, carte_suite: str) -> Delegation:
        return await self._executer(self._noter_suite, requete, carte_suite)

    async def par_carte_destinataire(self, carte: str) -> Delegation | None:
        return await self._executer(self._par_carte_destinataire, carte)

    async def de_la_carte(self, demandeur: str, carte: str) -> list[Delegation]:
        """Délégations envoyées depuis ``carte`` ou dont ``carte`` reçoit la réponse."""
        return await self._executer(self._de_la_carte, demandeur, carte)

    async def en_cours_pour(self, destinataire: str) -> list[Delegation]:
        """Délégations acceptées par ``destinataire`` et pas encore conclues."""
        return await self._executer(self._en_cours_pour, destinataire)

    async def a_suivre(self, demandeur: str) -> list[Delegation]:
        """Délégations du demandeur conclues sans carte de suite, ou échues."""
        return await self._executer(self._a_suivre, demandeur)

    async def lister(self, *, agent: str | None = None, limite: int = 100) -> list[Delegation]:
        return await self._executer(self._lister, agent, limite)

    async def cout_carte(self, carte: str) -> float:
        """Coût de tous les appels de modèles faits pour une carte (EF-COO-05)."""
        return await self._executer(self._cout_carte, carte)

    def _enregistrer(self, session: Session, d: Delegation) -> Delegation:
        ligne = LigneDelegation(
            requete=d.requete, demandeur=d.demandeur, destinataire=d.destinataire,
            projet=d.projet, carte_demandeur=d.carte_demandeur,
            carte_destinataire=d.carte_destinataire, titre=d.titre, profondeur=d.profondeur,
            chaine=list(d.chaine), etat=d.etat.value, echeance=d.echeance,
        )  # fmt: skip
        session.add(ligne)
        session.flush()
        return _delegation(ligne)

    @staticmethod
    def _ligne(session: Session, requete: str) -> LigneDelegation:
        ligne = session.scalar(select(LigneDelegation).where(LigneDelegation.requete == requete))
        if ligne is None:
            raise ErreurPermanente(f"Délégation inconnue : {requete}.")
        return ligne

    def _lire(self, session: Session, requete: str) -> Delegation | None:
        ligne = session.scalar(select(LigneDelegation).where(LigneDelegation.requete == requete))
        return _delegation(ligne) if ligne is not None else None

    def _avancer(
        self, session: Session, requete: str, depuis: Sequence[str], valeurs: dict[str, Any]
    ) -> Delegation:
        session.execute(
            update(LigneDelegation)
            .where(LigneDelegation.requete == requete, LigneDelegation.etat.in_(depuis))
            .values(**valeurs, modifie_le=self._horloge())
        )
        ligne = self._ligne(session, requete)
        session.refresh(ligne)
        return _delegation(ligne)

    def _noter_suite(self, session: Session, requete: str, carte_suite: str) -> Delegation:
        session.execute(
            update(LigneDelegation)
            .where(LigneDelegation.requete == requete, LigneDelegation.carte_suite.is_(None))
            .values(carte_suite=carte_suite, modifie_le=self._horloge())
        )
        ligne = self._ligne(session, requete)
        session.refresh(ligne)
        return _delegation(ligne)

    def _par_carte_destinataire(self, session: Session, carte: str) -> Delegation | None:
        ligne = session.scalar(
            select(LigneDelegation).where(LigneDelegation.carte_destinataire == carte)
        )
        return _delegation(ligne) if ligne is not None else None

    def _de_la_carte(self, session: Session, demandeur: str, carte: str) -> list[Delegation]:
        lignes = session.scalars(
            select(LigneDelegation)
            .where(
                LigneDelegation.demandeur == demandeur,
                or_(LigneDelegation.carte_demandeur == carte, LigneDelegation.carte_suite == carte),
            )
            .order_by(LigneDelegation.cree_le)
        )
        return [_delegation(ligne) for ligne in lignes]

    def _en_cours_pour(self, session: Session, destinataire: str) -> list[Delegation]:
        lignes = session.scalars(
            select(LigneDelegation).where(
                LigneDelegation.destinataire == destinataire,
                LigneDelegation.etat == EtatDelegation.ACCEPTEE.value,
            )
        )
        return [_delegation(ligne) for ligne in lignes]

    def _a_suivre(self, session: Session, demandeur: str) -> list[Delegation]:
        a = self._horloge()
        lignes = session.scalars(
            select(LigneDelegation)
            .where(
                LigneDelegation.demandeur == demandeur,
                LigneDelegation.carte_suite.is_(None),
                or_(
                    LigneDelegation.etat.not_in(_NON_FINALES),
                    LigneDelegation.echeance < a,
                ),
            )
            .order_by(LigneDelegation.cree_le)
        )
        return [_delegation(ligne) for ligne in lignes]

    def _lister(self, session: Session, agent: str | None, limite: int) -> list[Delegation]:
        requete = select(LigneDelegation)
        if agent is not None:
            requete = requete.where(
                or_(LigneDelegation.demandeur == agent, LigneDelegation.destinataire == agent)
            )
        lignes = list(
            session.scalars(requete.order_by(LigneDelegation.cree_le.desc()).limit(limite))
        )
        return [_delegation(ligne) for ligne in reversed(lignes)]

    @staticmethod
    def _cout_carte(session: Session, carte: str) -> float:
        total = session.scalar(
            select(func.coalesce(func.sum(LigneConsommation.cout), 0.0)).where(
                LigneConsommation.carte == carte
            )
        )
        return float(total or 0.0)

    # --- Kanban partagé -------------------------------------------------------------------

    async def publier_carte(self, carte: CartePartagee) -> CartePartagee:
        return await self._executer(self._publier_carte, carte)

    async def lire_carte(self, id_carte: str) -> CartePartagee | None:
        return await self._executer(self._lire_carte, id_carte)

    async def cartes(
        self, etat: EtatCartePartagee | None = None, limite: int = 100
    ) -> list[CartePartagee]:
        return await self._executer(self._cartes, etat, limite)

    async def prendre_carte(
        self, agent: str, bail_s: int, competences: Sequence[str] = ()
    ) -> CartePartagee | None:
        """Prend la carte ouverte (ou au bail expiré) la plus prioritaire que les
        compétences de l'agent couvrent ; ``None`` s'il n'y en a pas."""
        return await self._executer(self._prendre_carte, agent, bail_s, list(competences))

    async def lier_carte(self, id_carte: str, agent: str, carte_locale: str) -> bool:
        return await self._executer(
            self._mettre_a_jour_prise, id_carte, agent, {"carte_locale": carte_locale}
        )

    async def renouveler_carte(self, id_carte: str, agent: str, bail_s: int) -> bool:
        """Faux si l'agent ne tient plus la carte (bail expiré et repris)."""
        echeance = self._horloge() + timedelta(seconds=bail_s)
        return await self._executer(
            self._mettre_a_jour_prise, id_carte, agent, {"bail_echeance": echeance}
        )

    async def conclure_carte(
        self, id_carte: str, agent: str, etat: EtatCartePartagee, resultat: str, cout: float
    ) -> bool:
        return await self._executer(
            self._mettre_a_jour_prise, id_carte, agent,
            {"etat": etat.value, "resultat": resultat, "cout": cout, "bail_echeance": None},
        )  # fmt: skip

    async def annuler_carte(self, id_carte: str) -> bool:
        """Retire une carte pas encore terminée (propriétaire ou auteur)."""
        return await self._executer(self._annuler_carte, id_carte)

    async def prises_par(self, agent: str) -> list[CartePartagee]:
        return await self._executer(self._prises_par, agent)

    def _publier_carte(self, session: Session, carte: CartePartagee) -> CartePartagee:
        ligne = LigneCartePartagee(
            projet=carte.projet, titre=carte.titre, description=carte.description,
            priorite=carte.priorite, criteres=list(carte.criteres),
            competences=[normaliser_mot(c) for c in carte.competences if normaliser_mot(c)],
            auteur=carte.auteur, etat=EtatCartePartagee.OUVERTE.value,
        )  # fmt: skip
        session.add(ligne)
        session.flush()
        return _carte(ligne)

    def _lire_carte(self, session: Session, id_carte: str) -> CartePartagee | None:
        ligne = session.get(LigneCartePartagee, id_carte)
        return _carte(ligne) if ligne is not None else None

    def _cartes(
        self, session: Session, etat: EtatCartePartagee | None, limite: int
    ) -> list[CartePartagee]:
        requete = select(LigneCartePartagee)
        if etat is not None:
            requete = requete.where(LigneCartePartagee.etat == etat.value)
        requete = requete.order_by(LigneCartePartagee.priorite, LigneCartePartagee.cree_le)
        return [_carte(ligne) for ligne in session.scalars(requete.limit(limite))]

    def _prendre_carte(
        self, session: Session, agent: str, bail_s: int, competences: list[str]
    ) -> CartePartagee | None:
        a = self._horloge()
        miennes = {normaliser_mot(c) for c in competences}
        candidates = session.scalars(
            select(LigneCartePartagee)
            .where(
                or_(
                    LigneCartePartagee.etat == EtatCartePartagee.OUVERTE.value,
                    (LigneCartePartagee.etat == EtatCartePartagee.PRISE.value)
                    & (LigneCartePartagee.bail_echeance < a),
                )
            )
            .order_by(LigneCartePartagee.priorite, LigneCartePartagee.cree_le)
        )
        for ligne in candidates:
            if ligne.competences and not set(ligne.competences) <= miennes:
                continue
            prise = session.execute(
                update(LigneCartePartagee)
                .where(
                    LigneCartePartagee.id == ligne.id,
                    LigneCartePartagee.revision == ligne.revision,
                )
                .values(
                    etat=EtatCartePartagee.PRISE.value,
                    preneur=agent,
                    bail_echeance=a + timedelta(seconds=bail_s),
                    carte_locale=None,
                    revision=ligne.revision + 1,
                    modifie_le=a,
                )
            )
            if getattr(prise, "rowcount", 0):
                session.refresh(ligne)
                return _carte(ligne)
        return None

    def _mettre_a_jour_prise(
        self, session: Session, id_carte: str, agent: str, valeurs: dict[str, Any]
    ) -> bool:
        resultat = session.execute(
            update(LigneCartePartagee)
            .where(
                LigneCartePartagee.id == id_carte,
                LigneCartePartagee.preneur == agent,
                LigneCartePartagee.etat == EtatCartePartagee.PRISE.value,
            )
            .values(**valeurs, revision=LigneCartePartagee.revision + 1, modifie_le=self._horloge())
        )
        return bool(getattr(resultat, "rowcount", 0))

    def _annuler_carte(self, session: Session, id_carte: str) -> bool:
        resultat = session.execute(
            update(LigneCartePartagee)
            .where(
                LigneCartePartagee.id == id_carte,
                LigneCartePartagee.etat.in_(
                    (EtatCartePartagee.OUVERTE.value, EtatCartePartagee.PRISE.value)
                ),
            )
            .values(
                etat=EtatCartePartagee.ANNULEE.value,
                bail_echeance=None,
                revision=LigneCartePartagee.revision + 1,
                modifie_le=self._horloge(),
            )
        )
        return bool(getattr(resultat, "rowcount", 0))

    def _prises_par(self, session: Session, agent: str) -> list[CartePartagee]:
        lignes = session.scalars(
            select(LigneCartePartagee).where(
                LigneCartePartagee.preneur == agent,
                LigneCartePartagee.etat == EtatCartePartagee.PRISE.value,
            )
        )
        return [_carte(ligne) for ligne in lignes]

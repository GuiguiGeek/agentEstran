"""Implémentation SQLite du registre de la planification (voir le paquet)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from estran.interfaces.types import (
    Declenchement,
    EntreePlanification,
    EtatDeclencheur,
    StatutEntree,
)
from estran.modules.controle.sqlite import _BaseSQLite
from estran.persistance.schema.commun import Declenchement as LigneDeclenchement
from estran.persistance.schema.commun import EntreePlanification as LigneEntree
from estran.persistance.schema.commun import EtatDeclencheur as LigneEtat
from estran.persistance.schema.socle import maintenant

__all__ = ["RegistrePlanificationSQLite"]


def _json(valeur: Any) -> Any:
    return json.loads(json.dumps(valeur, ensure_ascii=False, default=str))


def _entree(ligne: LigneEntree) -> EntreePlanification:
    return EntreePlanification(
        id=ligne.id, declencheur=ligne.declencheur, source=ligne.source,
        donnees=dict(ligne.donnees or {}), statut=StatutEntree(ligne.statut),
        motif=ligne.motif, carte=ligne.carte, recu_le=ligne.recu_le,
        traite_le=ligne.traite_le,
    )  # fmt: skip


def _declenchement(ligne: LigneDeclenchement) -> Declenchement:
    return Declenchement(
        id=ligne.id, declencheur=ligne.declencheur, cle=ligne.cle, agent=ligne.agent,
        source=ligne.source, carte=ligne.carte, cree_le=ligne.cree_le,
    )  # fmt: skip


class RegistrePlanificationSQLite(_BaseSQLite):
    """File d'entrée, réservations et état des déclencheurs, dans ``commun.db`` (migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"RegistrePlanification": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge)

    # --- API du contrat -------------------------------------------------------------------

    async def deposer(self, entree: EntreePlanification) -> EntreePlanification:
        return await self._executer(self._deposer, entree)

    async def entrees_en_attente(self, limite: int = 100) -> list[EntreePlanification]:
        return await self._executer(self._en_attente, limite)

    async def clore_entree(
        self, id_entree: str, statut: StatutEntree, *, motif: str | None = None,
        carte: str | None = None,
    ) -> None:  # fmt: skip
        await self._executer(self._clore, id_entree, statut, motif, carte)

    async def lire_etat(self, nom: str) -> EtatDeclencheur | None:
        return await self._executer(self._lire_etat, nom)

    async def ecrire_etat(self, etat: EtatDeclencheur) -> None:
        await self._executer(self._ecrire_etat, etat)

    async def reserver(self, declencheur: str, cle: str, agent: str, source: str) -> Declenchement:
        return await self._executer(self._reserver, declencheur, cle, agent, source)

    async def confirmer(self, id_declenchement: str, carte: str) -> None:
        await self._executer(self._confirmer, id_declenchement, carte)

    async def declenchements(
        self, declencheur: str, *, depuis: datetime | None = None, limite: int = 100
    ) -> list[Declenchement]:
        return await self._executer(self._declenchements, declencheur, depuis, limite)

    # --- Opérations -----------------------------------------------------------------------

    def _deposer(self, session: Session, entree: EntreePlanification) -> EntreePlanification:
        ligne = LigneEntree(
            declencheur=entree.declencheur, source=entree.source,
            donnees=_json(entree.donnees), statut=StatutEntree.ATTENTE.value,
            recu_le=entree.recu_le or self._horloge(),
        )  # fmt: skip
        session.add(ligne)
        session.flush()
        return _entree(ligne)

    def _en_attente(self, session: Session, limite: int) -> list[EntreePlanification]:
        lignes = session.scalars(
            select(LigneEntree)
            .where(LigneEntree.statut == StatutEntree.ATTENTE.value)
            .order_by(LigneEntree.recu_le, LigneEntree.id)
            .limit(limite)
        )
        return [_entree(ligne) for ligne in lignes]

    def _clore(self, session: Session, id_entree: str, statut: StatutEntree,
               motif: str | None, carte: str | None) -> None:  # fmt: skip
        ligne = session.get(LigneEntree, id_entree)
        if ligne is None:
            return
        ligne.statut = statut.value
        ligne.motif = motif
        ligne.carte = carte
        ligne.traite_le = self._horloge()

    def _lire_etat(self, session: Session, nom: str) -> EtatDeclencheur | None:
        ligne = session.scalars(select(LigneEtat).where(LigneEtat.nom == nom)).first()
        if ligne is None:
            return None
        return EtatDeclencheur(
            nom=ligne.nom, empreinte=ligne.empreinte, prochaine=ligne.prochaine,
            derniere=ligne.derniere, nb_declenchements=ligne.nb_declenchements,
            nb_ignores=ligne.nb_ignores, instantane=dict(ligne.instantane or {}),
        )  # fmt: skip

    def _ecrire_etat(self, session: Session, etat: EtatDeclencheur) -> None:
        ligne = session.scalars(select(LigneEtat).where(LigneEtat.nom == etat.nom)).first()
        if ligne is None:
            ligne = LigneEtat(nom=etat.nom)
            session.add(ligne)
        ligne.empreinte = etat.empreinte
        ligne.prochaine = etat.prochaine
        ligne.derniere = etat.derniere
        ligne.nb_declenchements = etat.nb_declenchements
        ligne.nb_ignores = etat.nb_ignores
        ligne.instantane = _json(etat.instantane)

    def _reserver(self, session: Session, declencheur: str, cle: str, agent: str,
                  source: str) -> Declenchement:  # fmt: skip
        existante = session.scalars(
            select(LigneDeclenchement).where(
                LigneDeclenchement.declencheur == declencheur, LigneDeclenchement.cle == cle
            )
        ).first()
        if existante is not None:
            return _declenchement(existante)
        ligne = LigneDeclenchement(
            declencheur=declencheur, cle=cle, agent=agent, source=source,
            cree_le=self._horloge(),
        )  # fmt: skip
        session.add(ligne)
        session.flush()
        return _declenchement(ligne)

    def _confirmer(self, session: Session, id_declenchement: str, carte: str) -> None:
        ligne = session.get(LigneDeclenchement, id_declenchement)
        if ligne is not None:
            ligne.carte = carte

    def _declenchements(self, session: Session, declencheur: str, depuis: datetime | None,
                        limite: int) -> list[Declenchement]:  # fmt: skip
        requete = select(LigneDeclenchement).where(LigneDeclenchement.declencheur == declencheur)
        if depuis is not None:
            requete = requete.where(LigneDeclenchement.cree_le >= depuis)
        requete = requete.order_by(LigneDeclenchement.cree_le.desc(), LigneDeclenchement.id.desc())
        return [_declenchement(ligne) for ligne in session.scalars(requete.limit(limite))]

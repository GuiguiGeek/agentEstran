"""Journal de curation sur SQLite : implémentation par défaut du contrat ``JournalCuration``.

Trois registres dans l'``agent.db`` de l'agent :

- la **file de validation** humaine (EF-MEM-05, EF-CUR-03) : propositions en conflit, peu
  sûres, ou compétences proposées ;
- les **deltas différés** (EF-CUR-06) : une curation ratée garde son delta pour plus tard ;
- la **trace des écritures** du curateur (EF-CUR-05), pour les annuler une à une.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import (
    DemandeValidation,
    EcritureCuration,
    ElementCuration,
    StatutValidation,
)
from estran.modules.memoire._base import MagasinSQL
from estran.persistance.schema.agent import DeltaCuration
from estran.persistance.schema.agent import DemandeValidation as LigneDemande
from estran.persistance.schema.agent import EcritureCuration as LigneEcriture
from estran.persistance.schema.socle import maintenant

__all__ = ["JournalCurationSQLite"]


def _demande(ligne: LigneDemande) -> DemandeValidation:
    return DemandeValidation(
        id=ligne.id,
        projet=ligne.projet,
        motif=ligne.motif,
        element=ElementCuration.model_validate(ligne.element),
        concernees=list(ligne.concernees),
        souvenir=ligne.souvenir_id,
        boucle=ligne.boucle_id,
        statut=StatutValidation(ligne.statut),
        reponse=ligne.reponse,
        cree_le=ligne.cree_le,
        conclue_le=ligne.conclue_le,
    )


def _ecriture(ligne: LigneEcriture) -> EcritureCuration:
    return EcritureCuration(
        id=ligne.id,
        boucle=ligne.boucle_id,
        cible=ligne.cible,
        id_cible=ligne.id_cible,
        operation=ligne.operation,
        annulee=ligne.annulee,
        cree_le=ligne.cree_le,
    )


class JournalCurationSQLite(MagasinSQL):
    """File de validation, deltas différés et trace du curateur d'un agent."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"JournalCuration": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge=horloge)

    # --- File de validation ---------------------------------------------------------------

    async def soumettre(self, demande: DemandeValidation) -> DemandeValidation:
        return await self._executer(self._soumettre, demande)

    async def lire_demande(self, id_demande: str) -> DemandeValidation | None:
        return await self._executer(self._lire_demande, id_demande)

    async def demandes(
        self, statut: StatutValidation | None = StatutValidation.EN_ATTENTE, limite: int = 200
    ) -> list[DemandeValidation]:
        return await self._executer(self._demandes, statut, limite)

    async def conclure(
        self, id_demande: str, statut: StatutValidation, reponse: str | None = None
    ) -> DemandeValidation:
        return await self._executer(self._conclure, id_demande, statut, reponse)

    # --- Deltas différés ------------------------------------------------------------------

    async def differer(self, delta: dict[str, Any], erreur: str) -> str:
        return await self._executer(self._differer, delta, erreur)

    async def deltas_differes(self, limite: int = 20) -> list[tuple[str, dict[str, Any]]]:
        return await self._executer(self._deltas, limite)

    async def retirer_delta(self, id_delta: str) -> None:
        await self._executer(self._retirer_delta, id_delta)

    # --- Trace ----------------------------------------------------------------------------

    async def tracer(self, ecriture: EcritureCuration) -> EcritureCuration:
        return await self._executer(self._tracer, ecriture)

    async def ecritures(
        self, boucle: str | None = None, limite: int = 200
    ) -> list[EcritureCuration]:
        return await self._executer(self._ecritures, boucle, limite)

    async def marquer_annulee(self, id_ecriture: str) -> EcritureCuration:
        return await self._executer(self._marquer_annulee, id_ecriture)

    # --- Opérations -----------------------------------------------------------------------

    @staticmethod
    def _soumettre(session: Session, d: DemandeValidation) -> DemandeValidation:
        ligne = LigneDemande(
            projet=d.projet,
            motif=d.motif,
            element=d.element.model_dump(mode="json"),
            concernees=list(d.concernees),
            souvenir_id=d.souvenir,
            boucle_id=d.boucle,
            statut=d.statut.value,
            reponse=d.reponse,
        )
        session.add(ligne)
        session.flush()
        return _demande(ligne)

    @staticmethod
    def _lire_demande(session: Session, id_demande: str) -> DemandeValidation | None:
        ligne = session.get(LigneDemande, id_demande)
        return None if ligne is None else _demande(ligne)

    @staticmethod
    def _demandes(
        session: Session, statut: StatutValidation | None, limite: int
    ) -> list[DemandeValidation]:
        requete = select(LigneDemande)
        if statut is not None:
            requete = requete.where(LigneDemande.statut == statut.value)
        return [
            _demande(x) for x in session.scalars(requete.order_by(LigneDemande.id).limit(limite))
        ]

    def _conclure(
        self, session: Session, id_demande: str, statut: StatutValidation, reponse: str | None
    ) -> DemandeValidation:
        ligne = session.get(LigneDemande, id_demande)
        if ligne is None:
            raise ErreurPermanente(f"Demande de validation introuvable : {id_demande}")
        if ligne.statut != StatutValidation.EN_ATTENTE.value:
            raise ErreurPermanente(f"Demande {id_demande} déjà conclue ({ligne.statut}).")
        if statut is StatutValidation.EN_ATTENTE:
            raise ErreurPermanente("Une demande se conclut par « acceptee » ou « rejetee ».")
        ligne.statut, ligne.reponse, ligne.conclue_le = statut.value, reponse, self._horloge()
        session.flush()
        return _demande(ligne)

    @staticmethod
    def _differer(session: Session, delta: dict[str, Any], erreur: str) -> str:
        boucle = delta.get("boucle")
        if boucle:
            for ligne in session.scalars(select(DeltaCuration)):
                if ligne.delta.get("boucle") == boucle:
                    ligne.essais += 1
                    ligne.erreur = erreur
                    return ligne.id
        ligne = DeltaCuration(delta=delta, erreur=erreur)
        session.add(ligne)
        session.flush()
        return ligne.id

    @staticmethod
    def _deltas(session: Session, limite: int) -> list[tuple[str, dict[str, Any]]]:
        requete = select(DeltaCuration).order_by(DeltaCuration.id).limit(limite)
        return [(x.id, dict(x.delta)) for x in session.scalars(requete)]

    @staticmethod
    def _retirer_delta(session: Session, id_delta: str) -> None:
        ligne = session.get(DeltaCuration, id_delta)
        if ligne is not None:
            session.delete(ligne)

    @staticmethod
    def _tracer(session: Session, e: EcritureCuration) -> EcritureCuration:
        ligne = LigneEcriture(
            boucle_id=e.boucle, cible=e.cible, id_cible=e.id_cible, operation=e.operation
        )
        session.add(ligne)
        session.flush()
        return _ecriture(ligne)

    @staticmethod
    def _ecritures(session: Session, boucle: str | None, limite: int) -> list[EcritureCuration]:
        requete = select(LigneEcriture)
        if boucle is not None:
            requete = requete.where(LigneEcriture.boucle_id == boucle)
        requete = requete.order_by(LigneEcriture.id.desc()).limit(limite)
        return [_ecriture(x) for x in session.scalars(requete)]

    @staticmethod
    def _marquer_annulee(session: Session, id_ecriture: str) -> EcritureCuration:
        ligne = session.get(LigneEcriture, id_ecriture)
        if ligne is None:
            raise ErreurPermanente(f"Écriture du curateur introuvable : {id_ecriture}")
        ligne.annulee = True
        session.flush()
        return _ecriture(ligne)

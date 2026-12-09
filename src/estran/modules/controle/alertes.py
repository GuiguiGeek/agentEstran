"""Registre des alertes du superviseur dans ``commun.db`` (EF-ALR-01 à 03, ADR 0035)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from estran.interfaces.types import Alerte, GraviteAlerte
from estran.modules.controle.sqlite import _BaseSQLite
from estran.persistance.schema.commun import Alerte as LigneAlerte
from estran.persistance.schema.socle import maintenant

__all__ = ["RegistreAlertesSQLite"]

#: Ordre d'affichage : les plus graves d'abord.
RANG_GRAVITE = {GraviteAlerte.CRITIQUE: 0, GraviteAlerte.AVERTISSEMENT: 1, GraviteAlerte.INFO: 2}


def _vers_modele(ligne: LigneAlerte) -> Alerte:
    return Alerte(
        id=ligne.id, regle=ligne.regle, cle=ligne.cle, gravite=GraviteAlerte(ligne.gravite),
        titre=ligne.titre, detail=ligne.detail, agent=ligne.agent,
        occurrences=ligne.occurrences, ouverte_le=ligne.cree_le, vue_le=ligne.vue_le,
        notifiee_le=ligne.notifiee_le, acquittee_le=ligne.acquittee_le,
        resolue_le=ligne.resolue_le,
    )  # fmt: skip


class RegistreAlertesSQLite(_BaseSQLite):
    """Alertes dans ``commun.db`` (déjà migrée) ; écrites par le seul superviseur, lues par
    l'interface."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"RegistreAlertes": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge)

    async def constater(self, alerte: Alerte, instant: datetime) -> tuple[Alerte, bool]:
        return await self._executer(self._constater, alerte, instant)

    async def resoudre(self, id_alerte: str, instant: datetime) -> Alerte:
        return await self._executer(self._modifier, id_alerte, "resolue_le", instant)

    async def acquitter(self, id_alerte: str, instant: datetime) -> Alerte:
        return await self._executer(self._modifier, id_alerte, "acquittee_le", instant)

    async def marquer_notifiee(self, id_alerte: str, instant: datetime) -> None:
        await self._executer(self._modifier, id_alerte, "notifiee_le", instant, True)

    async def actives(self) -> list[Alerte]:
        return await self._executer(self._actives)

    async def historique(self, *, limite: int = 100) -> list[Alerte]:
        return await self._executer(self._historique, limite)

    # --- Transactions ---------------------------------------------------------------------

    def _constater(self, session: Session, a: Alerte, instant: datetime) -> tuple[Alerte, bool]:
        ligne = session.scalars(
            select(LigneAlerte).where(
                LigneAlerte.regle == a.regle, LigneAlerte.cle == a.cle,
                LigneAlerte.resolue_le.is_(None),
            )
        ).first()  # fmt: skip
        nouvelle = ligne is None
        if ligne is None:
            ligne = LigneAlerte(
                regle=a.regle, cle=a.cle, gravite=a.gravite.value, titre=a.titre,
                detail=a.detail, agent=a.agent, occurrences=1, vue_le=instant, cree_le=instant,
            )  # fmt: skip
            session.add(ligne)
        else:
            ligne.occurrences += 1
            ligne.vue_le = instant
            ligne.titre, ligne.detail, ligne.gravite = a.titre, a.detail, a.gravite.value
        session.flush()
        return _vers_modele(ligne), nouvelle

    def _modifier(
        self, session: Session, id_alerte: str, champ: str, instant: datetime,
        remplacer: bool = False,
    ) -> Alerte:  # fmt: skip
        ligne = session.get(LigneAlerte, id_alerte)
        if ligne is None:
            raise KeyError(id_alerte)
        if remplacer or getattr(ligne, champ) is None:
            setattr(ligne, champ, instant)
        session.flush()
        return _vers_modele(ligne)

    def _actives(self, session: Session) -> list[Alerte]:
        rang = case(
            {g.value: r for g, r in RANG_GRAVITE.items()}, value=LigneAlerte.gravite, else_=3
        )
        lignes = session.scalars(
            select(LigneAlerte)
            .where(LigneAlerte.resolue_le.is_(None))
            .order_by(rang, LigneAlerte.cree_le.desc())
        )
        return [_vers_modele(x) for x in lignes]

    def _historique(self, session: Session, limite: int) -> list[Alerte]:
        lignes = session.scalars(
            select(LigneAlerte).order_by(LigneAlerte.cree_le.desc(), LigneAlerte.id.desc())
            .limit(max(1, min(limite, 1000)))
        )  # fmt: skip
        return [_vers_modele(x) for x in lignes]

"""Sessions de recherche proactive sur SQLite (étape 4.7, ADR 0033).

Implémentation par défaut du contrat ``SessionsProactives`` : table ``session_proactive`` de
l'``agent.db`` de l'agent (migration agent ``0005``). Le travail SQLite, bref, tourne dans un
fil à part pour ne pas bloquer la boucle d'événements.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import SessionProactive, StatutSessionProactive
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.agent import SessionProactive as LigneSession
from estran.persistance.schema.socle import maintenant

__all__ = ["CHAMPS_SESSION", "SessionsProactivesSQLite"]

#: Champs qu'une mise à jour peut changer.
CHAMPS_SESSION = frozenset(
    {"fin", "statut", "motif", "tours", "cout", "tokens", "carte_rapport", "propositions",
     "sources"}
)  # fmt: skip


class SessionsProactivesSQLite:
    """Sessions proactives d'un agent, dans son ``agent.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"SessionsProactives": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        self._moteur: Engine = creer_moteur(chemin)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)
        self._horloge = horloge

    def fermer(self) -> None:
        self._moteur.dispose()

    async def ouvrir(self, session: SessionProactive) -> SessionProactive:
        return await asyncio.to_thread(self._dans_transaction, self._ouvrir, session)

    async def mettre_a_jour(self, id_session: str, champs: dict[str, Any]) -> SessionProactive:
        return await asyncio.to_thread(
            self._dans_transaction, self._mettre_a_jour, id_session, champs
        )

    async def lire(self, id_session: str) -> SessionProactive | None:
        return await asyncio.to_thread(self._dans_transaction, self._lire, id_session)

    async def lister(
        self,
        *,
        statut: StatutSessionProactive | None = None,
        depuis: datetime | None = None,
        limite: int = 50,
    ) -> list[SessionProactive]:
        return await asyncio.to_thread(self._dans_transaction, self._lister, statut, depuis, limite)

    async def totaux(self, *, depuis: datetime, projet: str | None = None) -> tuple[float, int]:
        return await asyncio.to_thread(self._dans_transaction, self._totaux, depuis, projet)

    # --- Outils internes ------------------------------------------------------------------

    def _dans_transaction(self, operation: Callable[..., Any], *args: Any) -> Any:
        with self._sessions.begin() as session:
            return operation(session, *args)

    @staticmethod
    def _modele(ligne: LigneSession) -> SessionProactive:
        return SessionProactive(
            id=ligne.id, projet=ligne.projet, theme=ligne.theme, debut=ligne.debut,
            fin=ligne.fin, statut=StatutSessionProactive(ligne.statut), motif=ligne.motif,
            tours=ligne.tours, cout=ligne.cout, tokens=ligne.tokens,
            carte_rapport=ligne.carte_rapport, propositions=list(ligne.propositions or []),
            sources=list(ligne.sources or []),
        )  # fmt: skip

    def _ouvrir(self, session: Session, modele: SessionProactive) -> SessionProactive:
        ligne = LigneSession(
            projet=modele.projet,
            theme=modele.theme,
            debut=modele.debut or self._horloge(),
            statut=StatutSessionProactive.EN_COURS.value,
            motif="",
            tours=0,
            cout=0.0,
            tokens=0,
            propositions=[],
            sources=[],
        )
        if modele.id:
            ligne.id = modele.id
        session.add(ligne)
        session.flush()
        return self._modele(ligne)

    def _mettre_a_jour(
        self, session: Session, id_session: str, champs: dict[str, Any]
    ) -> SessionProactive:
        inconnus = set(champs) - CHAMPS_SESSION
        if inconnus:
            raise ErreurPermanente(f"Champs non modifiables : {', '.join(sorted(inconnus))}.")
        ligne = session.get(LigneSession, id_session)
        if ligne is None:
            raise ErreurPermanente(f"Session proactive introuvable : {id_session}")
        for nom, valeur in champs.items():
            if isinstance(valeur, StatutSessionProactive):
                valeur = valeur.value
            elif isinstance(valeur, list):
                valeur = list(valeur)
            setattr(ligne, nom, valeur)
        session.flush()
        return self._modele(ligne)

    def _lire(self, session: Session, id_session: str) -> SessionProactive | None:
        ligne = session.get(LigneSession, id_session)
        return None if ligne is None else self._modele(ligne)

    def _lister(
        self,
        session: Session,
        statut: StatutSessionProactive | None,
        depuis: datetime | None,
        limite: int,
    ) -> list[SessionProactive]:
        requete = select(LigneSession).order_by(LigneSession.debut.desc(), LigneSession.id.desc())
        if statut is not None:
            requete = requete.where(LigneSession.statut == statut.value)
        if depuis is not None:
            requete = requete.where(LigneSession.debut >= depuis)
        return [self._modele(ligne) for ligne in session.scalars(requete.limit(limite))]

    def _totaux(self, session: Session, depuis: datetime, projet: str | None) -> tuple[float, int]:
        requete = select(
            func.coalesce(func.sum(LigneSession.cout), 0.0),
            func.coalesce(func.sum(LigneSession.tokens), 0),
        ).where(LigneSession.debut >= depuis)
        if projet is not None:
            requete = requete.where(LigneSession.projet == projet)
        cout, tokens = session.execute(requete).one()
        return float(cout), int(tokens)

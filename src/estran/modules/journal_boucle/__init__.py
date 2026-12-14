"""Journal des boucles sur SQLite : implémentation par défaut du contrat ``JournalBoucle``.

Les lignes (boucle, tour, point de reprise, action) vivent dans ``agent.db`` ; le contenu
volumineux (contexte sérialisé, messages d'un tour, résultat d'outil, reçu) est déposé dans le
magasin d'objets et seule son empreinte est gardée en base (ET-DON-03). Chaque dépôt inscrit
l'objet dans la table ``objet``, que les clés étrangères exigent.

Le journal d'actions est à ajout seul dans son esprit (ET-BCL-01) : une action naît
« prévue » sous une clé d'idempotence unique, avance jusqu'à « faite » ou « échouée » et ne
bouge plus ensuite. Une seconde inscription avec la même clé renvoie l'action existante : c'est
ce qui empêche une reprise de refaire ce qui est déjà fait.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert as insert_sqlite
from sqlalchemy.orm import Session, sessionmaker

from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import (
    ActionJournal,
    PointReprise,
    Recu,
    StatutAction,
    StatutBoucle,
)
from estran.persistance.moteur import creer_moteur
from estran.persistance.objets import MagasinObjets
from estran.persistance.schema.agent import Action, Boucle, Objet, Tour
from estran.persistance.schema.agent import PointReprise as LignePoint
from estran.persistance.schema.socle import maintenant

__all__ = ["TRANSITIONS_ACTION", "JournalBoucleSQLite"]

S = StatutAction
R = TypeVar("R")

#: Avancées permises d'une action ; « faite » et « échouée » sont finales.
TRANSITIONS_ACTION: dict[StatutAction, frozenset[StatutAction]] = {
    S.PREVUE: frozenset({S.EN_COURS, S.ECHOUEE}),
    S.EN_COURS: frozenset({S.FAITE, S.ECHOUEE, S.INCONNUE}),
    # Après vérification : faite, échouée, ou pas faite donc relancée.
    S.INCONNUE: frozenset({S.EN_COURS, S.FAITE, S.ECHOUEE}),
    S.FAITE: frozenset(),
    S.ECHOUEE: frozenset(),
}


def _json(valeur: Any) -> bytes:
    """JSON canonique : clés triées, UTF-8 ; même contenu, même empreinte."""
    return json.dumps(
        valeur, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")


class JournalBoucleSQLite:
    """Journal des boucles d'un agent, dans son ``agent.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"JournalBoucle": "0.2.0"}

    def __init__(
        self, chemin: Path, objets: Path, *, horloge: Callable[[], datetime] = maintenant
    ) -> None:
        self._moteur: Engine = creer_moteur(chemin)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)
        self._magasin = MagasinObjets(objets)
        self._horloge = horloge

    def fermer(self) -> None:
        self._moteur.dispose()

    # --- API du contrat -------------------------------------------------------------------

    async def ouvrir_boucle(self, id_carte: str, niveau: str | None) -> str:
        return await self._executer(self._ouvrir_boucle, id_carte, niveau)

    async def boucle_ouverte(self, id_carte: str) -> str | None:
        return await self._executer(self._boucle_ouverte, id_carte)

    async def boucles_ouvertes(self) -> list[tuple[str, str]]:
        return await self._executer(self._boucles_ouvertes)

    async def ecrire_point(self, point: PointReprise) -> None:
        await self._executer(self._ecrire_point, point)

    async def dernier_point(self, id_boucle: str) -> PointReprise | None:
        return await self._executer(self._dernier_point, id_boucle)

    async def enregistrer_tour(
        self, id_boucle: str, rang: int, messages: list[dict[str, Any]],
        appels_outils: list[dict[str, Any]],
    ) -> None:  # fmt: skip
        await self._executer(self._enregistrer_tour, id_boucle, rang, messages, appels_outils)

    async def prevoir_action(
        self, id_boucle: str, outil: str, parametres: dict[str, Any], cle: str
    ) -> ActionJournal:
        return await self._executer(self._prevoir_action, id_boucle, outil, parametres, cle)

    async def marquer_action(
        self, id_action: str, statut: StatutAction, resultat: str | None = None
    ) -> ActionJournal:
        return await self._executer(self._marquer_action, id_action, statut, resultat)

    async def actions(
        self, id_boucle: str, statuts: Sequence[StatutAction] | None = None
    ) -> list[ActionJournal]:
        return await self._executer(self._actions, id_boucle, statuts)

    async def lire_resultat(self, id_action: str) -> str | None:
        return await self._executer(self._lire_resultat, id_action)

    async def declarer_inconnues(self, id_boucle: str) -> list[ActionJournal]:
        return await self._executer(self._declarer_inconnues, id_boucle)

    async def cloturer_boucle(self, id_boucle: str, statut: StatutBoucle, recu: Recu) -> None:
        await self._executer(self._cloturer_boucle, id_boucle, statut, recu)

    async def lire_recu(self, id_boucle: str) -> Recu | None:
        return await self._executer(self._lire_recu, id_boucle)

    # --- Outils internes ------------------------------------------------------------------

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args)

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    def _dans_transaction(self, operation: Callable[..., R], *args: Any) -> R:
        with self._transaction() as session:
            return operation(session, *args)

    def _deposer(self, session: Session, donnees: bytes, nature: str, media: str) -> str:
        """Range ``donnees`` dans le magasin et l'inscrit dans la table ``objet``."""
        e = self._magasin.deposer(donnees)
        session.execute(
            insert_sqlite(Objet)
            .values(empreinte=e, taille=len(donnees), nature=nature, type_media=media)
            .prefix_with("OR IGNORE")
        )
        return e

    def _lire_json(self, e: str | None) -> Any:
        return None if e is None else json.loads(self._magasin.lire(e))

    @staticmethod
    def _boucle(session: Session, id_boucle: str) -> Boucle:
        ligne = session.get(Boucle, id_boucle)
        if ligne is None:
            raise ErreurPermanente(f"Boucle introuvable : {id_boucle}")
        return ligne

    @staticmethod
    def _action(session: Session, id_action: str) -> Action:
        ligne = session.get(Action, id_action)
        if ligne is None:
            raise ErreurPermanente(f"Action introuvable : {id_action}")
        return ligne

    @staticmethod
    def _modele_action(ligne: Action) -> ActionJournal:
        return ActionJournal(
            id=ligne.id,
            boucle=ligne.boucle_id,
            outil=ligne.outil,
            parametres=dict(ligne.parametres_masques),
            cle_idempotence=ligne.cle_idempotence,
            statut=StatutAction(ligne.statut),
            resultat=ligne.resultat,
        )

    # --- Opérations -----------------------------------------------------------------------

    def _ouvrir_boucle(self, session: Session, id_carte: str, niveau: str | None) -> str:
        ligne = Boucle(carte_id=id_carte, debut=self._horloge(), niveau=niveau)
        session.add(ligne)
        session.flush()
        return ligne.id

    @staticmethod
    def _boucle_ouverte(session: Session, id_carte: str) -> str | None:
        return session.scalar(
            select(Boucle.id)
            .where(Boucle.carte_id == id_carte, Boucle.statut == StatutBoucle.EN_COURS.value)
            .order_by(Boucle.id.desc())
            .limit(1)
        )

    @staticmethod
    def _boucles_ouvertes(session: Session) -> list[tuple[str, str]]:
        lignes = session.execute(
            select(Boucle.id, Boucle.carte_id)
            .where(Boucle.statut == StatutBoucle.EN_COURS.value)
            .order_by(Boucle.id)
        )
        return [(b, c) for b, c in lignes]

    def _ecrire_point(self, session: Session, point: PointReprise) -> None:
        self._boucle(session, point.boucle)
        contexte = self._deposer(session, _json(point.contexte), "point_reprise",
                                 "application/json")  # fmt: skip
        session.add(
            LignePoint(
                boucle_id=point.boucle,
                etape=point.etape,
                contexte=contexte,
                actions_en_cours=list(point.actions_en_cours),
            )
        )

    def _dernier_point(self, session: Session, id_boucle: str) -> PointReprise | None:
        ligne = session.scalar(
            select(LignePoint)
            .where(LignePoint.boucle_id == id_boucle)
            .order_by(LignePoint.id.desc())
            .limit(1)
        )
        if ligne is None:
            return None
        return PointReprise(
            boucle=ligne.boucle_id,
            etape=ligne.etape,
            contexte=self._lire_json(ligne.contexte) or {},
            actions_en_cours=list(ligne.actions_en_cours),
            date=ligne.cree_le,
        )

    def _enregistrer_tour(
        self, session: Session, id_boucle: str, rang: int, messages: list[dict[str, Any]],
        appels_outils: list[dict[str, Any]],
    ) -> None:  # fmt: skip
        self._boucle(session, id_boucle)
        existe = session.scalar(
            select(Tour.id).where(Tour.boucle_id == id_boucle, Tour.rang == rang)
        )
        if existe is not None:
            return
        brut = self._deposer(session, _json(messages), "tour", "application/json")
        session.add(
            Tour(boucle_id=id_boucle, rang=rang, messages=brut, appels_outils=appels_outils)
        )

    def _prevoir_action(
        self, session: Session, id_boucle: str, outil: str, parametres: dict[str, Any], cle: str
    ) -> ActionJournal:
        connue = session.scalar(select(Action).where(Action.cle_idempotence == cle))
        if connue is not None:
            return self._modele_action(connue)
        self._boucle(session, id_boucle)
        ligne = Action(
            boucle_id=id_boucle,
            outil=outil,
            parametres_masques=parametres,
            cle_idempotence=cle,
            statut=S.PREVUE.value,
        )
        session.add(ligne)
        session.flush()
        return self._modele_action(ligne)

    def _marquer_action(
        self, session: Session, id_action: str, statut: StatutAction, resultat: str | None
    ) -> ActionJournal:
        ligne = self._action(session, id_action)
        actuel = StatutAction(ligne.statut)
        if statut is not actuel:
            if statut not in TRANSITIONS_ACTION[actuel]:
                raise ErreurPermanente(
                    f"Action {id_action} : « {actuel.value} » ne peut pas devenir "
                    f"« {statut.value} »."
                )
            ligne.statut = statut.value
        if resultat is not None:
            ligne.resultat = self._deposer(
                session, resultat.encode("utf-8"), "resultat_outil", "text/plain; charset=utf-8"
            )
        session.flush()
        return self._modele_action(ligne)

    def _actions(
        self, session: Session, id_boucle: str, statuts: Sequence[StatutAction] | None
    ) -> list[ActionJournal]:
        requete = select(Action).where(Action.boucle_id == id_boucle).order_by(Action.id)
        if statuts is not None:
            requete = requete.where(Action.statut.in_([s.value for s in statuts]))
        return [self._modele_action(a) for a in session.scalars(requete)]

    def _lire_resultat(self, session: Session, id_action: str) -> str | None:
        ligne = self._action(session, id_action)
        if ligne.resultat is None:
            return None
        return self._magasin.lire(ligne.resultat).decode("utf-8")

    def _declarer_inconnues(self, session: Session, id_boucle: str) -> list[ActionJournal]:
        lignes = session.scalars(
            select(Action)
            .where(Action.boucle_id == id_boucle, Action.statut == S.EN_COURS.value)
            .order_by(Action.id)
        ).all()
        for ligne in lignes:
            ligne.statut = S.INCONNUE.value
        session.flush()
        return [self._modele_action(a) for a in lignes]

    def _cloturer_boucle(
        self, session: Session, id_boucle: str, statut: StatutBoucle, recu: Recu
    ) -> None:
        if statut is StatutBoucle.EN_COURS:
            raise ErreurPermanente("Une boucle se clôt avec un statut final.")
        ligne = self._boucle(session, id_boucle)
        ligne.statut = statut.value
        ligne.fin = recu.fin
        ligne.niveau = recu.niveau
        ligne.modele = recu.modeles[-1] if recu.modeles else None
        ligne.cout = recu.cout
        ligne.tokens_entree = recu.tokens_entree
        ligne.tokens_sortie = recu.tokens_sortie
        ligne.motif = recu.motif or None
        ligne.recu = self._deposer(
            session, _json(recu.model_dump(mode="json")), "recu", "application/json"
        )

    def _lire_recu(self, session: Session, id_boucle: str) -> Recu | None:
        donnees = self._lire_json(self._boucle(session, id_boucle).recu)
        return None if donnees is None else Recu.model_validate(donnees)

"""Implémentations SQLite des registres du contrôle (voir le paquet)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from sqlalchemy import Engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from estran.interfaces.erreurs import ConflitConcurrent
from estran.interfaces.types import (
    CategorieAction,
    Consommation,
    DemandeApprobation,
    NatureDemande,
    ReponseApprobation,
)
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.commun import AlerteBudget, JournalControle
from estran.persistance.schema.commun import Consommation as LigneConsommation
from estran.persistance.schema.commun import DemandeApprobation as LigneDemande
from estran.persistance.schema.socle import maintenant

__all__ = ["RegistreApprobationsSQLite", "RegistreConsommationSQLite", "empreinte_ligne"]

R = TypeVar("R")

#: Empreinte qui précède la première ligne du journal.
ORIGINE = "0" * 64


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_transaction(connexion: Any) -> None:
    mode = "IMMEDIATE" if connexion.info.get("immediat") else "DEFERRED"
    connexion.exec_driver_sql(f"BEGIN {mode}")


class _BaseSQLite:
    def __init__(self, chemin: Path, horloge: Callable[[], datetime]) -> None:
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


def empreinte_ligne(precedente: str, rang: int, type_: str, demande: str | None,
                    contenu: dict[str, Any]) -> str:  # fmt: skip
    """SHA-256 de l'empreinte précédente et du contenu canonique de la ligne."""
    canonique = json.dumps(
        {"rang": rang, "type": type_, "demande": demande, "contenu": contenu},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    )  # fmt: skip
    return hashlib.sha256(f"{precedente}\n{canonique}".encode()).hexdigest()


def _vers_modele(ligne: LigneDemande) -> DemandeApprobation:
    return DemandeApprobation(
        id=ligne.id,
        agent=ligne.agent,
        projet=ligne.projet,
        carte=ligne.carte,
        titre_carte=ligne.titre_carte,
        boucle=ligne.boucle,
        nature=NatureDemande(ligne.nature),
        cle=ligne.cle,
        outil=ligne.outil,
        parametres=dict(ligne.parametres or {}),
        categories=[CategorieAction(c) for c in ligne.categories or []],
        raison=ligne.raison,
        cout_estime=ligne.cout_estime,
        consequences=ligne.consequences,
        cree_le=ligne.cree_le,
        expiration=ligne.expiration,
        reponse=ReponseApprobation(ligne.reponse) if ligne.reponse else None,
        auteur=ligne.auteur,
        canal=ligne.canal,
        commentaire=ligne.commentaire,
        repondu_le=ligne.repondu_le,
    )


class RegistreApprobationsSQLite(_BaseSQLite):
    """Demandes d'approbation et journal chaîné, dans ``commun.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"RegistreApprobations": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge)

    # --- API du contrat -------------------------------------------------------------------

    async def creer(self, demande: DemandeApprobation) -> DemandeApprobation:
        return await self._executer(self._creer, demande)

    async def lire(self, id_demande: str) -> DemandeApprobation | None:
        return await self._executer_lecture(self._lire, id_demande)

    async def derniere(self, boucle: str, cle: str) -> DemandeApprobation | None:
        return await self._executer_lecture(self._derniere, boucle, cle)

    async def repondre(
        self, id_demande: str, reponse: ReponseApprobation, *, auteur: str, canal: str,
        commentaire: str = "",
    ) -> DemandeApprobation:  # fmt: skip
        return await self._executer(self._repondre, id_demande, reponse, auteur, canal, commentaire)

    async def en_attente(self, agent: str | None = None) -> list[DemandeApprobation]:
        return await self._executer_lecture(self._en_attente, agent)

    async def expirer(self, maintenant: datetime) -> list[DemandeApprobation]:
        return await self._executer(self._expirer, maintenant)

    async def verifier_journal(self) -> list[str]:
        return await self._executer_lecture(self._verifier_journal)

    # --- Opérations -----------------------------------------------------------------------

    def _ajouter_journal(
        self, session: Session, type_: str, demande: str | None, contenu: dict[str, Any]
    ) -> None:
        derniere = session.scalars(
            select(JournalControle).order_by(JournalControle.rang.desc()).limit(1)
        ).first()
        rang = derniere.rang + 1 if derniere else 1
        precedente = derniere.empreinte if derniere else ORIGINE
        contenu = json.loads(json.dumps(contenu, ensure_ascii=False, default=str))
        session.add(
            JournalControle(
                rang=rang, type=type_, demande=demande, contenu=contenu,
                empreinte_precedente=precedente,
                empreinte=empreinte_ligne(precedente, rang, type_, demande, contenu),
            )
        )  # fmt: skip

    def _creer(self, session: Session, demande: DemandeApprobation) -> DemandeApprobation:
        existante = self._derniere(session, demande.boucle, demande.cle)
        if existante is not None and existante.en_attente:
            return existante
        ligne = LigneDemande(
            agent=demande.agent,
            projet=demande.projet,
            carte=demande.carte,
            titre_carte=demande.titre_carte,
            boucle=demande.boucle,
            nature=demande.nature.value,
            cle=demande.cle,
            outil=demande.outil,
            parametres=json.loads(json.dumps(demande.parametres, default=str)),
            categories=[c.value for c in demande.categories],
            raison=demande.raison,
            cout_estime=demande.cout_estime,
            consequences=demande.consequences,
            expiration=demande.expiration,
            cree_le=self._horloge(),
        )
        session.add(ligne)
        session.flush()
        modele = _vers_modele(ligne)
        self._ajouter_journal(
            session, "demande", ligne.id,
            modele.model_dump(mode="json", exclude={"reponse", "auteur", "canal",
                                                    "commentaire", "repondu_le"}),
        )  # fmt: skip
        return modele

    def _lire(self, session: Session, id_demande: str) -> DemandeApprobation | None:
        ligne = session.get(LigneDemande, id_demande)
        return _vers_modele(ligne) if ligne else None

    def _derniere(self, session: Session, boucle: str, cle: str) -> DemandeApprobation | None:
        ligne = session.scalars(
            select(LigneDemande)
            .where(LigneDemande.boucle == boucle, LigneDemande.cle == cle)
            .order_by(LigneDemande.id.desc())
            .limit(1)
        ).first()
        return _vers_modele(ligne) if ligne else None

    def _repondre(
        self, session: Session, id_demande: str, reponse: ReponseApprobation, auteur: str,
        canal: str, commentaire: str,
    ) -> DemandeApprobation:  # fmt: skip
        ligne = session.get(LigneDemande, id_demande)
        if ligne is None:
            raise KeyError(f"Demande d'approbation introuvable : {id_demande}")
        if ligne.reponse is not None:
            raise ConflitConcurrent(
                f"Demande {id_demande} déjà tranchée : {ligne.reponse} par {ligne.auteur}."
            )
        ligne.reponse = reponse.value
        ligne.auteur = auteur
        ligne.canal = canal
        ligne.commentaire = commentaire
        ligne.repondu_le = self._horloge()
        self._ajouter_journal(
            session, "reponse", ligne.id,
            {"reponse": reponse.value, "auteur": auteur, "canal": canal,
             "commentaire": commentaire, "date": ligne.repondu_le.isoformat()},
        )  # fmt: skip
        return _vers_modele(ligne)

    def _en_attente(self, session: Session, agent: str | None) -> list[DemandeApprobation]:
        requete = select(LigneDemande).where(LigneDemande.reponse.is_(None))
        if agent is not None:
            requete = requete.where(LigneDemande.agent == agent)
        return [_vers_modele(x) for x in session.scalars(requete.order_by(LigneDemande.id))]

    def _expirer(self, session: Session, instant: datetime) -> list[DemandeApprobation]:
        lignes = session.scalars(
            select(LigneDemande)
            .where(LigneDemande.reponse.is_(None), LigneDemande.expiration <= instant)
            .order_by(LigneDemande.id)
        ).all()
        rendues = []
        for ligne in lignes:
            ligne.reponse = ReponseApprobation.EXPIREE.value
            ligne.auteur = "estran"
            ligne.canal = "expiration"
            ligne.repondu_le = instant
            self._ajouter_journal(
                session, "expiration", ligne.id,
                {"reponse": ligne.reponse, "date": instant.isoformat()},
            )  # fmt: skip
            rendues.append(_vers_modele(ligne))
        return rendues

    def _verifier_journal(self, session: Session) -> list[str]:
        anomalies: list[str] = []
        precedente = ORIGINE
        attendu = 1
        for ligne in session.scalars(select(JournalControle).order_by(JournalControle.rang)):
            if ligne.rang != attendu:
                anomalies.append(f"Ligne {attendu} manquante (suivante : {ligne.rang}).")
            if ligne.empreinte_precedente != precedente:
                anomalies.append(f"Ligne {ligne.rang} : chaînage rompu.")
            calculee = empreinte_ligne(
                ligne.empreinte_precedente, ligne.rang, ligne.type, ligne.demande, ligne.contenu
            )
            if calculee != ligne.empreinte:
                anomalies.append(f"Ligne {ligne.rang} : contenu modifié.")
            precedente = ligne.empreinte
            attendu = ligne.rang + 1
        return anomalies


class RegistreConsommationSQLite(_BaseSQLite):
    """Consommation des modèles et alertes de budget, dans ``commun.db`` (déjà migrée)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"RegistreConsommation": "0.1.0"}

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge)

    async def enregistrer(self, consommation: Consommation) -> None:
        await self._executer(self._enregistrer, consommation)

    async def totaux(
        self, *, depuis: datetime | None = None, agent: str | None = None,
        projet: str | None = None, carte: str | None = None,
    ) -> tuple[float, int]:  # fmt: skip
        return await self._executer_lecture(self._totaux, depuis, agent, projet, carte)

    async def cout_moyen_carte(self, agent: str, dernieres: int = 20) -> float | None:
        return await self._executer_lecture(self._cout_moyen_carte, agent, dernieres)

    async def marquer_alerte(self, cle: str) -> bool:
        return await self._executer(self._marquer_alerte, cle)

    def _enregistrer(self, session: Session, c: Consommation) -> None:
        session.add(
            LigneConsommation(
                date=c.date or self._horloge(), agent=c.agent, projet=c.projet, carte=c.carte,
                boucle=c.boucle, modele=c.modele, tokens_entree=c.tokens_entree,
                tokens_sortie=c.tokens_sortie, cout=c.cout,
            )
        )  # fmt: skip

    def _totaux(
        self, session: Session, depuis: datetime | None, agent: str | None,
        projet: str | None, carte: str | None,
    ) -> tuple[float, int]:  # fmt: skip
        L = LigneConsommation
        requete = select(
            func.coalesce(func.sum(L.cout), 0.0),
            func.coalesce(func.sum(L.tokens_entree + L.tokens_sortie), 0),
        )
        if depuis is not None:
            requete = requete.where(L.date >= depuis)
        if agent is not None:
            requete = requete.where(L.agent == agent)
        if projet is not None:
            requete = requete.where(L.projet == projet)
        if carte is not None:
            requete = requete.where(L.carte == carte)
        cout, tokens = session.execute(requete).one()
        return float(cout), int(tokens)

    def _cout_moyen_carte(self, session: Session, agent: str, dernieres: int) -> float | None:
        L = LigneConsommation
        par_carte = (
            select(L.carte, func.sum(L.cout).label("cout"), func.max(L.date).label("fin"))
            .where(L.agent == agent, L.carte.is_not(None))
            .group_by(L.carte)
            .order_by(func.max(L.date).desc())
            .limit(dernieres)
            .subquery()
        )
        moyenne = session.execute(select(func.avg(par_carte.c.cout))).scalar()
        return float(moyenne) if moyenne is not None else None

    def _marquer_alerte(self, session: Session, cle: str) -> bool:
        if session.scalars(select(AlerteBudget).where(AlerteBudget.cle == cle)).first():
            return False
        try:
            with session.begin_nested():
                session.add(AlerteBudget(cle=cle))
        except IntegrityError:
            return False
        return True

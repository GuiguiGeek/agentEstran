"""Conversations de l'accueil dans ``commun.db`` (ADR 0078).

Une conversation est un fil d'échanges entre le propriétaire et Estran : ses demandes, les
réponses d'Estran et les tâches (cartes) confiées aux agents. L'état d'une tâche (avancement,
approbations, livrable) n'est pas recopié ici : l'interface le relit en direct dans le
kanban de l'agent, grâce au couple ``agent`` + ``carte`` de l'échange « tache ».
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from estran.modules.controle.sqlite import _BaseSQLite
from estran.persistance.schema.commun import Conversation as LigneConversation
from estran.persistance.schema.commun import EchangeConversation as LigneEchange
from estran.persistance.schema.socle import maintenant

__all__ = ["Conversation", "Echange", "RegistreConversationsSQLite", "titre_de"]

Auteur = Literal["proprietaire", "estran"]
Nature = Literal["texte", "reponse", "tache", "transmis", "bilan"]

#: Longueur maximale d'un titre de conversation déduit de la première demande.
LONGUEUR_TITRE = 80


def titre_de(texte: str) -> str:
    """Titre lisible tiré du début d'une demande : première ligne, coupée au mot."""
    ligne = next((x.strip() for x in texte.strip().splitlines() if x.strip()), "")
    if len(ligne) <= LONGUEUR_TITRE:
        return ligne or "Conversation"
    coupe = ligne[:LONGUEUR_TITRE].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return f"{coupe or ligne[:LONGUEUR_TITRE]}…"


class Echange(BaseModel):
    id: str
    conversation: str
    rang: int
    auteur: Auteur
    nature: Nature
    texte: str = ""
    donnees: dict[str, Any] = Field(default_factory=dict)
    agent: str | None = None
    carte: str | None = None
    cree_le: datetime


class Conversation(BaseModel):
    id: str
    titre: str
    origine: str
    cle: str | None = None
    archivee: bool = False
    cree_le: datetime
    modifie_le: datetime


def _conversation(ligne: LigneConversation) -> Conversation:
    return Conversation(
        id=ligne.id, titre=ligne.titre, origine=ligne.origine, cle=ligne.cle,
        archivee=ligne.archivee, cree_le=ligne.cree_le, modifie_le=ligne.modifie_le,
    )  # fmt: skip


def _echange(ligne: LigneEchange) -> Echange:
    return Echange(
        id=ligne.id, conversation=ligne.conversation_id, rang=ligne.rang,
        auteur=ligne.auteur,  # type: ignore[arg-type]
        nature=ligne.nature,  # type: ignore[arg-type]
        texte=ligne.texte, donnees=dict(ligne.donnees or {}), agent=ligne.agent,
        carte=ligne.carte, cree_le=ligne.cree_le,
    )  # fmt: skip


class RegistreConversationsSQLite(_BaseSQLite):
    """Conversations et échanges ; écrits par l'interface (processus du superviseur)."""

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        super().__init__(chemin, horloge)

    # --- Conversations -------------------------------------------------------------------

    async def creer(
        self,
        titre: str,
        *,
        origine: str = "demande",
        cle: str | None = None,
        le: datetime | None = None,
    ) -> Conversation:
        return await self._executer(self._creer, titre, origine, cle, le)

    def _creer(
        self, session: Session, titre: str, origine: str, cle: str | None, le: datetime | None
    ) -> Conversation:
        instant = le or self._horloge()
        ligne = LigneConversation(
            titre=titre[:200] or "Conversation", origine=origine, cle=cle,
            cree_le=instant, modifie_le=instant,
        )  # fmt: skip
        session.add(ligne)
        session.flush()
        return _conversation(ligne)

    async def par_cle(self, cle: str) -> Conversation | None:
        return await self._executer(self._par_cle, cle)

    def _par_cle(self, session: Session, cle: str) -> Conversation | None:
        ligne = session.scalars(
            select(LigneConversation).where(LigneConversation.cle == cle)
        ).first()
        return _conversation(ligne) if ligne else None

    async def obtenir(
        self, cle: str, titre: str, origine: str, *, le: datetime | None = None
    ) -> Conversation:
        """Conversation de clé ``cle``, créée au besoin (rattachement idempotent) ; ``le`` date
        une conversation créée pour une carte plus ancienne."""
        existante = await self.par_cle(cle)
        if existante is not None:
            return existante
        try:
            return await self.creer(titre, origine=origine, cle=cle, le=le)
        except IntegrityError:  # créée entre-temps par une autre requête
            trouvee = await self.par_cle(cle)
            assert trouvee is not None
            return trouvee

    async def lire(self, id_conversation: str) -> Conversation:
        return await self._executer(self._lire, id_conversation)

    def _lire(self, session: Session, id_conversation: str) -> Conversation:
        ligne = session.get(LigneConversation, id_conversation)
        if ligne is None:
            raise KeyError(id_conversation)
        return _conversation(ligne)

    async def lister(
        self, *, recherche: str = "", limite: int = 50, archivees: bool = False
    ) -> list[Conversation]:
        """Les plus récemment actives d'abord ; ``recherche`` porte sur le titre et les
        messages (sans tenir compte de la casse)."""
        return await self._executer(self._lister, recherche.strip(), limite, archivees)

    def _lister(
        self, session: Session, recherche: str, limite: int, archivees: bool
    ) -> list[Conversation]:
        requete = select(LigneConversation)
        if not archivees:
            requete = requete.where(LigneConversation.archivee.is_(False))
        if recherche:
            motif = f"%{recherche.lower()}%"
            dans_echanges = select(LigneEchange.conversation_id).where(
                func.lower(LigneEchange.texte).like(motif)
            )
            requete = requete.where(
                or_(
                    func.lower(LigneConversation.titre).like(motif),
                    LigneConversation.id.in_(dans_echanges),
                )
            )
        requete = requete.order_by(LigneConversation.modifie_le.desc()).limit(limite)
        return [_conversation(x) for x in session.scalars(requete)]

    async def modifier(
        self, id_conversation: str, *, titre: str | None = None, archivee: bool | None = None
    ) -> Conversation:
        return await self._executer(self._modifier, id_conversation, titre, archivee)

    def _modifier(
        self, session: Session, id_conversation: str, titre: str | None, archivee: bool | None
    ) -> Conversation:
        ligne = session.get(LigneConversation, id_conversation)
        if ligne is None:
            raise KeyError(id_conversation)
        if titre is not None:
            ligne.titre = titre.strip()[:200] or ligne.titre
        if archivee is not None:
            ligne.archivee = archivee
        ligne.modifie_le = self._horloge()
        session.flush()
        return _conversation(ligne)

    # --- Échanges ------------------------------------------------------------------------

    async def ajouter(
        self,
        id_conversation: str,
        auteur: Auteur,
        nature: Nature,
        texte: str = "",
        *,
        donnees: dict[str, Any] | None = None,
        agent: str | None = None,
        carte: str | None = None,
        le: datetime | None = None,
    ) -> Echange:
        return await self._executer(
            self._ajouter, id_conversation, auteur, nature, texte, donnees or {}, agent, carte, le
        )

    def _ajouter(
        self, session: Session, id_conversation: str, auteur: str, nature: str, texte: str,
        donnees: dict[str, Any], agent: str | None, carte: str | None, le: datetime | None,
    ) -> Echange:  # fmt: skip
        conversation = session.get(LigneConversation, id_conversation)
        if conversation is None:
            raise KeyError(id_conversation)
        rang = session.scalar(
            select(func.coalesce(func.max(LigneEchange.rang), 0)).where(
                LigneEchange.conversation_id == id_conversation
            )
        )
        instant = le or self._horloge()
        ligne = LigneEchange(
            conversation_id=id_conversation, rang=(rang or 0) + 1, auteur=auteur, nature=nature,
            texte=texte, donnees=donnees, agent=agent, carte=carte, cree_le=instant,
            modifie_le=instant,
        )  # fmt: skip
        session.add(ligne)
        conversation.modifie_le = max(conversation.modifie_le, instant)
        session.flush()
        return _echange(ligne)

    async def echanges(self, id_conversation: str) -> list[Echange]:
        return await self._executer(self._echanges, id_conversation)

    def _echanges(self, session: Session, id_conversation: str) -> list[Echange]:
        requete = (
            select(LigneEchange)
            .where(LigneEchange.conversation_id == id_conversation)
            .order_by(LigneEchange.rang)
        )
        return [_echange(x) for x in session.scalars(requete)]

    async def modifier_echange(
        self,
        id_echange: str,
        *,
        donnees: dict[str, Any] | None = None,
        agent: str | None = None,
        carte: str | None = None,
        texte: str | None = None,
    ) -> Echange:
        return await self._executer(
            self._modifier_echange, id_echange, donnees, agent, carte, texte
        )

    def _modifier_echange(
        self, session: Session, id_echange: str, donnees: dict[str, Any] | None,
        agent: str | None, carte: str | None, texte: str | None,
    ) -> Echange:  # fmt: skip
        ligne = session.get(LigneEchange, id_echange)
        if ligne is None:
            raise KeyError(id_echange)
        if donnees is not None:
            ligne.donnees = {**(ligne.donnees or {}), **donnees}
        if agent is not None:
            ligne.agent = agent
        if carte is not None:
            ligne.carte = carte
        if texte is not None:
            ligne.texte = texte
        session.flush()
        return _echange(ligne)

    async def cartes_rattachees(self) -> dict[tuple[str, str], str]:
        """(agent, carte) → conversation, pour toutes les tâches déjà rattachées."""
        return await self._executer(self._cartes_rattachees)

    def _cartes_rattachees(self, session: Session) -> dict[tuple[str, str], str]:
        requete = select(
            LigneEchange.agent, LigneEchange.carte, LigneEchange.conversation_id
        ).where(LigneEchange.nature == "tache", LigneEchange.carte.is_not(None))
        return {(a, c): conv for a, c, conv in session.execute(requete) if a and c}

    async def taches(self, ids: list[str]) -> dict[str, list[tuple[str, str]]]:
        """Conversation → tâches (agent, carte) qu'elle suit, dans l'ordre."""
        return await self._executer(self._taches, ids)

    def _taches(self, session: Session, ids: list[str]) -> dict[str, list[tuple[str, str]]]:
        resultat: dict[str, list[tuple[str, str]]] = {i: [] for i in ids}
        if not ids:
            return resultat
        requete = (
            select(LigneEchange.conversation_id, LigneEchange.agent, LigneEchange.carte)
            .where(
                LigneEchange.conversation_id.in_(ids),
                LigneEchange.nature == "tache",
                LigneEchange.carte.is_not(None),
            )
            .order_by(LigneEchange.rang)
        )
        for conv, agent, carte in session.execute(requete):
            if agent and carte:
                resultat[conv].append((agent, carte))
        return resultat

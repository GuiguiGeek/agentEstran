"""Bus de messages intégré sur SQLite : forum, canaux directs et annuaire (lot 6, ADR 0027).

Implémentation par défaut du contrat ``BusMessages``, dans ``commun.db`` :

- chaque message est écrit avant d'être distribué ; son ``rang`` (ordre total) est
  attribué dans la transaction ``BEGIN IMMEDIATE``, donc sans trou ni doublon entre
  processus (ET-BUS-01) ;
- chaque identité a un curseur : la relecture repart du dernier accusé, ce qui donne la
  livraison « au moins une fois » ; le destinataire dédoublonne par ``id`` (ET-BUS-02) ;
- les abonnements (salons, mots-clés) sont filtrés ici, pas par le destinataire (ET-BUS-03) ;
- quota horaire, taille et ping-pong sont appliqués à l'écriture (ET-BUS-04) ;
- l'auteur est l'identité de l'instance, jamais ce que déclare le message (8.1).

Les agents ouvrent leur propre instance sur ``commun.db`` (transactions courtes, comme les
registres du contrôle, ADR 0019) ; le WebSocket des spécifications pourra remplacer ce
transport derrière le même contrat (ET-BUS-09).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from sqlalchemy import Engine, event, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from estran.core.evenements import signaler
from estran.core.multi_agents import (
    ConfigAgents,
    allers_retours,
    cle_canal,
    concerne,
    normaliser_mot,
)
from estran.interfaces.erreurs import ErreurPermanente, ErreurQuota, ErreurSecurite
from estran.interfaces.types import (
    AUTEUR_PROPRIETAIRE,
    EspaceMessage,
    MessageBus,
    StatutEvenement,
    TypeMessageBus,
)
from estran.persistance.identifiants import nouvel_ulid
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.commun import Abonnement, CanalDirect, Curseur, Message
from estran.persistance.schema.commun import Agent as LigneAgent
from estran.persistance.schema.socle import maintenant

__all__ = ["BusSQLite", "CanalOuvert", "FicheAnnuaire", "synchroniser_annuaire"]

R = TypeVar("R")

#: Messages lus par requête lors d'une relecture.
TAILLE_PAGE = 200


def _pilotage_manuel(connexion_dbapi: Any, _enregistrement: Any) -> None:
    connexion_dbapi.isolation_level = None


def _debut_transaction(connexion: Any) -> None:
    mode = "IMMEDIATE" if connexion.info.get("immediat") else "DEFERRED"
    connexion.exec_driver_sql(f"BEGIN {mode}")


#: Curseur d'un salon pour ses résumés : rang du dernier message résumé, date du résumé.
PREFIXE_CURSEUR_RESUME = "resume:"


def _vers_modele(ligne: Message) -> MessageBus:
    return MessageBus(
        id=ligne.id,
        version=ligne.version,
        espace=EspaceMessage(ligne.espace),
        canal=ligne.canal,
        fil=ligne.fil,
        auteur=ligne.auteur,
        destinataires=list(ligne.destinataires or []),
        type=TypeMessageBus(ligne.type),
        correlation=ligne.correlation,
        echeance=ligne.echeance,
        priorite=ligne.priorite,
        contenu=ligne.contenu,
        references=list(ligne.references or []),
        mots_cles=list(ligne.mots_cles or []),
        meta=dict(ligne.meta or {}),
        rang=ligne.rang,
        cree_le=ligne.cree_le,
        epingle=ligne.epingle,
        modere=ligne.modere,
    )


class FicheAnnuaire(dict[str, Any]):
    """Une entrée de l'annuaire (EF-AGT-06) : nom, titre, rôle, description, compétences,
    projets, délégations acceptées, actif."""


class CanalOuvert(dict[str, Any]):
    """Un canal direct : ``id``, ``membres``, ``sujet``, ``cree_par``."""


class BusSQLite:
    """Bus de messages d'une identité (un agent ou le propriétaire) sur ``commun.db``."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"BusMessages": "0.2.0"}

    def __init__(
        self,
        chemin: Path,
        identite: str,
        config: ConfigAgents | Callable[[], ConfigAgents] | None = None,
        *,
        horloge: Callable[[], datetime] = maintenant,
    ) -> None:
        self._identite = identite
        if callable(config):
            self._config: Callable[[], ConfigAgents] = config
        else:
            fixe = config or ConfigAgents()
            self._config = lambda: fixe
        self._horloge = horloge
        self._moteur: Engine = creer_moteur(chemin)
        event.listen(self._moteur, "connect", _pilotage_manuel)
        event.listen(self._moteur, "begin", _debut_transaction)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)

    @property
    def identite(self) -> str:
        return self._identite

    @property
    def proprietaire(self) -> bool:
        return self._identite == AUTEUR_PROPRIETAIRE

    @property
    def config(self) -> ConfigAgents:
        return self._config()

    def fermer(self) -> None:
        self._moteur.dispose()

    # --- Outillage ------------------------------------------------------------------------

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

    # --- Contrat BusMessages --------------------------------------------------------------

    async def publier(self, message: MessageBus) -> MessageBus:
        publie = await self._executer(self._publier, message)
        signaler(
            "bus.publier", espace=publie.espace.value, canal=publie.canal,
            type_message=publie.type.value, rang=publie.rang,
        )  # fmt: skip
        return publie

    async def abonner(self, salons: Sequence[str], mots_cles: Sequence[str] = ()) -> None:
        config = self.config
        inconnus = sorted(s for s in salons if not config.salon_existe(s))
        if inconnus:
            raise ErreurPermanente(f"Salon inconnu : {', '.join(inconnus)}.")
        await self._executer(self._abonner, self._identite, list(salons), list(mots_cles))

    async def requete(self, message: MessageBus, delai_s: float) -> MessageBus | None:
        echeance = self._horloge() + timedelta(seconds=delai_s)
        envoyee = await self.publier(
            message.model_copy(update={"type": TypeMessageBus.REQUETE, "echeance": echeance})
        )
        intervalle = self.config.limites.intervalle_releve_s
        fin = asyncio.get_running_loop().time() + delai_s
        while True:
            reponse = await self._executer_lecture(self._reponse_a, envoyee.id)
            if reponse is not None:
                return reponse
            reste = fin - asyncio.get_running_loop().time()
            if reste <= 0:
                return None
            await asyncio.sleep(min(intervalle, reste))

    async def accuser(self, id_message: str) -> None:
        await self._executer(self._accuser, id_message)

    async def relire(self, depuis: str | None = None) -> AsyncIterator[MessageBus]:
        rang = await self._executer_lecture(self._rang_depart, depuis)
        while True:
            page = await self._executer_lecture(self._page, rang)
            if not page.lus:
                return
            rang = page.dernier
            for message in page.retenus:
                yield message

    async def recevoir(self) -> AsyncIterator[MessageBus]:
        rang = await self._executer_lecture(self._rang_depart, None)
        while True:
            page = await self._executer_lecture(self._page, rang)
            if page.lus:
                rang = page.dernier
                for message in page.retenus:
                    yield message
                continue
            await asyncio.sleep(self.config.limites.intervalle_releve_s)

    # --- Au-delà du contrat ---------------------------------------------------------------

    async def ouvrir_canal(self, membres: Sequence[str], sujet: str = "") -> CanalOuvert:
        """Canal privé avec un ou plusieurs agents (EF-DIR-01) ; rend le canal existant
        s'il y en a déjà un pour ce groupe."""
        return await self._executer(self._ouvrir_canal, list(membres), sujet)

    async def envoyer_direct(
        self,
        destinataires: Sequence[str],
        contenu: str,
        *,
        type_: TypeMessageBus = TypeMessageBus.INFO,
        **champs: Any,
    ) -> MessageBus:
        """Envoi simple dans le canal direct du groupe, ouvert au besoin (EF-DIR-02)."""
        canal = await self.ouvrir_canal(destinataires)
        return await self.publier(
            MessageBus(
                espace=EspaceMessage.DIRECT, canal=canal["id"], contenu=contenu, type=type_,
                destinataires=[m for m in canal["membres"] if m != self._identite], **champs,
            )
        )  # fmt: skip

    async def repondre(self, origine: MessageBus, contenu: str, **champs: Any) -> MessageBus:
        """Réponse corrélée à ``origine``, dans le même fil et le même canal (EF-DIR-02)."""
        meta = {"pour": origine.auteur, **dict(champs.pop("meta", {}) or {})}
        return await self.publier(
            MessageBus(
                espace=origine.espace, canal=origine.canal, fil=origine.fil or origine.id,
                type=TypeMessageBus.REPONSE, correlation=origine.id, contenu=contenu,
                destinataires=[origine.auteur], meta=meta, **champs,
            )
        )  # fmt: skip

    async def lire(self, id_message: str) -> MessageBus | None:
        return await self._executer_lecture(self._lire, id_message)

    async def lister(
        self,
        *,
        espace: EspaceMessage | None = None,
        canal: str | None = None,
        fil: str | None = None,
        epingles: bool = False,
        limite: int = 50,
        moderes: bool = False,
    ) -> list[MessageBus]:
        """Derniers messages visibles par l'identité, du plus ancien au plus récent.

        Le propriétaire voit tout, y compris les canaux directs (EF-DIR-05) ; un agent voit
        le forum et ses propres canaux. ``moderes`` n'est honoré que pour le propriétaire.
        """
        return await self._executer_lecture(
            self._lister, espace, canal, fil, epingles, limite, moderes and self.proprietaire
        )

    async def canaux(self) -> list[CanalOuvert]:
        """Canaux directs de l'identité ; tous pour le propriétaire (EF-DIR-05)."""
        return await self._executer_lecture(self._canaux)

    async def epingler(self, id_message: str, epingle: bool = True) -> MessageBus:
        """Réservé au propriétaire (EF-FOR-06)."""
        self._exiger_proprietaire("épingler")
        return await self._executer(self._marquer, id_message, {"epingle": epingle})

    async def moderer(self, id_message: str, motif: str | None) -> MessageBus:
        """Masque un message (``motif``) ou le rétablit (``None``) ; réservé au
        propriétaire (EF-FOR-06). Le message reste tracé."""
        self._exiger_proprietaire("modérer")
        motif = (motif or "").strip() or None
        return await self._executer(self._marquer, id_message, {"modere": motif})

    async def annuaire(self, *, actifs: bool = True) -> list[FicheAnnuaire]:
        """Agents de l'installation avec rôle et compétences publiées (EF-AGT-06)."""
        return await self._executer_lecture(self._annuaire, actifs)

    async def abonnements(self, identite: str | None = None) -> dict[str, list[str]]:
        return await self._executer_lecture(self._abonnements, identite or self._identite)

    # --- Résumés du forum (EF-FOR-05, ADR 0029) --------------------------------------------

    async def reserver_resume(
        self, salon: str, intervalle: timedelta, minimum: int, maximum: int
    ) -> tuple[int, list[MessageBus]] | None:
        """Réserve le résumé des nouveaux messages d'un salon, pour un seul agent de la
        machine : rend le rang de départ et les messages à résumer, ou ``None`` (trop tôt,
        trop peu de messages, ou un autre agent vient de le faire)."""
        return await self._executer(self._reserver_resume, salon, intervalle, minimum, maximum)

    async def liberer_resume(self, salon: str, depart: int, fin: int) -> None:
        """Rend un résumé réservé qui a échoué : un prochain passage le refera."""
        await self._executer(self._liberer_resume, salon, depart, fin)

    def _reserver_resume(
        self, session: Session, salon: str, intervalle: timedelta, minimum: int, maximum: int
    ) -> tuple[int, list[MessageBus]] | None:
        maintenant_ = self._horloge()
        cle = PREFIXE_CURSEUR_RESUME + salon
        curseur = session.scalar(select(Curseur).where(Curseur.identite == cle))
        if curseur is not None and curseur.modifie_le + intervalle > maintenant_:
            return None
        depart = curseur.rang if curseur is not None else 0
        lignes = list(
            session.scalars(
                select(Message)
                .where(
                    Message.espace == EspaceMessage.FORUM.value, Message.canal == salon,
                    Message.rang > depart, Message.modere.is_(None),
                )
                .order_by(Message.rang.desc())
                .limit(maximum)
            )
        )  # fmt: skip
        if len(lignes) < minimum:
            return None
        fin = lignes[0].rang
        if curseur is None:
            session.add(Curseur(identite=cle, rang=fin, modifie_le=maintenant_))
        else:
            curseur.rang = fin
            curseur.modifie_le = maintenant_
        return depart, [_vers_modele(ligne) for ligne in reversed(lignes)]

    def _liberer_resume(self, session: Session, salon: str, depart: int, fin: int) -> None:
        session.execute(
            update(Curseur)
            .where(Curseur.identite == PREFIXE_CURSEUR_RESUME + salon, Curseur.rang == fin)
            .values(rang=depart, modifie_le=self._horloge() - timedelta(days=3650))
        )

    def _exiger_proprietaire(self, action: str) -> None:
        if not self.proprietaire:
            raise ErreurSecurite(f"Seul le propriétaire peut {action} un message.")

    # --- Transactions ---------------------------------------------------------------------

    def _publier(self, session: Session, message: MessageBus) -> MessageBus:
        config = self.config
        limites = config.limites
        maintenant_ = self._horloge()
        contenu = message.contenu.strip()
        if not contenu:
            raise ErreurPermanente("Message vide.")
        if len(contenu) > limites.taille_max:
            raise ErreurQuota(
                f"Message trop long : {len(contenu)} caractères pour {limites.taille_max} au plus."
            )
        destinataires = [d for d in dict.fromkeys(message.destinataires) if d != self._identite]
        connus = self._agents_connus(session)
        inconnus = sorted(d for d in destinataires if d not in connus and d != AUTEUR_PROPRIETAIRE)
        if inconnus:
            raise ErreurPermanente(f"Destinataire inconnu : {', '.join(inconnus)}.")

        if message.espace is EspaceMessage.DIRECT:
            canal = session.get(CanalDirect, message.canal)
            if canal is None:
                raise ErreurPermanente(f"Canal direct inconnu : {message.canal}.")
            if self._identite not in canal.membres and not self.proprietaire:
                raise ErreurSecurite("Seuls les membres d'un canal direct peuvent y écrire.")
            if not destinataires:
                destinataires = [m for m in canal.membres if m != self._identite]
        elif not config.salon_existe(message.canal):
            raise ErreurPermanente(f"Salon inconnu : {message.canal}.")

        id_message = nouvel_ulid()
        fil = message.fil
        if not fil and message.correlation:
            origine = session.get(Message, message.correlation)
            if origine is not None:
                fil = origine.fil
        if fil:
            premier = session.get(Message, fil)
            if premier is None or premier.canal != message.canal:
                raise ErreurPermanente(f"Fil inconnu dans ce canal : {fil}.")
        else:
            fil = id_message

        if not self.proprietaire:
            self._controler_quota(session, limites.messages_par_heure, maintenant_)
            if fil != id_message:
                self._controler_ping_pong(session, fil, maintenant_)

        rang = (session.scalar(select(func.max(Message.rang))) or 0) + 1
        ligne = Message(
            id=id_message,
            rang=rang,
            version=message.version,
            espace=message.espace.value,
            canal=message.canal,
            fil=fil,
            auteur=self._identite,
            destinataires=destinataires,
            type=message.type.value,
            correlation=message.correlation,
            echeance=message.echeance,
            priorite=message.priorite,
            contenu=contenu,
            references=list(message.references),
            mots_cles=[normaliser_mot(m) for m in message.mots_cles if normaliser_mot(m)],
            meta=dict(message.meta),
            cree_le=maintenant_,
            modifie_le=maintenant_,
        )
        session.add(ligne)
        session.flush()
        return _vers_modele(ligne)

    def _controler_quota(self, session: Session, plafond: int, a: datetime) -> None:
        recents = session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.auteur == self._identite, Message.cree_le >= a - timedelta(hours=1))
        )
        if (recents or 0) >= plafond:
            signaler("bus.quota", statut=StatutEvenement.ERREUR, plafond=plafond)
            raise ErreurQuota(f"Quota atteint : {plafond} messages par heure. Réessayez plus tard.")

    def _controler_ping_pong(self, session: Session, fil: str, a: datetime) -> None:
        limites = self.config.limites
        auteurs = list(
            session.scalars(
                select(Message.auteur)
                .where(
                    Message.fil == fil,
                    Message.cree_le >= a - timedelta(minutes=limites.ping_pong_minutes),
                )
                .order_by(Message.rang)
            )
        )
        auteurs.append(self._identite)
        for autre in set(auteurs) - {self._identite, AUTEUR_PROPRIETAIRE}:
            passages = allers_retours(auteurs, self._identite, autre)
            if passages > 2 * limites.ping_pong_allers_retours:
                signaler(
                    "bus.ping_pong", statut=StatutEvenement.ERREUR, fil=fil, avec=autre,
                    passages=passages,
                )  # fmt: skip
                raise ErreurQuota(
                    f"Échange en ping-pong coupé avec {autre} sur ce fil : plus de "
                    f"{limites.ping_pong_allers_retours} allers-retours en "
                    f"{limites.ping_pong_minutes} minutes. Concluez ou demandez au "
                    "propriétaire."
                )

    @staticmethod
    def _agents_connus(session: Session) -> set[str]:
        return set(session.scalars(select(LigneAgent.nom)))

    def _abonner(
        self, session: Session, identite: str, salons: list[str], mots_cles: list[str]
    ) -> None:
        ligne = session.scalar(select(Abonnement).where(Abonnement.identite == identite))
        mots = [normaliser_mot(m) for m in mots_cles if normaliser_mot(m)]
        if ligne is None:
            session.add(Abonnement(identite=identite, salons=salons, mots_cles=mots))
        else:
            ligne.salons = salons
            ligne.mots_cles = mots

    def _abonnements(self, session: Session, identite: str) -> dict[str, list[str]]:
        ligne = session.scalar(select(Abonnement).where(Abonnement.identite == identite))
        if ligne is None:
            profil = self.config.profil(identite).abonnements
            return {"salons": list(profil.salons), "mots_cles": list(profil.mots_cles)}
        return {"salons": list(ligne.salons), "mots_cles": list(ligne.mots_cles)}

    def _reponse_a(self, session: Session, id_requete: str) -> MessageBus | None:
        ligne = session.scalar(
            select(Message)
            .where(
                Message.correlation == id_requete,
                Message.type == TypeMessageBus.REPONSE.value,
                Message.auteur != self._identite,
                Message.modere.is_(None),
            )
            .order_by(Message.rang)
            .limit(1)
        )
        return _vers_modele(ligne) if ligne is not None else None

    def _accuser(self, session: Session, id_message: str) -> None:
        rang = session.scalar(select(Message.rang).where(Message.id == id_message))
        if rang is None:
            raise ErreurPermanente(f"Message inconnu : {id_message}.")
        curseur = session.scalar(select(Curseur).where(Curseur.identite == self._identite))
        if curseur is None:
            session.add(Curseur(identite=self._identite, rang=rang))
        elif rang > curseur.rang:
            curseur.rang = rang

    def _rang_depart(self, session: Session, depuis: str | None) -> int:
        if depuis is not None:
            rang = session.scalar(select(Message.rang).where(Message.id == depuis))
            if rang is None:
                raise ErreurPermanente(f"Message inconnu : {depuis}.")
            return rang
        return session.scalar(select(Curseur.rang).where(Curseur.identite == self._identite)) or 0

    class _Page:
        def __init__(self, lus: int, dernier: int, retenus: list[MessageBus]) -> None:
            self.lus = lus
            self.dernier = dernier
            self.retenus = retenus

    def _page(self, session: Session, apres: int) -> _Page:
        lignes = list(
            session.scalars(
                select(Message)
                .where(Message.rang > apres)
                .order_by(Message.rang)
                .limit(TAILLE_PAGE)
            )
        )
        if not lignes:
            return self._Page(0, apres, [])
        abonnement = self._abonnements(session, self._identite)
        membres = self._membres_canaux(session)
        retenus = []
        for ligne in lignes:
            message = _vers_modele(ligne)
            if concerne(
                message, self._identite, salons=abonnement["salons"],
                mots_cles=abonnement["mots_cles"], membres_canal=membres.get(message.canal, ()),
            ):  # fmt: skip
                retenus.append(message)
        return self._Page(len(lignes), lignes[-1].rang, retenus)

    @staticmethod
    def _membres_canaux(session: Session) -> dict[str, list[str]]:
        return {c.id: list(c.membres) for c in session.scalars(select(CanalDirect))}

    def _ouvrir_canal(self, session: Session, membres: list[str], sujet: str) -> CanalOuvert:
        groupe = set(membres)
        if not self.proprietaire:
            groupe.add(self._identite)
        groupe.discard(AUTEUR_PROPRIETAIRE)
        if len(groupe) < 2:
            raise ErreurPermanente("Un canal direct réunit au moins deux agents.")
        inconnus = sorted(groupe - self._agents_connus(session))
        if inconnus:
            raise ErreurPermanente(f"Agent inconnu : {', '.join(inconnus)}.")
        cle = cle_canal(groupe)
        ligne = session.scalar(select(CanalDirect).where(CanalDirect.cle == cle))
        if ligne is None:
            ligne = CanalDirect(
                membres=sorted(groupe), cle=cle, sujet=sujet, cree_par=self._identite
            )
            session.add(ligne)
            session.flush()
        return CanalOuvert(
            id=ligne.id, membres=list(ligne.membres), sujet=ligne.sujet, cree_par=ligne.cree_par
        )

    def _canaux(self, session: Session) -> list[CanalOuvert]:
        return [
            CanalOuvert(id=c.id, membres=list(c.membres), sujet=c.sujet, cree_par=c.cree_par)
            for c in session.scalars(select(CanalDirect).order_by(CanalDirect.cree_le))
            if self.proprietaire or self._identite in c.membres
        ]

    def _lire(self, session: Session, id_message: str) -> MessageBus | None:
        ligne = session.get(Message, id_message)
        if ligne is None or not self._visible(session, ligne):
            return None
        return _vers_modele(ligne)

    def _visible(self, session: Session, ligne: Message) -> bool:
        if self.proprietaire or ligne.espace == EspaceMessage.FORUM.value:
            return True
        canal = session.get(CanalDirect, ligne.canal)
        return canal is not None and self._identite in canal.membres

    def _lister(
        self,
        session: Session,
        espace: EspaceMessage | None,
        canal: str | None,
        fil: str | None,
        epingles: bool,
        limite: int,
        moderes: bool,
    ) -> list[MessageBus]:
        requete = select(Message)
        if espace is not None:
            requete = requete.where(Message.espace == espace.value)
        if canal is not None:
            requete = requete.where(Message.canal == canal)
        if fil is not None:
            requete = requete.where(Message.fil == fil)
        if epingles:
            requete = requete.where(Message.epingle.is_(True))
        if not moderes:
            requete = requete.where(Message.modere.is_(None))
        if not self.proprietaire:
            mes_canaux = [c["id"] for c in self._canaux(session)]
            requete = requete.where(
                (Message.espace == EspaceMessage.FORUM.value) | Message.canal.in_(mes_canaux)
            )
        lignes = list(session.scalars(requete.order_by(Message.rang.desc()).limit(limite)))
        return [_vers_modele(ligne) for ligne in reversed(lignes)]

    def _marquer(self, session: Session, id_message: str, valeurs: dict[str, Any]) -> MessageBus:
        resultat = session.execute(
            update(Message)
            .where(Message.id == id_message)
            .values(**valeurs, modifie_le=self._horloge())
        )
        if not getattr(resultat, "rowcount", 0):
            raise ErreurPermanente(f"Message inconnu : {id_message}.")
        ligne = session.get(Message, id_message)
        assert ligne is not None
        session.refresh(ligne)
        return _vers_modele(ligne)

    @staticmethod
    def _annuaire(session: Session, actifs: bool) -> list[FicheAnnuaire]:
        requete = select(LigneAgent).order_by(LigneAgent.nom)
        if actifs:
            requete = requete.where(LigneAgent.actif.is_(True))
        return [
            FicheAnnuaire(
                nom=a.nom, titre=a.titre or a.nom, role=a.role, description=a.description,
                competences=list(a.competences or []), projets=list(a.projets or []),
                accepte_delegations=a.accepte_delegations, actif=a.actif, etat=a.etat,
            )
            for a in session.scalars(requete)
        ]  # fmt: skip


def synchroniser_annuaire(
    chemin: Path, config: ConfigAgents, agents: Sequence[str]
) -> list[FicheAnnuaire]:
    """Reporte les profils dans l'annuaire et les abonnements de ``commun.db``.

    Appelé par le superviseur au démarrage et à chaque rechargement d'``agents.yaml`` :
    ``agents`` liste les agents présents ; un agent absent reste dans l'annuaire, inactif,
    pour que l'historique du bus garde ses auteurs. Les abonnements du profil remplacent
    ceux posés entre-temps par l'agent.
    """
    bus = BusSQLite(chemin, AUTEUR_PROPRIETAIRE, config)
    try:
        return bus._dans_transaction(_synchroniser, config, list(agents))
    finally:
        bus.fermer()


def _synchroniser(session: Session, config: ConfigAgents, agents: list[str]) -> list[FicheAnnuaire]:
    presents = set(agents)
    lignes = {a.nom: a for a in session.scalars(select(LigneAgent))}
    for nom in sorted(presents | set(lignes)):
        profil = config.profil(nom)
        ligne = lignes.get(nom)
        if ligne is None:
            ligne = LigneAgent(nom=nom)
            session.add(ligne)
        ligne.actif = nom in presents
        if nom in presents:
            ligne.titre = profil.titre or nom
            ligne.role = profil.role
            ligne.description = profil.description
            ligne.competences = list(profil.competences)
            ligne.projets = list(profil.projets)
            ligne.accepte_delegations = profil.accepte_delegations
            abonnement = session.scalar(select(Abonnement).where(Abonnement.identite == nom))
            salons = list(profil.abonnements.salons)
            mots = [normaliser_mot(m) for m in profil.abonnements.mots_cles]
            if abonnement is None:
                session.add(Abonnement(identite=nom, salons=salons, mots_cles=mots))
            else:
                abonnement.salons, abonnement.mots_cles = salons, mots
    session.flush()
    return BusSQLite._annuaire(session, actifs=False)

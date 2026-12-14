"""Connecteur e-mail du RAG : IMAP en lecture seule (lot 7, EF-RAG-02, contrat ``Connecteur``).

Les boîtes sont ouvertes par ``EXAMINE`` (``select(..., readonly=True)``) et les messages lus
par ``BODY.PEEK[]`` : rien n'est marqué lu, déplacé ni supprimé sur le serveur. Le connecteur
n'appelle aucune commande d'écriture (``STORE``, ``COPY``, ``MOVE``, ``APPEND``,
``EXPUNGE``) ; un test le vérifie avec un faux serveur qui n'en offre aucune.

Chaque message devient un document ``<boîte>/<uidvalidity>-<uid>.eml`` : l'UID IMAP est
stable tant que ``UIDVALIDITY`` ne change pas, et un message n'est jamais modifié, seulement
ajouté ou retiré. ``etat`` garde les documents vus ; un message disparu du serveur (ou sorti
de la fenêtre ``jours``) est retiré de l'index. Le mot de passe vient du coffre (ADR 0041),
jamais de la configuration.

Un message devient du Markdown (:func:`courriel_vers_markdown`) : objet en titre, expéditeur,
destinataires et date, puis le texte (la partie ``text/plain``, sinon le HTML converti) ; les
pièces jointes sont nommées, pas extraites.
"""

from __future__ import annotations

import asyncio
import contextlib
import email
import email.policy
import imaplib
import re
import ssl
import threading
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, ClassVar, Protocol
from urllib.parse import urlsplit

from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente, ErreurTemporaire

CREE = "cree"
SUPPRIME = "supprime"
TYPE_COURRIEL = "courriel"
_MOIS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_UIDVALIDITY = re.compile(rb"UIDVALIDITY (\d+)")
_CHEMIN = re.compile(r"^(?P<boite>.+)/(?P<validite>\d+)-(?P<uid>\d+)\.eml$")


class BoiteImap(Protocol):
    """Sous-ensemble d'``imaplib.IMAP4`` dont le connecteur a besoin : lecture seule."""

    def login(self, utilisateur: str, mot_de_passe: str) -> Any: ...

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[Any]]: ...

    def response(self, code: str) -> tuple[str, list[Any]]: ...

    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]: ...

    def logout(self) -> Any: ...


def ouvrir_imap(hote: str, port: int, chiffrement: str) -> BoiteImap:
    """Connexion IMAP réelle : TLS direct (993) ou STARTTLS ; jamais en clair."""
    contexte = ssl.create_default_context()
    if chiffrement == "tls":
        return imaplib.IMAP4_SSL(hote, port, ssl_context=contexte, timeout=30)
    boite = imaplib.IMAP4(hote, port, timeout=30)
    boite.starttls(ssl_context=contexte)
    return boite


def analyser_adresse(adresse: str) -> tuple[str, int, str]:
    """``imaps://hote[:port]`` (TLS, 993) ou ``imap://hote[:port]`` (STARTTLS, 143)."""
    morceaux = urlsplit(adresse if "://" in adresse else f"imaps://{adresse}")
    if morceaux.scheme not in ("imaps", "imap") or not morceaux.hostname:
        raise ErreurConfiguration(f"Adresse IMAP invalide : {adresse!r} (imaps://hote)")
    chiffrement = "tls" if morceaux.scheme == "imaps" else "starttls"
    return morceaux.hostname, morceaux.port or (993 if chiffrement == "tls" else 143), chiffrement


def _date_imap(jour: datetime) -> str:
    return f"{jour.day:02d}-{_MOIS[jour.month - 1]}-{jour.year}"


def _boite_imap(nom: str) -> str:
    """Nom de boîte entre guillemets si besoin (espaces), sans permettre d'injection."""
    if any(c in nom for c in '"\\\r\n'):
        raise ErreurConfiguration(f"Nom de boîte invalide : {nom!r}")
    return f'"{nom}"' if " " in nom else nom


@dataclass
class ConnecteurEmail:
    """Boîtes d'un compte IMAP, en lecture seule (EF-RAG-02)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Connecteur": "0.1.0"}

    adresse: str
    utilisateur: str
    mot_de_passe: Callable[[], str | None]
    boites: tuple[str, ...] = ("INBOX",)
    #: Fenêtre d'indexation en jours (les plus anciens sortent de l'index) ; ``None`` : tout.
    jours: int | None = 365
    taille_max: int = 5_000_000
    etat: dict[str, str] = field(default_factory=dict)
    ouvrir: Callable[[str, int, str], BoiteImap] = ouvrir_imap
    horloge: Callable[[], datetime] = lambda: datetime.now(UTC)
    _imap: BoiteImap | None = field(default=None, init=False, repr=False)
    _boite_courante: tuple[str, str] | None = field(default=None, init=False, repr=False)
    _verrou: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self._hote, self._port, self._chiffrement = analyser_adresse(self.adresse)
        if not self.boites:
            raise ErreurConfiguration("Aucune boîte IMAP à indexer.")
        for boite in self.boites:
            _boite_imap(boite)

    # --- Connexion --------------------------------------------------------------------------

    def _connecter(self) -> BoiteImap:
        secret = self.mot_de_passe()
        if not secret:
            raise ErreurConfiguration(
                f"Mot de passe IMAP absent du coffre pour {self.utilisateur} "
                "(estran secrets definir …)."
            )
        try:
            boite = self.ouvrir(self._hote, self._port, self._chiffrement)
            boite.login(self.utilisateur, secret)
        except imaplib.IMAP4.error as exc:
            raise ErreurPermanente(f"Connexion IMAP refusée : {exc}") from exc
        except OSError as exc:
            raise ErreurTemporaire(f"Serveur IMAP injoignable : {exc}") from exc
        return boite

    @staticmethod
    def _ok(reponse: tuple[str, list[Any]], quoi: str) -> list[Any]:
        statut, donnees = reponse
        if statut != "OK":
            raise ErreurPermanente(f"IMAP : {quoi} refusé ({statut})")
        return donnees

    def _examiner(self, imap: BoiteImap, nom: str) -> str:
        """Ouvre une boîte en lecture seule (EXAMINE) et rend son UIDVALIDITY."""
        donnees = self._ok(imap.select(_boite_imap(nom), readonly=True), f"EXAMINE {nom}")
        _, validite = imap.response("UIDVALIDITY")
        valeur = validite[0] if validite and validite[0] else None
        if valeur is None:  # certains serveurs ne la renvoient que dans la réponse
            for ligne in donnees:
                trouve = _UIDVALIDITY.search(ligne if isinstance(ligne, bytes) else b"")
                if trouve:
                    valeur = trouve.group(1)
        if valeur is None:
            raise ErreurPermanente(f"IMAP : UIDVALIDITY absente pour {nom}")
        return valeur.decode() if isinstance(valeur, bytes) else str(valeur)

    def _session(self) -> BoiteImap:
        if self._imap is None:
            self._imap = self._connecter()
            self._boite_courante = None
        return self._imap

    def fermer(self) -> None:
        """Ferme proprement la session IMAP réutilisée."""
        with self._verrou:
            self._fermer_sans_verrou()

    def _fermer_sans_verrou(self) -> None:
        imap = self._imap
        self._imap = None
        self._boite_courante = None
        if imap is not None:
            with contextlib.suppress(Exception):
                imap.logout()

    def _examiner_courante(self, imap: BoiteImap, nom: str) -> str:
        if self._boite_courante is not None and self._boite_courante[0] == nom:
            return self._boite_courante[1]
        validite = self._examiner(imap, nom)
        self._boite_courante = (nom, validite)
        return validite

    def _inventaire(self) -> set[str]:
        """Chemins des messages présents dans la fenêtre, sur toutes les boîtes."""
        critere = "ALL"
        if self.jours is not None:
            critere = f"SINCE {_date_imap(self.horloge() - timedelta(days=self.jours))}"
        with self._verrou:
            chemins: set[str] = set()
            imap = self._session()
            for nom in self.boites:
                validite = self._examiner_courante(imap, nom)
                (uids,) = self._ok(imap.uid("SEARCH", critere), "SEARCH") or [b""]
                for uid in (uids or b"").split():
                    chemins.add(f"{nom}/{validite}-{int(uid)}.eml")
            return chemins

    def _lire_avec_session(
        self, imap: BoiteImap, chemin: str, boite: str, validite: str, uid: str
    ) -> bytes:
        if self._examiner_courante(imap, boite) != validite:
            raise ErreurPermanente(f"Boîte renumérotée depuis l'inventaire : {chemin!r}")
        donnees = self._ok(imap.uid("FETCH", uid, "(BODY.PEEK[])"), "FETCH")
        for element in donnees:
            if isinstance(element, tuple) and len(element) == 2:
                contenu = bytes(element[1])
                if len(contenu) > self.taille_max:
                    raise ErreurPermanente(f"Message trop volumineux : {chemin!r}")
                return contenu
        raise ErreurPermanente(f"Message introuvable sur le serveur : {chemin!r}")

    def _lire(self, chemin: str) -> bytes:
        trouve = _CHEMIN.match(chemin)
        if trouve is None or trouve.group("boite") not in self.boites:
            raise ErreurPermanente(f"Message inconnu : {chemin!r}")
        boite, validite, uid = trouve.group("boite"), trouve.group("validite"), trouve.group("uid")
        with self._verrou:
            deja_ouverte = self._imap is not None
            try:
                return self._lire_avec_session(self._session(), chemin, boite, validite, uid)
            except (imaplib.IMAP4.error, OSError):
                self._fermer_sans_verrou()
                if not deja_ouverte:
                    raise
                return self._lire_avec_session(self._session(), chemin, boite, validite, uid)

    # --- Contrat Connecteur ----------------------------------------------------------------

    def type_document(self, chemin: str) -> str:
        return TYPE_COURRIEL

    async def lister(self) -> AsyncIterator[str]:
        try:
            for chemin in sorted(await asyncio.to_thread(self._inventaire)):
                yield chemin
        finally:
            await asyncio.to_thread(self.fermer)

    async def lire(self, chemin: str) -> bytes:
        return await asyncio.to_thread(self._lire, chemin)

    async def detecter_changements(self) -> AsyncIterator[tuple[str, str]]:
        try:
            presents = await asyncio.to_thread(self._inventaire)
            for chemin in sorted(presents - set(self.etat)):
                self.etat[chemin] = "1"
                yield chemin, CREE
            for chemin in sorted(set(self.etat) - presents):
                del self.etat[chemin]
                yield chemin, SUPPRIME
        finally:
            await asyncio.to_thread(self.fermer)


# --- Message → Markdown -----------------------------------------------------------------------


def _texte_du_message(message: EmailMessage) -> str:
    from estran.modules.rag.extraction import html_vers_markdown

    corps = message.get_body(preferencelist=("plain", "html"))
    if corps is None:
        return ""
    try:
        contenu = corps.get_content()
    except (LookupError, UnicodeDecodeError):
        charge = corps.get_payload(decode=True)
        contenu = charge.decode("utf-8", "replace") if isinstance(charge, bytes) else ""
    if corps.get_content_type() == "text/html":
        return html_vers_markdown(str(contenu))
    return str(contenu).replace("\r\n", "\n").strip() + "\n"


def _pieces_jointes(message: EmailMessage) -> Iterable[str]:
    for partie in message.iter_attachments():
        nom = partie.get_filename()
        if nom:
            yield str(nom)


def courriel_vers_markdown(contenu: bytes) -> str:
    """Un message RFC 5322 en Markdown : en-têtes utiles, texte, pièces jointes nommées."""
    message = email.message_from_bytes(contenu, policy=email.policy.default)
    assert isinstance(message, EmailMessage)
    objet = str(message.get("Subject", "") or "(sans objet)").strip()
    lignes = [f"# {objet}", ""]
    for entete, libelle in (("From", "De"), ("To", "À"), ("Cc", "Copie"), ("Date", "Date")):
        valeur = message.get(entete)
        if valeur:
            lignes.append(f"- {libelle} : {str(valeur).strip()}")
    lignes += ["", _texte_du_message(message).strip()]
    pieces = list(_pieces_jointes(message))
    if pieces:
        lignes += ["", "## Pièces jointes", "", *(f"- {nom}" for nom in pieces)]
    return "\n".join(lignes).strip() + "\n"

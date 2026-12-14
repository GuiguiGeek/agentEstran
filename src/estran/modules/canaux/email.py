"""Canal e-mail de secours (EF-HUM-06), bibliothèque standard seulement (smtplib, imaplib).

- Envoi par SMTP (TLS direct ou STARTTLS) à chaque adresse autorisée.
- Demande d'approbation : objet ``[Estran] Approbation <demande>`` ; le propriétaire répond
  en commençant le message par APPROUVER, REFUSER (motif sur la suite) ou MODIFIER (consigne).
- Réception : relève IMAP des messages non lus, à intervalle fixe. Un message n'est retenu
  que si l'expéditeur est dans la liste blanche ET que l'en-tête ``Authentication-Results``
  posé par le serveur de réception indique ``dkim=pass`` ou ``spf=pass`` (ET-SEC-08) : une
  adresse d'expéditeur se falsifie, une signature vérifiée non.
"""

from __future__ import annotations

import asyncio
import email
import email.policy
import imaplib
import re
import smtplib
import ssl
from collections.abc import AsyncIterator, Sequence
from email.message import EmailMessage
from email.utils import parseaddr
from typing import ClassVar

from estran.core.controle import decrire_demande
from estran.core.evenements import signaler
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import (
    DemandeApprobation,
    MessageEntrant,
    ReponseApprobation,
    StatutEvenement,
)

__all__ = ["CanalEmail", "authentifie", "lire_reponse"]

_OBJET_DEMANDE = re.compile(r"\[Estran\] Approbation ([0-9A-HJKMNP-TV-Z]{26})", re.IGNORECASE)
_MOTS = {
    "APPROUVER": ReponseApprobation.APPROUVEE,
    "REFUSER": ReponseApprobation.REFUSEE,
    "MODIFIER": ReponseApprobation.MODIFIEE,
}


def authentifie(entetes: Sequence[str], domaine: str) -> bool:
    """Vrai si un en-tête ``Authentication-Results`` valide DKIM ou SPF pour ``domaine``."""
    for entete in entetes:
        texte = " ".join(entete.split()).lower()
        for mecanisme in ("dkim", "spf"):
            for trouve in re.finditer(rf"{mecanisme}=pass([^;]*)", texte):
                # Le domaine vérifié doit être celui de l'expéditeur (header.d, smtp.mailfrom).
                if re.search(rf"[=@]{re.escape(domaine.lower())}(?![\w.-])", trouve.group(1)):
                    return True
    return False


def lire_reponse(texte: str) -> tuple[ReponseApprobation | None, str]:
    """Première ligne non vide : APPROUVER, REFUSER ou MODIFIER, puis le commentaire."""
    lignes = [ligne.strip() for ligne in texte.splitlines()]
    lignes = [ligne for ligne in lignes if ligne and not ligne.startswith(">")]
    if not lignes:
        return None, ""
    premier, _, reste = lignes[0].partition(" ")
    reponse = _MOTS.get(premier.upper().strip(".:!"))
    if reponse is None:
        return None, ""
    commentaire = " ".join([reste.strip(), *lignes[1:5]]).strip()
    return reponse, commentaire


def _corps(message: email.message.Message) -> str:
    if isinstance(message, EmailMessage):
        partie = message.get_body(preferencelist=("plain",))
        if partie is not None:
            contenu = partie.get_content()
            return contenu if isinstance(contenu, str) else ""
    return ""


class CanalEmail:
    __contrats_implementes__: ClassVar[dict[str, str]] = {"Canal": "0.2.0"}

    def __init__(
        self,
        *,
        adresse: str,
        mot_de_passe: str,
        adresses_autorisees: Sequence[str],
        smtp_hote: str,
        smtp_port: int = 465,
        smtp_starttls: bool = False,
        imap_hote: str | None = None,
        imap_port: int = 993,
        utilisateur: str | None = None,
        intervalle_releve_s: float = 60.0,
        exiger_authentification: bool = True,
    ) -> None:
        if not adresse or not smtp_hote:
            raise ErreurConfiguration("E-mail : adresse ou serveur SMTP absent.")
        if not adresses_autorisees:
            raise ErreurConfiguration(
                "E-mail : aucune adresse autorisée (canaux.email.adresses_autorisees)."
            )
        self._adresse = adresse
        self._mot_de_passe = mot_de_passe
        self._autorisees = frozenset(a.lower() for a in adresses_autorisees)
        self._smtp = (smtp_hote, smtp_port, smtp_starttls)
        self._imap = (imap_hote, imap_port) if imap_hote else None
        self._utilisateur = utilisateur or adresse
        self._intervalle = intervalle_releve_s
        self._exiger_authentification = exiger_authentification

    @property
    def nom(self) -> str:
        return "email"

    # --- Envoi ----------------------------------------------------------------------------

    def _envoyer_sync(self, objet: str, texte: str) -> None:
        hote, port, starttls = self._smtp
        contexte = ssl.create_default_context()
        message = EmailMessage()
        message["From"] = self._adresse
        message["To"] = ", ".join(sorted(self._autorisees))
        message["Subject"] = objet
        message.set_content(texte)
        try:
            if starttls:
                with smtplib.SMTP(hote, port, timeout=30) as serveur:
                    serveur.starttls(context=contexte)
                    serveur.login(self._utilisateur, self._mot_de_passe)
                    serveur.send_message(message)
            else:
                with smtplib.SMTP_SSL(hote, port, context=contexte, timeout=30) as serveur:
                    serveur.login(self._utilisateur, self._mot_de_passe)
                    serveur.send_message(message)
        except smtplib.SMTPAuthenticationError as exc:
            raise ErreurConfiguration(
                f"E-mail : identifiants SMTP refusés ({exc.smtp_code})."
            ) from None
        except (OSError, smtplib.SMTPException) as exc:
            raise ErreurTemporaire(f"E-mail : envoi impossible ({type(exc).__name__}).") from exc

    async def envoyer(self, texte: str) -> None:
        premiere = texte.strip().splitlines()[0] if texte.strip() else "Notification"
        await asyncio.to_thread(self._envoyer_sync, f"[Estran] {premiere[:80]}", texte)

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        texte = (
            decrire_demande(demande) + "\n\nRépondez à ce message en commençant par :\n"
            "APPROUVER\nREFUSER suivi du motif\nMODIFIER suivi de la consigne à suivre\n"
        )
        await asyncio.to_thread(self._envoyer_sync, f"[Estran] Approbation {demande.id}", texte)

    # --- Réception ------------------------------------------------------------------------

    def _relever_sync(self) -> list[MessageEntrant]:
        if self._imap is None:
            return []
        hote, port = self._imap
        recus: list[MessageEntrant] = []
        try:
            with imaplib.IMAP4_SSL(hote, port, ssl_context=ssl.create_default_context()) as boite:
                boite.login(self._utilisateur, self._mot_de_passe)
                boite.select("INBOX")
                _, donnees = boite.search(None, "UNSEEN")
                for numero in (donnees[0] or b"").split():
                    ident = numero.decode()
                    _, brut = boite.fetch(ident, "(BODY.PEEK[])")
                    contenu = brut[0][1] if brut and isinstance(brut[0], tuple) else None
                    if isinstance(contenu, bytes):
                        message = email.message_from_bytes(contenu, policy=email.policy.default)
                        entrant = self._lire(message)
                        if entrant is not None:
                            boite.store(ident, "+FLAGS", "\\Seen")
                            recus.append(entrant)
        except imaplib.IMAP4.error as exc:
            raise ErreurConfiguration(f"E-mail : relève IMAP refusée ({exc}).") from exc
        except OSError as exc:
            raise ErreurTemporaire(f"E-mail : relève impossible ({type(exc).__name__}).") from exc
        return recus

    def _lire(self, message: email.message.Message) -> MessageEntrant | None:
        expediteur = parseaddr(str(message.get("From", "")))[1].lower()
        domaine = expediteur.rpartition("@")[2]
        entetes = [str(e) for e in message.get_all("Authentication-Results") or []]
        if expediteur not in self._autorisees or (
            self._exiger_authentification and not authentifie(entetes[:1], domaine)
        ):
            signaler(
                "canal.refuse", canal=self.nom, auteur=expediteur, statut=StatutEvenement.ERREUR
            )
            return None
        corps = _corps(message)
        objet = str(message.get("Subject", ""))
        trouve = _OBJET_DEMANDE.search(objet)
        if trouve is not None:
            reponse, commentaire = lire_reponse(corps)
            if reponse is not None:
                return MessageEntrant(
                    canal=self.nom, auteur=expediteur, demande=trouve.group(1).upper(),
                    reponse=reponse, texte=commentaire,
                )  # fmt: skip
        texte = next((ligne.strip() for ligne in corps.splitlines() if ligne.strip()), "")
        if not texte:
            return None
        return MessageEntrant(canal=self.nom, auteur=expediteur, texte=texte)

    async def recevoir(self) -> AsyncIterator[MessageEntrant]:
        if self._imap is None:
            # Envoi seul : rien à relever, on attend sans fin.
            await asyncio.Event().wait()
        while True:
            for message in await asyncio.to_thread(self._relever_sync):
                yield message
            await asyncio.sleep(self._intervalle)

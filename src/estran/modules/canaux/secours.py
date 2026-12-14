"""Canal principal avec secours, et assemblage des canaux depuis ``estran.yaml``."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Sequence
from typing import ClassVar

from estran.core.config import ConfigCanaux
from estran.core.evenements import signaler
from estran.interfaces.communication import Canal
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.types import DemandeApprobation, MessageEntrant, StatutEvenement

__all__ = ["CanalSecours", "assembler_canal", "lire_secret"]


def lire_secret(nom: str) -> str | None:
    """Valeur d'un secret dans le coffre du processus (ET-SEC-01, ADR 0041) : variable
    d'environnement au nom en majuscules (``TELEGRAM_JETON``), trousseau, puis fichier."""
    from estran.modules.coffre import lire_secret as lire

    return lire(nom)


class CanalSecours:
    """Envoie par le premier canal qui répond, dans l'ordre ; reçoit de tous (EF-HUM-06)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Canal": "0.2.0"}

    def __init__(
        self,
        canaux: Sequence[Canal],
        *,
        delai_reconnexion_s: float = 2.0,
        delai_reconnexion_max_s: float = 60.0,
    ) -> None:
        if not canaux:
            raise ValueError("Au moins un canal est nécessaire.")
        self.canaux = list(canaux)
        self._delai_reconnexion_s = delai_reconnexion_s
        self._delai_reconnexion_max_s = delai_reconnexion_max_s

    @property
    def nom(self) -> str:
        return "+".join(c.nom for c in self.canaux)

    async def _premier(self, operation: str, *args: object) -> None:
        derniere: Exception | None = None
        for canal in self.canaux:
            try:
                await getattr(canal, operation)(*args)
                return
            except Exception as exc:
                derniere = exc
                signaler(
                    "canal.secours", canal=canal.nom, operation=operation,
                    statut=StatutEvenement.ERREUR, erreur=str(exc),
                )  # fmt: skip
        assert derniere is not None
        raise derniere

    async def envoyer(self, texte: str) -> None:
        await self._premier("envoyer", texte)

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        await self._premier("demander_approbation", demande)

    async def recevoir(self) -> AsyncIterator[MessageEntrant]:
        file: asyncio.Queue[MessageEntrant] = asyncio.Queue()

        async def relayer(canal: Canal) -> None:
            delai = self._delai_reconnexion_s
            while True:
                try:
                    async for message in canal.recevoir():
                        delai = self._delai_reconnexion_s
                        await file.put(message)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    signaler(
                        "canal.recevoir",
                        canal=canal.nom,
                        statut=StatutEvenement.ERREUR,
                        erreur=str(exc),
                    )
                await asyncio.sleep(delai)
                delai = min(delai * 2, self._delai_reconnexion_max_s)

        taches = [asyncio.create_task(relayer(c)) for c in self.canaux]
        try:
            while True:
                yield await file.get()
        finally:
            for tache in taches:
                tache.cancel()
            for tache in taches:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await tache


def assembler_canal(config: ConfigCanaux) -> list[Canal]:
    """Canaux actifs dans l'ordre de secours : Telegram, puis e-mail.

    Un canal actif mais mal configuré (secret absent…) est écarté avec un événement en
    erreur, pour ne pas empêcher l'agent de démarrer.
    """
    from estran.modules.canaux.email import CanalEmail
    from estran.modules.canaux.telegram import CanalTelegram

    canaux: list[Canal] = []
    if config.telegram.actif:
        try:
            canaux.append(
                CanalTelegram(
                    lire_secret(config.telegram.secret_jeton) or "",
                    config.telegram.utilisateurs_autorises,
                )
            )
        except ErreurConfiguration as exc:
            signaler("canal.configuration", canal="telegram", statut=StatutEvenement.ERREUR,
                     erreur=str(exc))  # fmt: skip
    if config.email.actif:
        e = config.email
        try:
            canaux.append(
                CanalEmail(
                    adresse=e.adresse, mot_de_passe=lire_secret(e.secret_mot_de_passe) or "",
                    adresses_autorisees=e.adresses_autorisees, smtp_hote=e.smtp_hote,
                    smtp_port=e.smtp_port, smtp_starttls=e.smtp_starttls,
                    imap_hote=e.imap_hote, imap_port=e.imap_port, utilisateur=e.utilisateur,
                    intervalle_releve_s=e.intervalle_releve_s,
                    exiger_authentification=e.exiger_authentification,
                )
            )  # fmt: skip
        except ErreurConfiguration as exc:
            signaler("canal.configuration", canal="email", statut=StatutEvenement.ERREUR,
                     erreur=str(exc))  # fmt: skip
    return canaux

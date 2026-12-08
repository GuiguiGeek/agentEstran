"""Canal Telegram par l'API Bot (gratuite), sans bibliothèque tierce : ``httpx`` suffit.

- Envoi : ``sendMessage`` à chaque utilisateur autorisé (conversation privée avec le bot).
- Approbation : message avec trois boutons (Approuver, Refuser, Modifier) dont la donnée
  de rappel est ``ap:<demande>:<a|r|m>`` (64 octets au plus, une ULID en fait 26).
- Réception : relève longue (``getUpdates``) ; seuls les identifiants d'utilisateurs de la
  liste blanche sont écoutés (EF-HUM-10, ET-SEC-08), les autres sont ignorés et signalés.
  Une seule relève par jeton : c'est le superviseur qui l'assure.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Sequence
from typing import Any, ClassVar

import httpx

from estran.core.controle import decrire_demande
from estran.core.evenements import signaler
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import (
    DemandeApprobation,
    MessageEntrant,
    ReponseApprobation,
    StatutEvenement,
)

__all__ = ["CanalTelegram"]

API = "https://api.telegram.org"
LONGUEUR_MAX = 4000  # sous la limite de 4096 caractères d'un message
ATTENTE_RELEVE_S = 50

_CODES = {"a": ReponseApprobation.APPROUVEE, "r": ReponseApprobation.REFUSEE,
          "m": ReponseApprobation.MODIFIEE}  # fmt: skip


def decouper(texte: str, longueur: int = LONGUEUR_MAX) -> list[str]:
    """Découpe un texte long en messages, de préférence aux fins de ligne."""
    morceaux: list[str] = []
    while len(texte) > longueur:
        coupe = texte.rfind("\n", 0, longueur)
        if coupe <= 0:
            coupe = longueur
        morceaux.append(texte[:coupe])
        texte = texte[coupe:].lstrip("\n")
    morceaux.append(texte)
    return morceaux


class CanalTelegram:
    __contrats_implementes__: ClassVar[dict[str, str]] = {"Canal": "0.2.0"}

    def __init__(
        self,
        jeton: str,
        utilisateurs_autorises: Sequence[int],
        *,
        client: httpx.AsyncClient | None = None,
        api: str = API,
        attente_releve_s: int = ATTENTE_RELEVE_S,
    ) -> None:
        if not jeton:
            raise ErreurConfiguration("Telegram : jeton du bot absent.")
        if not utilisateurs_autorises:
            raise ErreurConfiguration(
                "Telegram : aucun utilisateur autorisé (canaux.telegram.utilisateurs_autorises)."
            )
        self._jeton = jeton
        self._autorises = frozenset(int(u) for u in utilisateurs_autorises)
        self._client = client or httpx.AsyncClient(timeout=attente_releve_s + 15)
        self._api = api.rstrip("/")
        self._attente = attente_releve_s
        self._decalage: int | None = None

    @property
    def nom(self) -> str:
        return "telegram"

    async def fermer(self) -> None:
        await self._client.aclose()

    async def _appeler(self, methode: str, **parametres: Any) -> Any:
        url = f"{self._api}/bot{self._jeton}/{methode}"
        try:
            reponse = await self._client.post(url, json=parametres)
        except httpx.HTTPError as exc:
            # Le message d'erreur d'httpx contient l'URL, donc le jeton : on ne le reprend pas.
            raise ErreurTemporaire(f"Telegram injoignable ({type(exc).__name__}).") from None
        try:
            donnees = reponse.json()
        except ValueError:
            donnees = {}
        if reponse.status_code in (401, 404):
            raise ErreurConfiguration("Telegram : jeton du bot refusé.")
        if reponse.status_code >= 400 or not donnees.get("ok"):
            description = donnees.get("description", reponse.status_code)
            raise ErreurTemporaire(f"Telegram : {methode} refusé ({description}).")
        return donnees.get("result")

    # --- Envoi ----------------------------------------------------------------------------

    async def envoyer(self, texte: str) -> None:
        for utilisateur in sorted(self._autorises):
            for morceau in decouper(texte):
                await self._appeler("sendMessage", chat_id=utilisateur, text=morceau)

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        boutons = [
            [
                {"text": "Approuver", "callback_data": f"ap:{demande.id}:a"},
                {"text": "Refuser", "callback_data": f"ap:{demande.id}:r"},
                {"text": "Modifier", "callback_data": f"ap:{demande.id}:m"},
            ]
        ]
        texte = decouper(decrire_demande(demande))[0]
        for utilisateur in sorted(self._autorises):
            await self._appeler(
                "sendMessage", chat_id=utilisateur, text=texte,
                reply_markup={"inline_keyboard": boutons},
            )  # fmt: skip

    # --- Réception ------------------------------------------------------------------------

    async def recevoir(self) -> AsyncIterator[MessageEntrant]:
        while True:
            parametres: dict[str, Any] = {
                "timeout": self._attente,
                "allowed_updates": ["message", "callback_query"],
            }
            if self._decalage is not None:
                parametres["offset"] = self._decalage
            mises_a_jour = await self._appeler("getUpdates", **parametres)
            for maj in mises_a_jour or []:
                self._decalage = int(maj["update_id"]) + 1
                message = await self._lire(maj)
                if message is not None:
                    yield message

    async def _lire(self, maj: dict[str, Any]) -> MessageEntrant | None:
        rappel = maj.get("callback_query")
        source = rappel or maj.get("message") or {}
        auteur = (source.get("from") or {}).get("id")
        if auteur not in self._autorises:
            signaler(
                "canal.refuse", canal=self.nom, auteur=str(auteur),
                statut=StatutEvenement.ERREUR,
            )  # fmt: skip
            return None
        if rappel is not None:
            # Accuse réception du bouton (sinon le client affiche un sablier).
            with contextlib.suppress(ErreurTemporaire):
                await self._appeler("answerCallbackQuery", callback_query_id=rappel["id"])
            morceaux = str(rappel.get("data", "")).split(":")
            if len(morceaux) != 3 or morceaux[0] != "ap" or morceaux[2] not in _CODES:
                return None
            return MessageEntrant(
                canal=self.nom, auteur=str(auteur), demande=morceaux[1],
                reponse=_CODES[morceaux[2]],
                reference=str((rappel.get("message") or {}).get("message_id", "")) or None,
            )  # fmt: skip
        texte = source.get("text")
        if not isinstance(texte, str):
            return None
        return MessageEntrant(
            canal=self.nom, auteur=str(auteur), texte=texte,
            reference=str(source.get("message_id", "")) or None,
        )  # fmt: skip

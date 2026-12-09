"""Réception des webhooks : ``POST /webhooks/<declencheur>`` (étape 4.6, ADR 0025).

Petit serveur HTTP/1.1 sur ``asyncio`` (bibliothèque standard, aucune dépendance), lancé par
le superviseur quand ``webhooks.actif`` vaut vrai. Il écoute par défaut sur la boucle locale :
pour recevoir depuis Internet, passer par un mandataire inverse (Caddy, nginx) ou un tunnel.
L'API locale de l'interface (étape 1.8) pourra exposer la même route en appelant
:meth:`Planificateur.recevoir_webhook`.

Garde-fous : corps borné (``taille_max_ko``) et lu avec un délai, en-têtes bornés, signature
HMAC-SHA256 obligatoire (``X-Estran-Signature`` ou ``X-Hub-Signature-256``, format
``sha256=<hex>``), une requête par connexion. Réponses : 202 accepté, 401 signature, 404
déclencheur, 405 méthode, 411 longueur, 413 trop gros, 503 secret absent.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from estran.core.evenements import signaler
from estran.interfaces.erreurs import ErreurConfiguration, ErreurSecurite
from estran.interfaces.types import EntreePlanification, StatutEvenement

__all__ = ["ServeurWebhooks"]

Recevoir = Callable[[str, bytes, str | None], Awaitable[EntreePlanification]]

_RAISONS = {
    202: "Accepted", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found",
    405: "Method Not Allowed", 411: "Length Required", 413: "Content Too Large",
    503: "Service Unavailable",
}  # fmt: skip
ENTETES_MAX = 16 * 1024
DELAI_S = 10.0


class ServeurWebhooks:
    """Serveur HTTP minimal qui remet chaque webhook signé au planificateur."""

    def __init__(
        self, recevoir: Recevoir, *, hote: str = "127.0.0.1", port: int = 8766,
        taille_max: int = 256 * 1024,
    ) -> None:  # fmt: skip
        self._recevoir = recevoir
        self.hote = hote
        self.port = port
        self._taille_max = taille_max
        self._serveur: asyncio.Server | None = None

    async def demarrer(self) -> None:
        self._serveur = await asyncio.start_server(
            self._servir, self.hote, self.port, limit=ENTETES_MAX
        )
        socket = self._serveur.sockets[0] if self._serveur.sockets else None
        if socket is not None:
            self.port = int(socket.getsockname()[1])
        signaler("planification.webhooks", hote=self.hote, port=self.port)

    async def fermer(self) -> None:
        if self._serveur is not None:
            self._serveur.close()
            with contextlib.suppress(Exception):
                await self._serveur.wait_closed()
            self._serveur = None

    async def _servir(self, lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        try:
            code, corps = await asyncio.wait_for(self._traiter(lecteur), DELAI_S)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                ValueError, ConnectionError):  # fmt: skip
            code, corps = 400, {"erreur": "requête invalide"}
        try:
            contenu = json.dumps(corps, ensure_ascii=False).encode()
            ecrivain.write(
                f"HTTP/1.1 {code} {_RAISONS.get(code, '')}\r\n"
                "Content-Type: application/json; charset=utf-8\r\n"
                f"Content-Length: {len(contenu)}\r\nConnection: close\r\n\r\n".encode()
                + contenu
            )
            await ecrivain.drain()
        except ConnectionError:
            pass
        finally:
            ecrivain.close()
            with contextlib.suppress(Exception):
                await ecrivain.wait_closed()

    async def _traiter(self, lecteur: asyncio.StreamReader) -> tuple[int, dict[str, Any]]:
        ligne = (await lecteur.readline()).decode("latin-1").strip()
        methode, _, reste = ligne.partition(" ")
        chemin = reste.rpartition(" ")[0] or reste
        entetes: dict[str, str] = {}
        taille = 0
        while True:
            brut = await lecteur.readline()
            taille += len(brut)
            if taille > ENTETES_MAX:
                raise ValueError("en-têtes trop longs")
            texte = brut.decode("latin-1").strip()
            if not texte:
                break
            cle, _, valeur = texte.partition(":")
            entetes[cle.strip().lower()] = valeur.strip()
        prefixe = "/webhooks/"
        if not chemin.startswith(prefixe):
            return 404, {"erreur": "route inconnue"}
        nom = chemin[len(prefixe) :].split("?")[0].strip("/")
        if methode != "POST":
            return 405, {"erreur": "POST attendu"}
        if "content-length" not in entetes:
            return 411, {"erreur": "Content-Length attendu"}
        longueur = int(entetes["content-length"])
        if longueur < 0 or longueur > self._taille_max:
            return 413, {"erreur": f"corps limité à {self._taille_max} octets"}
        corps = await lecteur.readexactly(longueur)
        signature = entetes.get("x-estran-signature") or entetes.get("x-hub-signature-256")
        try:
            entree = await self._recevoir(nom, corps, signature)
        except ErreurSecurite:
            return 401, {"erreur": "signature absente ou invalide"}
        except ErreurConfiguration as exc:
            code = 503 if "Secret" in str(exc) else 404
            return code, {"erreur": str(exc)}
        except Exception as exc:  # le serveur ne tombe pas pour une requête
            signaler("planification.webhook", statut=StatutEvenement.ERREUR, erreur=repr(exc))
            return 503, {"erreur": "indisponible"}
        return 202, {"entree": entree.id}

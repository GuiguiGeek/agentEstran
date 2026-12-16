"""Mandataire HTTP filtrant : la liste blanche de domaines du bac à sable (ET-SBX-02).

Accepte ``CONNECT hote:port`` (HTTPS, contenu chiffré de bout en bout, non inspecté) et les
requêtes HTTP en adresse absolue, seulement vers un domaine de la liste et seulement avec le
jeton de l'exécution (``Proxy-Authorization: Basic``) : un autre programme de la machine ou
du réseau local ne peut pas s'en servir. Les adresses privées, locales et de bouclage sont
toujours refusées, même derrière un domaine autorisé (l'API locale d'Estran en fait partie).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import secrets
import socket
from collections.abc import Iterable, Sequence
from urllib.parse import urlsplit

from estran.core.bac_a_sable import domaine_autorise
from estran.core.evenements import signaler
from estran.interfaces.types import StatutEvenement

__all__ = ["PORTS_AUTORISES", "MandataireFiltrant", "adresse_publique"]

_TAILLE_ENTETE_MAX = 64 * 1024
PORTS_AUTORISES = frozenset({80, 443})


def _analyser_connect(cible: str) -> tuple[str, int] | None:
    """Analyse la cible d'un ``CONNECT`` (``hote:port``, ``hote`` ou ``[ipv6]:port``)."""
    cible = cible.strip()
    if not cible:
        return None
    if cible.startswith("["):
        fin = cible.find("]")
        if fin == -1:
            return None
        hote = cible[1:fin]
        reste = cible[fin + 1 :]
        if not reste:
            port = 443
        elif reste.startswith(":") and reste[1:].isdigit():
            port = int(reste[1:])
        else:
            return None
    elif ":" in cible:
        hote, _, port_texte = cible.rpartition(":")
        if not hote or not port_texte.isdigit():
            return None
        port = int(port_texte)
    else:
        hote, port = cible, 443
    if not hote or not (1 <= port <= 65535):
        return None
    return hote, port


def adresse_publique(adresse: str) -> bool:
    ip = ipaddress.ip_address(adresse)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class MandataireFiltrant:
    """Un mandataire par exécution (ou par bac), arrêté avec lui."""

    UTILISATEUR = "estran"

    def __init__(
        self,
        domaines: Sequence[str],
        hote: str = "127.0.0.1",
        *,
        ports_autorises: Iterable[int] | None = None,
    ) -> None:
        self.domaines = list(domaines)
        self.hote = hote
        self.ports_autorises = (
            frozenset(ports_autorises) if ports_autorises is not None else PORTS_AUTORISES
        )
        self.jeton = secrets.token_urlsafe(24)
        self.port = 0
        self._serveur: asyncio.Server | None = None
        self._taches: set[asyncio.Task[None]] = set()

    async def demarrer(self, socket_unix: str | None = None) -> None:
        """Écoute sur ``hote`` (port libre) ou, sous Linux, sur une socket Unix : un bac sans
        réseau (bubblewrap) l'atteint par un relais interne."""
        if socket_unix is not None:
            self._serveur = await asyncio.start_unix_server(self._client, socket_unix)
            return
        self._serveur = await asyncio.start_server(self._client, self.hote, 0)
        self.port = int(self._serveur.sockets[0].getsockname()[1])

    async def arreter(self) -> None:
        if self._serveur is not None:
            self._serveur.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._serveur.wait_closed(), 2)
            self._serveur = None
        for tache in list(self._taches):
            tache.cancel()

    def url(self, hote_vu: str | None = None, port_vu: int | None = None) -> str:
        """Adresse à mettre dans ``HTTP(S)_PROXY`` (jeton compris)."""
        hote, port = hote_vu or self.hote, port_vu or self.port
        return f"http://{self.UTILISATEUR}:{self.jeton}@{hote}:{port}"

    def variables(self, hote_vu: str | None = None, port_vu: int | None = None) -> dict[str, str]:
        url = self.url(hote_vu, port_vu)
        return {
            "HTTP_PROXY": url, "HTTPS_PROXY": url, "http_proxy": url, "https_proxy": url,
            "ALL_PROXY": url, "NO_PROXY": "", "no_proxy": "",
        }  # fmt: skip

    # --- Connexions ------------------------------------------------------------------------

    async def _client(self, lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        tache = asyncio.current_task()
        if tache is not None:
            self._taches.add(tache)
        try:
            await self._servir(lecteur, ecrivain)
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            if tache is not None:
                self._taches.discard(tache)
            with contextlib.suppress(Exception):
                ecrivain.close()

    async def _servir(self, lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        entete = await asyncio.wait_for(lecteur.readuntil(b"\r\n\r\n"), 30)
        if len(entete) > _TAILLE_ENTETE_MAX:
            return await self._repondre(ecrivain, 431, "En-tête trop long")
        lignes = entete.decode("latin-1").split("\r\n")
        try:
            methode, cible, version = lignes[0].split(" ", 2)
        except ValueError:
            return await self._repondre(ecrivain, 400, "Requête illisible")
        champs = {}
        for ligne in lignes[1:]:
            if ":" in ligne:
                nom, valeur = ligne.split(":", 1)
                champs[nom.strip().lower()] = valeur.strip()
        if not self._authentifie(champs.get("proxy-authorization", "")):
            return await self._repondre(
                ecrivain, 407, "Authentification requise",
                'Proxy-Authenticate: Basic realm="estran"\r\n',
            )  # fmt: skip
        if methode.upper() == "CONNECT":
            analyse = _analyser_connect(cible)
            if analyse is None:
                return await self._repondre(ecrivain, 400, "Cible CONNECT invalide")
            hote, port = analyse
        else:
            morceaux = urlsplit(cible)
            if morceaux.scheme != "http" or not morceaux.hostname:
                return await self._repondre(ecrivain, 400, "Adresse absolue http:// attendue")
            hote, port = morceaux.hostname, morceaux.port or 80
        if port not in self.ports_autorises:
            signaler("bac.reseau_refuse", hote=hote, port=port, statut=StatutEvenement.ERREUR)
            permis = ", ".join(str(p) for p in sorted(self.ports_autorises))
            return await self._repondre(
                ecrivain, 403,
                f"Port non autorisé : {port} (permis : {permis} ; réglage "
                "bac_a_sable.ports de config/outils.yaml)",
            )  # fmt: skip
        if not domaine_autorise(hote, self.domaines):
            signaler("bac.reseau_refuse", hote=hote, statut=StatutEvenement.ERREUR)
            return await self._repondre(ecrivain, 403, f"Domaine non autorisé : {hote}")
        adresse = await self._resoudre(hote, port)
        if adresse is None:
            return await self._repondre(
                ecrivain, 403, f"Adresse non publique ou introuvable : {hote}"
            )
        try:
            amont_l, amont_e = await asyncio.wait_for(asyncio.open_connection(adresse, port), 30)
        except (OSError, TimeoutError):
            return await self._repondre(ecrivain, 502, "Serveur injoignable")
        signaler("bac.reseau", hote=hote, port=port)
        if methode.upper() == "CONNECT":
            ecrivain.write(f"{version} 200 Connection established\r\n\r\n".encode())
            await ecrivain.drain()
        else:
            morceaux = urlsplit(cible)
            chemin = morceaux.path or "/"
            if morceaux.query:
                chemin += "?" + morceaux.query
            garder = [
                ligne for ligne in lignes[1:]
                if ligne and not ligne.lower().startswith(("proxy-", "connection:"))
            ]  # fmt: skip
            requete = "\r\n".join([f"{methode} {chemin} {version}", *garder, "Connection: close"])
            amont_e.write(requete.encode("latin-1") + b"\r\n\r\n")
            await amont_e.drain()
        await asyncio.gather(
            self._relayer(lecteur, amont_e), self._relayer(amont_l, ecrivain),
            return_exceptions=True,
        )  # fmt: skip

    def _authentifie(self, valeur: str) -> bool:
        schema, _, code = valeur.partition(" ")
        if schema.lower() != "basic":
            return False
        try:
            utilisateur, _, mot = base64.b64decode(code.strip()).decode().partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return utilisateur == self.UTILISATEUR and secrets.compare_digest(mot, self.jeton)

    @staticmethod
    async def _resoudre(hote: str, port: int) -> str | None:
        """Première adresse publique de l'hôte ; ``None`` si toutes sont privées."""
        boucle = asyncio.get_running_loop()
        try:
            infos = await boucle.getaddrinfo(hote, port, type=socket.SOCK_STREAM)
        except OSError:
            return None
        adresses = [str(info[4][0]) for info in infos]
        if not adresses or not all(adresse_publique(a) for a in adresses):
            return None
        return adresses[0]

    @staticmethod
    async def _relayer(source: asyncio.StreamReader, destination: asyncio.StreamWriter) -> None:
        try:
            while bloc := await source.read(65536):
                destination.write(bloc)
                await destination.drain()
        finally:
            with contextlib.suppress(Exception):
                destination.close()

    @staticmethod
    async def _repondre(
        ecrivain: asyncio.StreamWriter, code: int, texte: str, extra: str = ""
    ) -> None:
        corps = texte.encode()
        ecrivain.write(
            f"HTTP/1.1 {code} {texte}\r\n{extra}Content-Length: {len(corps)}\r\n"
            "Connection: close\r\n\r\n".encode("latin-1", errors="replace")
            + corps
        )
        with contextlib.suppress(ConnectionError):
            await ecrivain.drain()

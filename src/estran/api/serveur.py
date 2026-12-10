"""Lancement du serveur HTTP de l'API locale (Uvicorn).

- interface de bouclage obligatoire tant que l'authentification n'existe pas (ET-SEC-06) ;
- port préféré, ou un port libre s'il est occupé (ET-PLT-04) : la socket est ouverte ici et
  remise à Uvicorn, sans course entre le choix du port et son ouverture ;
- adresse publiée dans ``<racine>/interface.json`` pour l'application de bureau et la CLI,
  avec le jeton de l'application de bureau dans ``<racine>/bureau.jeton`` (ADR 0044).
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI

from estran.api.bureau import ecrire_jeton
from estran.interfaces.erreurs import ErreurConfiguration

__all__ = ["NOM_ADRESSE", "ServeurApi", "ouvrir_socket", "verifier_hote"]

NOM_ADRESSE = "interface.json"


def verifier_hote(hote: str) -> None:
    """Refuse toute adresse qui n'est pas de bouclage (pas d'authentification avant le lot 5)."""
    if hote == "localhost":
        return
    try:
        bouclage = ipaddress.ip_address(hote).is_loopback
    except ValueError:
        bouclage = False
    if not bouclage:
        raise ErreurConfiguration(
            f"api.hote = {hote} : l'API locale n'écoute que sur l'interface de bouclage "
            "(127.0.0.1) tant que l'authentification et HTTPS ne sont pas en place (ET-SEC-06)."
        )


def ouvrir_socket(hote: str, port: int, *, reseau: bool = False) -> socket.socket:
    """Socket à l'écoute sur ``port``, ou sur un port libre si celui-ci est pris.

    ``reseau`` : écoute permise hors bouclage, réservée à l'assistant de premier lancement
    d'une installation sans écran (code à usage unique, ADR 0043).
    """
    if not reseau:
        verifier_hote(hote)
    adresse = "127.0.0.1" if hote == "localhost" else hote
    famille = socket.AF_INET6 if ":" in adresse else socket.AF_INET
    for essai in (port, 0) if port else (0,):
        sock = socket.socket(famille, socket.SOCK_STREAM)
        if os.name != "nt":
            # Sous Windows, SO_REUSEADDR permettrait de voler un port déjà pris.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((adresse, essai))
        except OSError:
            sock.close()
            continue
        sock.listen(128)
        sock.setblocking(False)
        return sock
    raise OSError(f"Aucun port libre sur {adresse}")


class _UvicornSansSignaux(uvicorn.Server):
    """Dans le superviseur, les signaux restent à lui : Uvicorn ne doit pas les capter."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class ServeurApi:
    """Serveur de l'API sur une socket déjà ouverte."""

    def __init__(
        self,
        app: FastAPI,
        sock: socket.socket,
        *,
        capter_signaux: bool = True,
        fichier_adresse: Path | None = None,
        jeton_bureau: str | None = None,
    ) -> None:
        self._sock = sock
        self._fichier_adresse = fichier_adresse
        self._jeton_bureau = jeton_bureau
        # log_config=None : uvicorn passe par la journalisation d'Estran (ADR 0054).
        config = uvicorn.Config(
            app, log_level="warning", lifespan="off", access_log=False, log_config=None
        )
        classe = uvicorn.Server if capter_signaux else _UvicornSansSignaux
        self._serveur = classe(config)

    @property
    def url(self) -> str:
        hote, port = self._sock.getsockname()[:2]
        hote = f"[{hote}]" if ":" in hote else hote
        return f"http://{hote}:{port}/"

    async def servir(self) -> None:
        self._publier({"url": self.url, "pid": os.getpid()})
        try:
            await self._serveur.serve(sockets=[self._sock])
        finally:
            self._publier(None)
            self._sock.close()

    def arreter(self) -> None:
        self._serveur.should_exit = True

    def _publier(self, contenu: dict[str, Any] | None) -> None:
        if self._fichier_adresse is None:
            return
        if self._jeton_bureau is not None:
            # Jeton d'abord, adresse ensuite : l'application de bureau qui voit l'adresse
            # trouve toujours le jeton qui va avec (ADR 0044).
            ecrire_jeton(
                self._fichier_adresse.parent, self._jeton_bureau if contenu is not None else None
            )
        with contextlib.suppress(OSError):
            if contenu is None:
                self._fichier_adresse.unlink(missing_ok=True)
            else:
                self._fichier_adresse.write_text(
                    json.dumps(contenu, ensure_ascii=False) + "\n", encoding="utf-8"
                )

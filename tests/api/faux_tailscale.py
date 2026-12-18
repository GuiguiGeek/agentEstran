"""Faux ``tailscale`` des tests de l'accès depuis le téléphone (ADR 0097)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from typing import Any

NOM = "estran.marees.ts.net"


class FauxTailscale:
    """Simule ``tailscale`` : état, configuration ``serve`` et commandes reçues."""

    def __init__(self, *, backend: str = "Running", https: bool = True) -> None:
        self.backend = backend
        self.https = https
        self.serve: dict[str, Any] = {}
        self.commandes: list[list[str]] = []
        self.refuser_serve = ""

    def __call__(self, arguments: Sequence[str], delai: float) -> subprocess.CompletedProcess[str]:
        args = list(arguments[1:])
        self.commandes.append(args)

        def ok(sortie: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(list(arguments), 0, sortie, "")

        if args == ["status", "--json"]:
            return ok(
                json.dumps(
                    {
                        "BackendState": self.backend,
                        "AuthURL": "https://login.tailscale.com/a/abc"
                        if self.backend == "NeedsLogin"
                        else "",
                        "Self": {"DNSName": NOM + ".", "TailscaleIPs": ["100.64.0.7"]},
                        "CertDomains": [NOM] if self.https else [],
                        "CurrentTailnet": {"Name": "marees"},
                    }
                )
            )
        if args == ["serve", "status", "--json"]:
            return ok(json.dumps(self.serve))
        if args[:4] == ["serve", "--bg", "--yes", "--https=443"]:
            assert "funnel" not in args
            if self.refuser_serve:
                return subprocess.CompletedProcess(list(arguments), 1, "", self.refuser_serve)
            self.publier(args[4])
            return ok()
        if args == ["serve", "--yes", "--https=443", "off"]:
            self.serve = {}
            return ok()
        raise AssertionError(f"commande inattendue : {args}")

    def publier(self, cible: str, *, funnel: bool = False) -> None:
        self.serve = {
            "TCP": {"443": {"HTTPS": True}},
            "Web": {f"{NOM}:443": {"Handlers": {"/": {"Proxy": cible}}}},
        }
        if funnel:
            self.serve["AllowFunnel"] = {f"{NOM}:443": True}

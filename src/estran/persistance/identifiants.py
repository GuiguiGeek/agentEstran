"""Identifiants ULID (spécifications techniques, section 5.1).

Un ULID fait 26 caractères en base 32 de Crockford : 48 bits d'horodatage en millisecondes
puis 80 bits aléatoires. Il est triable dans le temps et unique sans coordination entre
machines, ce qui permet de fusionner des données venues de plusieurs installations.

Le générateur est monotone : deux ULID créés dans la même milliseconde par le même processus
restent dans l'ordre de création (la partie aléatoire est incrémentée).
"""

from __future__ import annotations

import secrets
import threading
import time
from datetime import UTC, datetime

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LONGUEUR = 26
_MAX_ALEA = (1 << 80) - 1
_MAX_TEMPS = (1 << 48) - 1
_VALEURS = {c: i for i, c in enumerate(ALPHABET)}


def _encoder(valeur: int) -> str:
    caracteres = []
    for _ in range(LONGUEUR):
        caracteres.append(ALPHABET[valeur & 0x1F])
        valeur >>= 5
    return "".join(reversed(caracteres))


def _decoder(ulid: str) -> int:
    if len(ulid) != LONGUEUR:
        raise ValueError(f"ULID de longueur {len(ulid)} au lieu de {LONGUEUR} : {ulid!r}")
    valeur = 0
    for c in ulid.upper():
        try:
            valeur = (valeur << 5) | _VALEURS[c]
        except KeyError:
            raise ValueError(f"Caractère interdit dans un ULID : {c!r}") from None
    if valeur >> 128:
        raise ValueError(f"ULID hors limites : {ulid!r}")
    return valeur


class GenerateurUlid:
    """Générateur monotone et sûr entre fils d'exécution."""

    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self._dernier_temps = -1
        self._dernier_alea = 0

    def nouveau(self, temps_ms: int | None = None) -> str:
        with self._verrou:
            temps = time.time_ns() // 1_000_000 if temps_ms is None else temps_ms
            if not 0 <= temps <= _MAX_TEMPS:
                raise ValueError("Horodatage hors de la plage d'un ULID.")
            if temps <= self._dernier_temps:
                # Même milliseconde (ou horloge qui recule) : on incrémente pour rester trié.
                temps = self._dernier_temps
                alea = self._dernier_alea + 1
                if alea > _MAX_ALEA:
                    temps += 1
                    alea = secrets.randbits(80)
            else:
                alea = secrets.randbits(80)
            self._dernier_temps, self._dernier_alea = temps, alea
            return _encoder((temps << 80) | alea)


_GENERATEUR = GenerateurUlid()


def nouvel_ulid() -> str:
    """Renvoie un nouvel ULID, croissant au sein du processus."""
    return _GENERATEUR.nouveau()


def horodatage_ulid(ulid: str) -> datetime:
    """Date de création encodée dans un ULID (UTC, à la milliseconde)."""
    millisecondes = _decoder(ulid) >> 80
    return datetime.fromtimestamp(millisecondes / 1000, tz=UTC)


def est_ulid(valeur: str) -> bool:
    try:
        _decoder(valeur)
    except ValueError:
        return False
    return True

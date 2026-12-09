"""Authentification de l'interface web (EF-TDB-07, ET-SEC-07, ADR 0038).

- Un seul compte, le propriétaire : mot de passe d'au moins ``LONGUEUR_MIN`` caractères, haché
  en Argon2id (paramètres de RFC 9106, profil « faible mémoire » adapté au Raspberry Pi) dans
  ``<racine>/acces.json``, lisible par le seul propriétaire du fichier.
- Premier lancement : tant qu'aucun mot de passe n'existe, l'interface propose de le créer
  (l'API n'écoute que sur l'interface de bouclage, ET-SEC-06) ; ``estran interface
  mot-de-passe`` le crée ou le remplace depuis le terminal.
- Sessions : jeton aléatoire dans un cookie ``HttpOnly``, ``SameSite=Strict``, gardé en
  mémoire seulement (un redémarrage déconnecte) ; expiration après ``inactivite`` sans
  requête et au plus tard après ``duree_max``.
- Force brute : après ``ESSAIS_LIBRES`` échecs consécutifs, chaque essai attend un délai qui
  double (1 s, 2 s, 4 s… plafonné à ``BLOCAGE_MAX``) ; l'API répond 429 avec ``Retry-After``.
- Changer le mot de passe (ici ou dans le terminal) ferme toutes les autres sessions.

Les clés d'accès WebAuthn (recommandées par ET-SEC-07) sont reportées : elles demandent un
contexte sécurisé (HTTPS ou ``localhost``) et une bibliothèque de plus (ADR 0038).
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.profiles import RFC_9106_LOW_MEMORY

from estran.core.config import ConfigApi

__all__ = [
    "COOKIE",
    "LONGUEUR_MIN",
    "GardienAcces",
    "MotDePasseFaible",
    "TropDEssais",
    "definir_mot_de_passe",
    "gardien_pour",
]

COOKIE = "estran_session"
NOM_FICHIER = "acces.json"
LONGUEUR_MIN = 12
ESSAIS_LIBRES = 5
BLOCAGE_MAX = 15 * 60.0

_HACHEUR = PasswordHasher.from_parameters(RFC_9106_LOW_MEMORY)


class MotDePasseFaible(ValueError):
    """Mot de passe refusé (trop court, trop simple)."""


class TropDEssais(Exception):
    """Trop d'échecs récents : réessayer après ``attente`` secondes."""

    def __init__(self, attente: float) -> None:
        super().__init__(f"Trop d'essais : réessayez dans {int(attente) + 1} s.")
        self.attente = attente


def verifier_force(mot_de_passe: str) -> None:
    if len(mot_de_passe) < LONGUEUR_MIN:
        raise MotDePasseFaible(f"Au moins {LONGUEUR_MIN} caractères.")
    if len(set(mot_de_passe)) < 5:
        raise MotDePasseFaible("Trop peu de caractères différents.")


def definir_mot_de_passe(racine: Path, mot_de_passe: str) -> Path:
    """Crée ou remplace le mot de passe (fichier ``acces.json``, droits 600)."""
    verifier_force(mot_de_passe)
    chemin = racine / NOM_FICHIER
    racine.mkdir(parents=True, exist_ok=True)
    contenu = {
        "version": 1,
        "hash": _HACHEUR.hash(mot_de_passe),
        "modifie_le": datetime.now(UTC).isoformat(),
    }
    temporaire = chemin.with_suffix(".tmp")
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        json.dump(contenu, f)
    temporaire.replace(chemin)
    return chemin


@dataclass
class _Session:
    cree: float
    vue: float


class GardienAcces:
    """Mot de passe, sessions et limitation des essais, pour un processus d'API."""

    def __init__(
        self,
        racine: Path,
        *,
        inactivite_s: float = 2 * 3600,
        duree_max_s: float = 12 * 3600,
        horloge: Callable[[], float] = time.monotonic,
    ) -> None:
        self.chemin = racine / NOM_FICHIER
        self.inactivite_s = inactivite_s
        self.duree_max_s = duree_max_s
        self._horloge = horloge
        self._sessions: dict[str, _Session] = {}
        self._echecs = 0
        self._bloque_jusqu_a = 0.0
        self._verrou = threading.Lock()
        self._empreinte_fichier: tuple[float, int] | None = self._empreinte()

    # --- Mot de passe --------------------------------------------------------------------

    @property
    def configure(self) -> bool:
        return self._hash() is not None

    def _empreinte(self) -> tuple[float, int] | None:
        try:
            etat = self.chemin.stat()
        except OSError:
            return None
        return (etat.st_mtime, etat.st_size)

    def _hash(self) -> str | None:
        try:
            valeur = json.loads(self.chemin.read_text(encoding="utf-8")).get("hash")
        except (OSError, ValueError, AttributeError):
            return None
        return valeur if isinstance(valeur, str) else None

    def _surveiller_fichier(self) -> None:
        """Mot de passe changé hors de ce processus (terminal) : toutes les sessions tombent."""
        empreinte = self._empreinte()
        if empreinte != self._empreinte_fichier:
            self._empreinte_fichier = empreinte
            self._sessions.clear()

    def configurer(self, mot_de_passe: str) -> str:
        """Premier mot de passe ; ouvre une session. Refusé s'il en existe déjà un."""
        with self._verrou:
            if self.configure:
                raise PermissionError("Un mot de passe existe déjà.")
            definir_mot_de_passe(self.chemin.parent, mot_de_passe)
            self._empreinte_fichier = self._empreinte()
            return self._ouvrir()

    def changer(self, jeton: str | None, ancien: str, nouveau: str) -> str:
        """Change le mot de passe ; ferme les autres sessions et en ouvre une nouvelle."""
        if not self.valider(jeton):
            raise PermissionError("Session requise.")
        if not self._verifier(ancien):
            raise PermissionError("Mot de passe actuel incorrect.")
        with self._verrou:
            definir_mot_de_passe(self.chemin.parent, nouveau)
            self._empreinte_fichier = self._empreinte()
            self._sessions.clear()
            return self._ouvrir()

    # --- Sessions ------------------------------------------------------------------------

    def connecter(self, mot_de_passe: str) -> str:
        """Jeton de session si le mot de passe est bon ; ``PermissionError`` sinon."""
        if not self._verifier(mot_de_passe):
            raise PermissionError("Mot de passe incorrect.")
        with self._verrou:
            return self._ouvrir()

    def _verifier(self, mot_de_passe: str) -> bool:
        with self._verrou:
            maintenant = self._horloge()
            if maintenant < self._bloque_jusqu_a:
                raise TropDEssais(self._bloque_jusqu_a - maintenant)
            empreinte = self._hash()
        if empreinte is None:
            return False
        try:
            _HACHEUR.verify(empreinte, mot_de_passe)
            reussi = True
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            reussi = False
        with self._verrou:
            if reussi:
                self._echecs = 0
                return True
            self._echecs += 1
            if self._echecs >= ESSAIS_LIBRES:
                attente = min(BLOCAGE_MAX, 2.0 ** (self._echecs - ESSAIS_LIBRES))
                self._bloque_jusqu_a = self._horloge() + attente
            return False

    def _ouvrir(self) -> str:
        jeton = secrets.token_urlsafe(32)
        maintenant = self._horloge()
        self._sessions[jeton] = _Session(maintenant, maintenant)
        return jeton

    def valider(self, jeton: str | None) -> bool:
        """Session valide (et prolongée), ou non."""
        if not jeton:
            return False
        with self._verrou:
            self._surveiller_fichier()
            session = self._sessions.get(jeton)
            if session is None:
                return False
            maintenant = self._horloge()
            if (
                maintenant - session.vue > self.inactivite_s
                or maintenant - session.cree > self.duree_max_s
            ):
                del self._sessions[jeton]
                return False
            session.vue = maintenant
            return True

    def deconnecter(self, jeton: str | None) -> None:
        with self._verrou:
            self._sessions.pop(jeton or "", None)

    def duree_cookie(self) -> int:
        return int(self.duree_max_s)


def gardien_pour(config: ConfigApi, racine: Path) -> GardienAcces | None:
    """Le gardien de l'interface selon ``api:``, ou ``None`` si l'authentification est coupée."""
    if not config.authentification:
        return None
    return GardienAcces(
        racine,
        inactivite_s=config.session_inactivite_min * 60,
        duree_max_s=config.session_max_h * 3600,
    )

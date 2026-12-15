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

- Clés d'accès WebAuthn (ET-SEC-07, ADR 0050) : inscrites depuis une session ouverte, gardées
  dans ``acces.json`` (clé publique seulement), elles ouvrent une session sans mot de passe.
  Elles demandent un contexte sécurisé nommé : ``http://localhost`` ou HTTPS, pas une
  adresse IP. Changer le mot de passe garde les clés ; on les retire une à une.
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
from starlette.requests import Request

from estran.api.webauthn import (
    ALGORITHMES,
    ErreurWebAuthn,
    b64,
    de_b64,
    verifier_connexion,
    verifier_inscription,
)
from estran.core.config import ConfigApi

__all__ = [
    "COOKIE",
    "LONGUEUR_MIN",
    "GardienAcces",
    "MotDePasseFaible",
    "TropDEssais",
    "cookie_securise",
    "definir_mot_de_passe",
    "gardien_pour",
]

COOKIE = "estran_session"
NOM_FICHIER = "acces.json"
LONGUEUR_MIN = 12
ESSAIS_LIBRES = 5
BLOCAGE_MAX = 15 * 60.0

_HACHEUR = PasswordHasher.from_parameters(RFC_9106_LOW_MEMORY)
#: Durée de validité d'un défi WebAuthn.
DUREE_DEFI_S = 300.0
CLES_MAX = 20


class MotDePasseFaible(ValueError):
    """Mot de passe refusé (trop court, trop simple)."""


class TropDEssais(Exception):
    """Trop d'échecs récents : réessayer après ``attente`` secondes."""

    def __init__(self, attente: float) -> None:
        super().__init__(f"Trop d'essais : réessayez dans {int(attente) + 1} s.")
        self.attente = attente


def cookie_securise(request: Request) -> bool:
    """Drapeau ``Secure`` des cookies : posé dès que la page est servie en HTTPS (ADR 0080).

    En HTTP (accès local sur 127.0.0.1), un cookie ``Secure`` ne serait jamais renvoyé par le
    navigateur. En HTTPS (accès réseau, ADR 0053), il ne doit jamais partir en clair. Derrière
    un mandataire, uvicorn reprend ``X-Forwarded-Proto`` des seules adresses de confiance.
    """
    return request.url.scheme == "https"


def verifier_force(mot_de_passe: str) -> None:
    if len(mot_de_passe) < LONGUEUR_MIN:
        raise MotDePasseFaible(f"Au moins {LONGUEUR_MIN} caractères.")
    if len(set(mot_de_passe)) < 5:
        raise MotDePasseFaible("Trop peu de caractères différents.")


def _lire_acces(chemin: Path) -> dict[str, object]:
    try:
        contenu = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return contenu if isinstance(contenu, dict) else {}


def _ecrire_acces(chemin: Path, contenu: dict[str, object]) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(".tmp")
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        json.dump(contenu, f)
    temporaire.replace(chemin)


def definir_mot_de_passe(racine: Path, mot_de_passe: str) -> Path:
    """Crée ou remplace le mot de passe (fichier ``acces.json``, droits 600) ; les clés
    d'accès inscrites sont gardées."""
    verifier_force(mot_de_passe)
    chemin = racine / NOM_FICHIER
    contenu = {
        "version": 1,
        "hash": _HACHEUR.hash(mot_de_passe),
        "modifie_le": datetime.now(UTC).isoformat(),
        "cles": _lire_acces(chemin).get("cles", []),
    }
    _ecrire_acces(chemin, contenu)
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
        #: Défis WebAuthn en cours : défi → (échéance, nature).
        self._defis: dict[str, tuple[float, str]] = {}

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
        # Un changement du fichier venu d'ailleurs ferme les anciennes sessions, pas celle-ci.
        self._surveiller_fichier()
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

    # --- Clés d'accès WebAuthn (ADR 0050) --------------------------------------------------

    def _cles(self) -> list[dict[str, object]]:
        cles = _lire_acces(self.chemin).get("cles", [])
        return [c for c in cles if isinstance(c, dict)] if isinstance(cles, list) else []

    def _enregistrer_cles(self, cles: list[dict[str, object]]) -> None:
        contenu = _lire_acces(self.chemin)
        contenu["cles"] = cles
        _ecrire_acces(self.chemin, contenu)
        self._empreinte_fichier = self._empreinte()  # nos écritures ne ferment pas les sessions

    def cles(self) -> list[dict[str, object]]:
        """Clés inscrites, sans leur clé publique."""
        return [
            {k: c.get(k) for k in ("id", "nom", "cree_le", "derniere_utilisation")}
            for c in self._cles()
        ]

    def _nouveau_defi(self, nature: str) -> str:
        defi = b64(secrets.token_bytes(32))
        maintenant = self._horloge()
        with self._verrou:
            self._defis = {d: v for d, v in self._defis.items() if v[0] > maintenant}
            self._defis[defi] = (maintenant + DUREE_DEFI_S, nature)
        return defi

    def _consommer_defi(self, reponse: dict[str, object], nature: str) -> str:
        """Défi cité par la réponse, s'il a été émis ici pour cette cérémonie ; usage unique."""
        try:
            corps = reponse["response"]
            if not isinstance(corps, dict):
                raise TypeError
            client = json.loads(de_b64(str(corps["clientDataJSON"])))
            defi = str(client["challenge"])
        except (KeyError, TypeError, ValueError, ErreurWebAuthn) as exc:
            raise ErreurWebAuthn("réponse sans défi lisible") from exc
        with self._verrou:
            echeance, attendue = self._defis.pop(defi, (0.0, ""))
        if attendue != nature or echeance < self._horloge():
            raise ErreurWebAuthn("défi inconnu ou expiré : recommencez")
        return defi

    def options_inscription(self, jeton: str | None, rp_id: str) -> dict[str, object]:
        if not self.valider(jeton):
            raise PermissionError("Session requise.")
        return {
            "challenge": self._nouveau_defi("inscription"),
            "rp": {"id": rp_id, "name": "Estran"},
            "user": {"id": b64(b"estran-proprietaire"), "name": "proprietaire",
                     "displayName": "Propriétaire d'Estran"},
            "pubKeyCredParams": [{"type": "public-key", "alg": a} for a in ALGORITHMES],
            "excludeCredentials": [{"type": "public-key", "id": c["id"]} for c in self._cles()],
            "authenticatorSelection": {"residentKey": "preferred",
                                       "userVerification": "preferred"},
            "attestation": "none",
            "timeout": int(DUREE_DEFI_S * 1000),
        }  # fmt: skip

    def inscrire_cle(
        self, jeton: str | None, nom: str, reponse: dict[str, object], origine: str, rp_id: str
    ) -> dict[str, object]:
        if not self.valider(jeton):
            raise PermissionError("Session requise.")
        defi = self._consommer_defi(reponse, "inscription")
        cle = verifier_inscription(reponse, defi=defi, origine=origine, rp_id=rp_id)
        with self._verrou:
            cles = self._cles()
            if any(c.get("id") == cle.identifiant for c in cles):
                raise ErreurWebAuthn("cette clé est déjà inscrite")
            if len(cles) >= CLES_MAX:
                raise ErreurWebAuthn(f"{CLES_MAX} clés au plus : retirez-en une")
            nouvelle: dict[str, object] = {
                "id": cle.identifiant, "nom": nom.strip() or "Clé d'accès",
                "cle": cle.cle_cose, "compteur": cle.compteur, "rp_id": rp_id,
                "cree_le": datetime.now(UTC).isoformat(), "derniere_utilisation": None,
            }  # fmt: skip
            self._enregistrer_cles([*cles, nouvelle])
        return {k: nouvelle[k] for k in ("id", "nom", "cree_le")}

    def options_connexion(self, rp_id: str) -> dict[str, object]:
        cles = [c for c in self._cles() if c.get("rp_id") == rp_id]
        if not cles:
            raise ErreurWebAuthn("aucune clé d'accès inscrite pour cette adresse")
        return {
            "challenge": self._nouveau_defi("connexion"),
            "rpId": rp_id,
            "allowCredentials": [{"type": "public-key", "id": c["id"]} for c in cles],
            "userVerification": "preferred",
            "timeout": int(DUREE_DEFI_S * 1000),
        }

    def connecter_cle(self, reponse: dict[str, object], origine: str, rp_id: str) -> str:
        """Jeton de session si la clé signe le défi ; ``ErreurWebAuthn`` sinon."""
        with self._verrou:
            maintenant = self._horloge()
            if maintenant < self._bloque_jusqu_a:
                raise TropDEssais(self._bloque_jusqu_a - maintenant)
        defi = self._consommer_defi(reponse, "connexion")
        with self._verrou:
            cles = self._cles()
            cle = next((c for c in cles if c.get("id") == reponse.get("id")), None)
            if cle is None or cle.get("rp_id") != rp_id:
                raise ErreurWebAuthn("clé d'accès inconnue")
            compteur = verifier_connexion(
                reponse, defi=defi, origine=origine, rp_id=rp_id,
                cle_cose=str(cle["cle"]), compteur=int(str(cle.get("compteur") or 0)),
            )  # fmt: skip
            cle["compteur"] = compteur
            cle["derniere_utilisation"] = datetime.now(UTC).isoformat()
            self._enregistrer_cles(cles)
            self._echecs = 0
            return self._ouvrir()

    def retirer_cle(self, jeton: str | None, identifiant: str) -> bool:
        if not self.valider(jeton):
            raise PermissionError("Session requise.")
        with self._verrou:
            cles = self._cles()
            restantes = [c for c in cles if c.get("id") != identifiant]
            if len(restantes) == len(cles):
                return False
            self._enregistrer_cles(restantes)
            return True


def gardien_pour(config: ConfigApi, racine: Path) -> GardienAcces | None:
    """Le gardien de l'interface selon ``api:``, ou ``None`` si l'authentification est coupée."""
    if not config.authentification:
        return None
    return GardienAcces(
        racine,
        inactivite_s=config.session_inactivite_min * 60,
        duree_max_s=config.session_max_h * 3600,
    )

"""Jetons d'accès des programmes clients et cartes qu'ils ont créées (ADR 0096).

Deux fichiers sous la racine des données, lisibles par le seul propriétaire (droits 600),
comme ``acces.json`` :

- ``jetons_api.json`` : un jeton par programme client (script, domotique, autre machine).
  Seule l'**empreinte SHA-256** du jeton est gardée : le jeton n'est montré qu'une fois, à sa
  création. Chaque jeton vise **un agent** et un projet. Le retirer le révoque tout de suite.
- ``taches_api.json`` : cartes créées par chaque jeton (seul à pouvoir les suivre) et clé
  d'idempotence éventuelle. Bornée à ``TACHES_MAX`` entrées, les plus anciennes partent.

Un jeton tiré par :func:`secrets.token_urlsafe` porte 256 bits d'aléa : une empreinte SHA-256
sans sel suffit (rien à deviner par dictionnaire), et la comparaison passe par
:func:`hmac.compare_digest`.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

__all__ = [
    "DUREE_IDEMPOTENCE",
    "PREFIXE_JETON",
    "ConflitIdempotence",
    "JetonApi",
    "RegistreJetonsApi",
    "TacheApi",
]

NOM_JETONS = "jetons_api.json"
NOM_TACHES = "taches_api.json"
PREFIXE_JETON = "estran_"
JETONS_MAX = 50
TACHES_MAX = 2000
#: Une clé d'idempotence vaut 24 h.
DUREE_IDEMPOTENCE = timedelta(hours=24)
#: La date de dernière utilisation n'est réécrite qu'une fois par minute au plus.
ECRITURE_USAGE_S = 60.0
_CLE_IDEMPOTENCE = re.compile(r"^[\x21-\x7e]{1,255}$")


class ConflitIdempotence(Exception):
    """Clé d'idempotence déjà utilisée avec une autre demande."""


@dataclass
class JetonApi:
    id: str
    nom: str
    agent: str
    projet: str
    empreinte: str
    #: Début du jeton, pour le reconnaître dans la liste sans le révéler.
    debut: str
    cree_le: str
    derniere_utilisation: str | None = None

    def public(self) -> dict[str, Any]:
        donnees = asdict(self)
        del donnees["empreinte"]
        return donnees


@dataclass
class TacheApi:
    """Carte créée par un programme client."""

    carte: str
    jeton: str
    agent: str
    cree_le: str
    #: Référence libre du client (son propre identifiant de demande), rendue telle quelle.
    reference: str | None = None
    cle: str | None = None
    empreinte_demande: str | None = None


def _empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


def empreinte_demande(corps: dict[str, Any]) -> str:
    """Empreinte stable d'une demande, pour reconnaître un renvoi à l'identique."""
    texte = json.dumps(corps, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def cle_idempotence_valide(cle: str) -> bool:
    return bool(_CLE_IDEMPOTENCE.match(cle))


def _lire(chemin: Path) -> dict[str, Any]:
    try:
        contenu = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return contenu if isinstance(contenu, dict) else {}


def _ecrire(chemin: Path, contenu: dict[str, Any]) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(".tmp")
    with contextlib.suppress(OSError):
        temporaire.unlink()
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        json.dump(contenu, f, ensure_ascii=False)
    temporaire.replace(chemin)


def _maintenant() -> datetime:
    return datetime.now(UTC)


class RegistreJetonsApi:
    """Jetons des programmes clients et cartes qu'ils ont créées, pour un processus d'API.

    Le fichier est relu à chaque vérification : un jeton retiré depuis le terminal ou une
    autre instance est refusé tout de suite.
    """

    def __init__(
        self,
        racine: Path,
        *,
        horloge: Callable[[], datetime] = _maintenant,
        monotone: Callable[[], float] = time.monotonic,
    ) -> None:
        self._jetons = racine / NOM_JETONS
        self._taches = racine / NOM_TACHES
        self._horloge = horloge
        self._monotone = monotone
        self._verrou = threading.Lock()
        self._usages_ecrits: dict[str, float] = {}

    # --- Jetons ------------------------------------------------------------------------

    def _charger_jetons(self) -> list[JetonApi]:
        jetons: list[JetonApi] = []
        for brut in _lire(self._jetons).get("jetons", []):
            with contextlib.suppress(TypeError):
                jetons.append(JetonApi(**brut))
        return jetons

    def _enregistrer_jetons(self, jetons: list[JetonApi]) -> None:
        _ecrire(self._jetons, {"version": 1, "jetons": [asdict(j) for j in jetons]})

    def lister(self) -> list[JetonApi]:
        with self._verrou:
            return self._charger_jetons()

    def creer(self, nom: str, agent: str, *, projet: str = "api") -> tuple[JetonApi, str]:
        """Crée un jeton ; rend sa fiche et le jeton en clair, à montrer une seule fois."""
        nom = nom.strip() or "Client"
        brut = PREFIXE_JETON + secrets.token_urlsafe(32)
        fiche = JetonApi(
            id=secrets.token_hex(6),
            nom=nom[:80],
            agent=agent,
            projet=(projet.strip() or "api")[:200],
            empreinte=_empreinte(brut),
            debut=brut[: len(PREFIXE_JETON) + 4],
            cree_le=self._horloge().isoformat(),
        )
        with self._verrou:
            jetons = self._charger_jetons()
            if len(jetons) >= JETONS_MAX:
                raise ValueError(f"Au plus {JETONS_MAX} jetons : retirez-en un d'abord.")
            jetons.append(fiche)
            self._enregistrer_jetons(jetons)
        return fiche, brut

    def revoquer(self, identifiant: str) -> bool:
        with self._verrou:
            jetons = self._charger_jetons()
            restants = [j for j in jetons if j.id != identifiant]
            if len(restants) == len(jetons):
                return False
            self._enregistrer_jetons(restants)
            self._usages_ecrits.pop(identifiant, None)
        return True

    def verifier(self, entete: str | None) -> JetonApi | None:
        """Jeton de l'en-tête ``Authorization: Bearer …`` ; ``None`` s'il est absent ou
        inconnu. Note la dernière utilisation (au plus une écriture par minute)."""
        if not entete:
            return None
        schema, _, valeur = entete.strip().partition(" ")
        valeur = valeur.strip()
        if schema.lower() != "bearer" or not valeur.startswith(PREFIXE_JETON):
            return None
        recu = _empreinte(valeur)
        with self._verrou:
            jetons = self._charger_jetons()
            trouve = None
            for jeton in jetons:
                # Tous comparés, en temps constant : rien ne fuit par la durée.
                if hmac.compare_digest(jeton.empreinte, recu):
                    trouve = jeton
            if trouve is None:
                return None
            instant = self._monotone()
            if instant - self._usages_ecrits.get(trouve.id, -ECRITURE_USAGE_S) >= ECRITURE_USAGE_S:
                self._usages_ecrits[trouve.id] = instant
                trouve.derniere_utilisation = self._horloge().isoformat()
                with contextlib.suppress(OSError):
                    self._enregistrer_jetons(jetons)
        return trouve

    # --- Tâches ------------------------------------------------------------------------

    def _charger_taches(self) -> list[TacheApi]:
        taches: list[TacheApi] = []
        for brut in _lire(self._taches).get("taches", []):
            with contextlib.suppress(TypeError):
                taches.append(TacheApi(**brut))
        return taches

    def _enregistrer_taches(self, taches: list[TacheApi]) -> None:
        _ecrire(self._taches, {"version": 1, "taches": [asdict(t) for t in taches[-TACHES_MAX:]]})

    def tache(self, carte: str, jeton: JetonApi) -> TacheApi | None:
        """La carte, si ce jeton l'a créée : un autre client ne la voit pas."""
        with self._verrou:
            for t in self._charger_taches():
                if t.carte == carte and t.jeton == jeton.id:
                    return t
        return None

    def taches_du_jeton(self, jeton: JetonApi) -> list[TacheApi]:
        with self._verrou:
            return [t for t in self._charger_taches() if t.jeton == jeton.id]

    def rejouee(self, jeton: JetonApi, cle: str, empreinte: str) -> TacheApi | None:
        """Tâche déjà créée avec cette clé dans les dernières 24 h ; ``ConflitIdempotence`` si
        la demande diffère."""
        limite = self._horloge() - DUREE_IDEMPOTENCE
        with self._verrou:
            for t in reversed(self._charger_taches()):
                if t.jeton != jeton.id or t.cle != cle:
                    continue
                if datetime.fromisoformat(t.cree_le) < limite:
                    return None
                if t.empreinte_demande != empreinte:
                    raise ConflitIdempotence(cle)
                return t
        return None

    def ajouter(self, tache: TacheApi) -> None:
        with self._verrou:
            taches = self._charger_taches()
            taches.append(tache)
            self._enregistrer_taches(taches)

    def horodatage(self) -> str:
        return self._horloge().isoformat()

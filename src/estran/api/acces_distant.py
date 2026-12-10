"""Assistant ouvert au réseau local pour une installation sans écran (EF-INS-09, ET-PLT-06).

``estran assistant --reseau`` sert l'interface sur le réseau local le temps du premier
lancement seulement :

- un **code à usage unique** (8 caractères, sans lettres ambiguës) est affiché dans la
  console, donc dans le journal du service ; il expire après ``DUREE_CODE_S`` ; cinq
  erreurs le remplacent par un nouveau code, affiché à son tour ;
- le code donne une **invitation** (cookie ``HttpOnly``, ``SameSite=Strict``) : elle seule
  ouvre l'assistant depuis un autre appareil, jusqu'à la création du mot de passe ; ensuite
  c'est la session ordinaire (ADR 0038) ;
- les noms d'hôte acceptés sont ceux de la machine (adresses IP, nom d'hôte, ``.local``),
  contre le rebond DNS ;
- une fois l'assistant terminé, le serveur s'arrête : l'interface revient à l'écoute sur
  la seule interface de bouclage (ET-SEC-06), à joindre par un tunnel SSH.

Sans HTTPS, le code et le mot de passe passent en clair sur le réseau local : à réserver à
un réseau de confiance (ADR 0043).
"""

from __future__ import annotations

import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterable

__all__ = ["COOKIE_INVITATION", "AccesDistant", "CodeInvalide", "hotes_de_la_machine"]

COOKIE_INVITATION = "estran_invitation"
DUREE_CODE_S = 30 * 60.0
DUREE_INVITATION_S = 2 * 3600.0
ESSAIS_MAX = 5
#: Base 32 de Crockford sans 0/O, 1/I/L, U : se lit et se dicte sans confusion.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"


class CodeInvalide(Exception):
    """Code faux ou expiré ; ``renouvele`` si un nouveau code vient d'être émis."""

    def __init__(self, message: str, *, renouvele: bool = False) -> None:
        super().__init__(message)
        self.renouvele = renouvele


def _nouveau_code() -> str:
    brut = "".join(secrets.choice(ALPHABET) for _ in range(8))
    return f"{brut[:4]}-{brut[4:]}"


def _normaliser(code: str) -> str:
    propre = "".join(c for c in code.upper() if c.isalnum())
    propre = propre.replace("0", "O").replace("1", "I")
    return f"{propre[:4]}-{propre[4:]}" if len(propre) == 8 else propre


def hotes_de_la_machine(adresses: Iterable[str]) -> frozenset[str]:
    """Noms sous lesquels la machine est jointe : adresses, nom d'hôte et ``.local``."""
    noms = {"127.0.0.1", "localhost", "::1", "[::1]"}
    for adresse in adresses:
        noms.add(f"[{adresse}]" if ":" in adresse else adresse)
    nom = socket.gethostname().lower()
    if nom:
        noms.update({nom, f"{nom}.local", nom.split(".")[0]})
    return frozenset(noms)


class AccesDistant:
    """Code à usage unique et invitations, pour un processus d'assistant ouvert au réseau."""

    def __init__(
        self,
        hotes: frozenset[str],
        *,
        annoncer: Callable[[str], None] = print,
        horloge: Callable[[], float] = time.monotonic,
        duree_code_s: float = DUREE_CODE_S,
    ) -> None:
        self.hotes = hotes
        self._annoncer = annoncer
        self._horloge = horloge
        self._duree = duree_code_s
        self._verrou = threading.Lock()
        self._invitations: dict[str, float] = {}
        self._code = ""
        self._expire = 0.0
        self._echecs = 0
        self.renouveler()

    @property
    def code(self) -> str:
        return self._code

    def renouveler(self) -> str:
        with self._verrou:
            self._code = _nouveau_code()
            self._expire = self._horloge() + self._duree
            self._echecs = 0
            code = self._code
        minutes = int(self._duree // 60)
        self._annoncer(f"Code d'accès à l'assistant : {code} (usage unique, valable {minutes} min)")
        return code

    def echanger(self, code: str) -> str:
        """Code juste et valide : il est consommé (un nouveau est affiché) et une invitation
        est rendue."""
        renouveler = False
        invitation = ""
        with self._verrou:
            maintenant = self._horloge()
            if maintenant > self._expire:
                renouveler = True
                message = "Ce code a expiré : un nouveau code est affiché sur la machine."
            elif secrets.compare_digest(_normaliser(code), self._code):
                self._code = ""  # usage unique
                self._expire = 0.0
                invitation = secrets.token_urlsafe(32)
                self._invitations[invitation] = maintenant + DUREE_INVITATION_S
                renouveler = True  # un code neuf reste disponible pour un autre appareil
                message = ""
            else:
                self._echecs += 1
                if self._echecs >= ESSAIS_MAX:
                    renouveler = True
                    message = (
                        "Trop d'erreurs : ce code est annulé et un nouveau code est affiché sur "
                        "la machine."
                    )
                else:
                    reste = ESSAIS_MAX - self._echecs
                    message = f"Code incorrect ({reste} essai(s) avant son remplacement)."
        if renouveler:
            self.renouveler()
        if not message:
            return invitation
        raise CodeInvalide(message, renouvele=renouveler)

    def invitation_valide(self, jeton: str | None) -> bool:
        if not jeton:
            return False
        with self._verrou:
            expire = self._invitations.get(jeton)
            if expire is None:
                return False
            if self._horloge() > expire:
                del self._invitations[jeton]
                return False
            return True

    def fermer_invitations(self) -> None:
        with self._verrou:
            self._invitations.clear()
            self._code = ""
            self._expire = 0.0

"""Chiffrement du contenu personnel avant l'envoi vers un dépôt distant (EF-VER-06, ADR 0041).

AES-SIV (RFC 5297) est déterministe : un même contenu au même chemin donne toujours le même
chiffré. Le miroir chiffré d'un historique est donc stable (un point déjà envoyé n'est pas
renvoyé) et la traduction inverse redonne exactement les commits d'origine, ce qui permet à
une machine restaurée de continuer le même historique distant. La contrepartie, connue et
acceptée : un observateur du dépôt voit si un fichier chiffré a changé, pas son contenu.

Le chemin du fichier est lié au chiffré (donnée associée) : un fichier chiffré déplacé dans
l'arbre ne se déchiffre plus. Les noms de fichiers et de dossiers restent en clair.

La clé (32 octets) vit dans le coffre ; la phrase de récupération est cette clé en base 32,
en groupes de quatre caractères, suivie d'un groupe de contrôle qui détecte une faute de
frappe.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESSIV

#: En-tête d'un fichier chiffré par Estran (format 1).
ENTETE = b"ESTRAN-CHIFFRE/1\n"
TAILLE_CLE = 32

#: Chemins chiffrés : mémoire et bible de chaque agent, objets archivés (ET-VER-05).
_MOTIF_CHIFFRE = re.compile(r"^(?:agents/[^/]+/(?:memoire|bible)/|archive/)")


class ErreurChiffrement(ValueError):
    """Clé ou phrase invalide, ou contenu altéré."""


def chemin_chiffre(chemin: str) -> bool:
    """Le fichier ``chemin`` (relatif au dépôt d'état) est-il chiffré dans le miroir ?"""
    return _MOTIF_CHIFFRE.match(chemin) is not None


def _controle(cle: bytes) -> str:
    return base64.b32encode(hashlib.sha256(b"estran-phrase" + cle).digest()[:5]).decode()[:4]


class Chiffreur:
    """Chiffre et déchiffre de façon déterministe, avec une clé AES-128-SIV."""

    def __init__(self, cle: bytes) -> None:
        if len(cle) != TAILLE_CLE:
            raise ErreurChiffrement(f"Clé de {TAILLE_CLE} octets attendue.")
        self._cle = cle
        self._siv = AESSIV(cle)

    @classmethod
    def generer(cls) -> Chiffreur:
        return cls(secrets.token_bytes(TAILLE_CLE))

    # --- clé et phrase -----------------------------------------------------------------------

    def cle_texte(self) -> str:
        """Forme rangée dans le coffre (base 64)."""
        return base64.b64encode(self._cle).decode("ascii")

    @classmethod
    def depuis_cle_texte(cls, texte: str) -> Chiffreur:
        try:
            return cls(base64.b64decode(texte.strip(), validate=True))
        except ValueError as exc:
            raise ErreurChiffrement("Clé de chiffrement illisible dans le coffre.") from exc

    def phrase(self) -> str:
        """Phrase de récupération : 13 groupes de quatre caractères puis un groupe de contrôle."""
        brut = base64.b32encode(self._cle).decode("ascii").rstrip("=")
        groupes = [brut[i : i + 4] for i in range(0, len(brut), 4)]
        return "-".join([*groupes, _controle(self._cle)])

    @classmethod
    def depuis_phrase(cls, phrase: str) -> Chiffreur:
        """Accepte minuscules, espaces ou tirets ; lit 0 comme O, 1 comme I et 8 comme B."""
        propre = re.sub(r"[\s\-_.]", "", phrase).upper()
        propre = propre.replace("0", "O").replace("1", "I").replace("8", "B")
        if len(propre) < 8:
            raise ErreurChiffrement("Phrase de récupération trop courte.")
        corps, controle = propre[:-4], propre[-4:]
        try:
            cle = base64.b32decode(corps + "=" * (-len(corps) % 8))
        except ValueError as exc:
            raise ErreurChiffrement("Phrase de récupération illisible.") from exc
        if len(cle) != TAILLE_CLE or _controle(cle) != controle:
            raise ErreurChiffrement(
                "Phrase de récupération incorrecte : vérifiez chaque groupe de quatre caractères."
            )
        return cls(cle)

    def empreinte(self) -> str:
        """Identifie la clé sans la révéler (affichée pour comparer deux machines)."""
        return hashlib.sha256(b"estran-cle" + self._cle).hexdigest()[:12]

    # --- contenu -------------------------------------------------------------------------------

    def chiffrer(self, donnees: bytes, contexte: str) -> bytes:
        return ENTETE + self._siv.encrypt(donnees, [contexte.encode("utf-8")])

    def dechiffrer(self, donnees: bytes, contexte: str) -> bytes:
        if not donnees.startswith(ENTETE):
            raise ErreurChiffrement(f"{contexte} : contenu non chiffré par Estran.")
        try:
            return self._siv.decrypt(donnees[len(ENTETE) :], [contexte.encode("utf-8")])
        except InvalidTag:
            raise ErreurChiffrement(
                f"{contexte} : déchiffrement impossible (mauvaise clé ou contenu altéré)."
            ) from None


def est_chiffre(donnees: bytes) -> bool:
    return donnees.startswith(ENTETE)

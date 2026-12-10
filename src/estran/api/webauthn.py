"""Clés d'accès WebAuthn de l'interface (ET-SEC-07, ADR 0050), sans dépendance de plus.

Le strict nécessaire d'un serveur WebAuthn de niveau 2 pour un seul compte :

- inscription : défi aléatoire à usage unique, ``clientDataJSON`` (type, défi, origine),
  ``authenticatorData`` (empreinte de l'identifiant de la partie de confiance, présence de
  l'utilisateur, données de la clé attestée). L'attestation n'est pas vérifiée : elle est
  demandée « none », il n'y a qu'un propriétaire et il est déjà connecté pour inscrire une clé ;
- connexion : mêmes contrôles, puis signature de ``authenticatorData ‖ SHA-256(clientData)``
  par la clé publique inscrite, et compteur de signatures croissant quand l'authentificateur
  en tient un (clé clonée sinon) ;
- algorithmes : ES256 (-7), EdDSA (-8) et RS256 (-257), via ``cryptography``.

Le décodage CBOR se limite à ce que WebAuthn emploie (entiers, chaînes, tableaux,
dictionnaires, booléens, nul), avec une profondeur et une taille bornées.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

__all__ = [
    "ALGORITHMES",
    "CleInscrite",
    "ErreurWebAuthn",
    "b64",
    "de_b64",
    "decoder_cbor",
    "verifier_connexion",
    "verifier_inscription",
]

#: Algorithmes COSE acceptés, par ordre de préférence.
ALGORITHMES = (-7, -8, -257)
DRAPEAU_PRESENCE = 0x01
DRAPEAU_VERIFICATION = 0x04
DRAPEAU_CLE_ATTESTEE = 0x40
DRAPEAU_EXTENSIONS = 0x80
TAILLE_MAX = 64 * 1024


class ErreurWebAuthn(ValueError):
    """Réponse d'authentificateur refusée ; le message dit pourquoi, en français."""


def b64(donnees: bytes) -> str:
    return base64.urlsafe_b64encode(donnees).rstrip(b"=").decode("ascii")


def de_b64(texte: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(texte + "=" * (-len(texte) % 4))
    except (ValueError, TypeError) as exc:
        raise ErreurWebAuthn("encodage base64url invalide") from exc


# --- CBOR (RFC 8949), sous-ensemble ---------------------------------------------------------


def decoder_cbor(donnees: bytes, debut: int = 0) -> tuple[Any, int]:
    """Premier élément CBOR à partir de ``debut`` ; rend la valeur et la position suivante."""
    if len(donnees) > TAILLE_MAX:
        raise ErreurWebAuthn("données CBOR trop grandes")
    return _element(donnees, debut, 0)


def _longueur(donnees: bytes, i: int, info: int) -> tuple[int, int]:
    if info < 24:
        return info, i
    tailles = {24: 1, 25: 2, 26: 4, 27: 8}
    if info not in tailles:
        raise ErreurWebAuthn("CBOR : longueur indéfinie ou réservée non prise en charge")
    n = tailles[info]
    if i + n > len(donnees):
        raise ErreurWebAuthn("CBOR tronqué")
    return int.from_bytes(donnees[i : i + n], "big"), i + n


def _element(donnees: bytes, i: int, profondeur: int) -> tuple[Any, int]:
    if profondeur > 16:
        raise ErreurWebAuthn("CBOR trop imbriqué")
    if i >= len(donnees):
        raise ErreurWebAuthn("CBOR tronqué")
    octet = donnees[i]
    majeur, info = octet >> 5, octet & 0x1F
    i += 1
    if majeur == 7:
        simples = {20: False, 21: True, 22: None}
        if info in simples:
            return simples[info], i
        if info == 25 and i + 2 <= len(donnees):
            return struct.unpack(">e", donnees[i : i + 2])[0], i + 2
        if info == 26 and i + 4 <= len(donnees):
            return struct.unpack(">f", donnees[i : i + 4])[0], i + 4
        if info == 27 and i + 8 <= len(donnees):
            return struct.unpack(">d", donnees[i : i + 8])[0], i + 8
        raise ErreurWebAuthn("CBOR : valeur simple non prise en charge")
    n, i = _longueur(donnees, i, info)
    if majeur == 0:
        return n, i
    if majeur == 1:
        return -1 - n, i
    if majeur in (2, 3):
        if i + n > len(donnees):
            raise ErreurWebAuthn("CBOR tronqué")
        brut = donnees[i : i + n]
        return (bytes(brut) if majeur == 2 else brut.decode("utf-8")), i + n
    if majeur == 4:
        liste = []
        for _ in range(n):
            valeur, i = _element(donnees, i, profondeur + 1)
            liste.append(valeur)
        return liste, i
    if majeur == 5:
        dico: dict[Any, Any] = {}
        for _ in range(n):
            cle, i = _element(donnees, i, profondeur + 1)
            valeur, i = _element(donnees, i, profondeur + 1)
            dico[cle] = valeur
        return dico, i
    raise ErreurWebAuthn("CBOR : étiquettes non prises en charge")


# --- Données de l'authentificateur et clés COSE ---------------------------------------------


@dataclass(frozen=True)
class DonneesAuthentificateur:
    empreinte_rp: bytes
    drapeaux: int
    compteur: int
    identifiant: bytes | None = None
    cle_cose: bytes | None = None


def _lire_donnees(brut: bytes) -> DonneesAuthentificateur:
    if len(brut) < 37:
        raise ErreurWebAuthn("données de l'authentificateur trop courtes")
    drapeaux = brut[32]
    compteur = int.from_bytes(brut[33:37], "big")
    if not drapeaux & DRAPEAU_CLE_ATTESTEE:
        return DonneesAuthentificateur(brut[:32], drapeaux, compteur)
    if len(brut) < 55:
        raise ErreurWebAuthn("données de clé attestée tronquées")
    taille = int.from_bytes(brut[53:55], "big")
    identifiant = brut[55 : 55 + taille]
    if len(identifiant) != taille or not 16 <= taille <= 1023:
        raise ErreurWebAuthn("identifiant de clé invalide")
    _, fin = decoder_cbor(brut, 55 + taille)
    return DonneesAuthentificateur(
        brut[:32], drapeaux, compteur, bytes(identifiant), bytes(brut[55 + taille : fin])
    )


def cle_publique(cose: bytes) -> tuple[int, Any]:
    """Algorithme et clé publique ``cryptography`` d'une clé COSE (RFC 9053)."""
    cle, _ = decoder_cbor(cose)
    if not isinstance(cle, dict):
        raise ErreurWebAuthn("clé COSE invalide")
    kty, alg = cle.get(1), cle.get(3)
    try:
        if kty == 2 and alg == -7 and cle.get(-1) == 1:
            x, y = cle[-2], cle[-3]
            if len(x) != 32 or len(y) != 32:
                raise ErreurWebAuthn("clé P-256 de taille invalide")
            nombres = ec.EllipticCurvePublicNumbers(
                int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1()
            )
            return alg, nombres.public_key()
        if kty == 1 and alg == -8 and cle.get(-1) == 6:
            return alg, ed25519.Ed25519PublicKey.from_public_bytes(cle[-2])
        if kty == 3 and alg == -257:
            n, e = int.from_bytes(cle[-1], "big"), int.from_bytes(cle[-2], "big")
            if n.bit_length() < 2048:
                raise ErreurWebAuthn("clé RSA de moins de 2048 bits")
            return alg, rsa.RSAPublicNumbers(e, n).public_key()
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, ErreurWebAuthn):
            raise
        raise ErreurWebAuthn("clé COSE invalide") from exc
    raise ErreurWebAuthn(f"algorithme de clé non pris en charge ({alg})")


def _verifier_signature(cose: bytes, signature: bytes, donnees: bytes) -> None:
    alg, cle = cle_publique(cose)
    try:
        if alg == -7:
            cle.verify(signature, donnees, ec.ECDSA(hashes.SHA256()))
        elif alg == -8:
            cle.verify(signature, donnees)
        else:
            cle.verify(signature, donnees, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise ErreurWebAuthn("signature invalide") from None


# --- Contrôles communs ---------------------------------------------------------------------


def _client(client_json: bytes, type_attendu: str, defi: str, origine: str) -> None:
    try:
        client = json.loads(client_json)
    except ValueError as exc:
        raise ErreurWebAuthn("clientDataJSON illisible") from exc
    if not isinstance(client, dict) or client.get("type") != type_attendu:
        raise ErreurWebAuthn("type de cérémonie inattendu")
    if client.get("challenge") != defi:
        raise ErreurWebAuthn("défi inconnu ou expiré")
    if client.get("origin") != origine:
        raise ErreurWebAuthn(f"origine inattendue : {client.get('origin')!r}")
    if client.get("crossOrigin") is True:
        raise ErreurWebAuthn("cérémonie depuis un cadre d'une autre origine")


def _controler(donnees: DonneesAuthentificateur, rp_id: str) -> None:
    if donnees.empreinte_rp != hashlib.sha256(rp_id.encode()).digest():
        raise ErreurWebAuthn("clé inscrite pour un autre site")
    if not donnees.drapeaux & DRAPEAU_PRESENCE:
        raise ErreurWebAuthn("présence de l'utilisateur non attestée")


@dataclass(frozen=True)
class CleInscrite:
    identifiant: str
    cle_cose: str
    compteur: int
    verification_utilisateur: bool


def verifier_inscription(
    reponse: dict[str, Any], *, defi: str, origine: str, rp_id: str
) -> CleInscrite:
    """Contrôle la réponse de ``navigator.credentials.create`` ; rend la clé à garder."""
    try:
        corps = reponse["response"]
        client_json = de_b64(corps["clientDataJSON"])
        attestation, _ = decoder_cbor(de_b64(corps["attestationObject"]))
    except (KeyError, TypeError) as exc:
        raise ErreurWebAuthn("réponse d'inscription incomplète") from exc
    _client(client_json, "webauthn.create", defi, origine)
    if not isinstance(attestation, dict) or not isinstance(attestation.get("authData"), bytes):
        raise ErreurWebAuthn("objet d'attestation invalide")
    donnees = _lire_donnees(attestation["authData"])
    _controler(donnees, rp_id)
    if donnees.identifiant is None or donnees.cle_cose is None:
        raise ErreurWebAuthn("aucune clé attestée dans la réponse")
    if b64(donnees.identifiant) != reponse.get("id"):
        raise ErreurWebAuthn("identifiant de clé incohérent")
    cle_publique(donnees.cle_cose)  # algorithme pris en charge
    return CleInscrite(
        b64(donnees.identifiant),
        b64(donnees.cle_cose),
        donnees.compteur,
        bool(donnees.drapeaux & DRAPEAU_VERIFICATION),
    )


def verifier_connexion(
    reponse: dict[str, Any], *, defi: str, origine: str, rp_id: str, cle_cose: str, compteur: int
) -> int:
    """Contrôle la réponse de ``navigator.credentials.get`` ; rend le nouveau compteur."""
    try:
        corps = reponse["response"]
        client_json = de_b64(corps["clientDataJSON"])
        brut = de_b64(corps["authenticatorData"])
        signature = de_b64(corps["signature"])
    except (KeyError, TypeError) as exc:
        raise ErreurWebAuthn("réponse de connexion incomplète") from exc
    _client(client_json, "webauthn.get", defi, origine)
    donnees = _lire_donnees(brut)
    _controler(donnees, rp_id)
    _verifier_signature(de_b64(cle_cose), signature, brut + hashlib.sha256(client_json).digest())
    if (donnees.compteur or compteur) and donnees.compteur <= compteur:
        raise ErreurWebAuthn("compteur de signatures en recul : clé peut-être clonée")
    return donnees.compteur

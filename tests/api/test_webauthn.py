"""ET-SEC-07 : clés d'accès WebAuthn de l'interface (ADR 0050).

Un authentificateur logiciel (P-256, Ed25519 ou RSA) joue le rôle de la clé : il signe ce
qu'une vraie clé signerait. Les vraies clés (clé de sécurité, empreinte, téléphone) restent
à essayer sur le matériel du propriétaire.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.authentification import GardienAcces, definir_mot_de_passe
from estran.api.webauthn import ErreurWebAuthn, decoder_cbor
from estran.persistance import DossierDonnees, initialiser

ORIGINE = "http://localhost:8765"
ENTETES = {"X-Estran": "1", "Origin": ORIGINE}
BON = "marée-basse-2026!"


def b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode()


def de_b64(t: str) -> bytes:
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def cbor(v: Any) -> bytes:
    def tete(majeur: int, n: int) -> bytes:
        if n < 24:
            return bytes([majeur << 5 | n])
        for info, fmt in ((24, ">B"), (25, ">H"), (26, ">I"), (27, ">Q")):
            if n < 1 << (8 * struct.calcsize(fmt)):
                return bytes([majeur << 5 | info]) + struct.pack(fmt, n)
        raise ValueError(n)

    if v is None:
        return b"\xf6"
    if isinstance(v, bool):
        return bytes([0xF5 if v else 0xF4])
    if isinstance(v, int):
        return tete(0, v) if v >= 0 else tete(1, -1 - v)
    if isinstance(v, bytes):
        return tete(2, len(v)) + v
    if isinstance(v, str):
        return tete(3, len(v.encode())) + v.encode()
    if isinstance(v, list):
        return tete(4, len(v)) + b"".join(cbor(x) for x in v)
    if isinstance(v, dict):
        return tete(5, len(v)) + b"".join(cbor(k) + cbor(x) for k, x in v.items())
    raise TypeError(v)


class Authentificateur:
    """Clé logicielle : inscription et signature comme un authentificateur CTAP2."""

    def __init__(self, algorithme: int = -7, rp_id: str = "localhost") -> None:
        self.algorithme = algorithme
        self.rp_id = rp_id
        self.identifiant = os.urandom(32)
        self.compteur = 0
        if algorithme == -7:
            self.privee: Any = ec.generate_private_key(ec.SECP256R1())
            nombres = self.privee.public_key().public_numbers()
            self.cose = {1: 2, 3: -7, -1: 1, -2: nombres.x.to_bytes(32, "big"),
                         -3: nombres.y.to_bytes(32, "big")}  # fmt: skip
        elif algorithme == -8:
            self.privee = ed25519.Ed25519PrivateKey.generate()
            from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

            brut = self.privee.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            self.cose = {1: 1, 3: -8, -1: 6, -2: brut}
        else:
            self.privee = rsa.generate_private_key(65537, 2048)
            n = self.privee.public_key().public_numbers()
            self.cose = {1: 3, 3: -257, -1: n.n.to_bytes(256, "big"), -2: n.e.to_bytes(3, "big")}

    def _donnees(self, drapeaux: int, cle: bool) -> bytes:
        tete = hashlib.sha256(self.rp_id.encode()).digest() + bytes([drapeaux])
        tete += struct.pack(">I", self.compteur)
        if cle:
            tete += bytes(16) + struct.pack(">H", len(self.identifiant)) + self.identifiant
            tete += cbor(self.cose)
        return tete

    @staticmethod
    def _client(type_: str, defi: str, origine: str) -> bytes:
        return json.dumps({"type": type_, "challenge": defi, "origin": origine}).encode()

    def creer(self, options: dict[str, Any], origine: str = ORIGINE) -> dict[str, Any]:
        client = self._client("webauthn.create", options["challenge"], origine)
        attestation = {"fmt": "none", "attStmt": {}, "authData": self._donnees(0x45, True)}
        return {
            "id": b64(self.identifiant), "rawId": b64(self.identifiant), "type": "public-key",
            "response": {"clientDataJSON": b64(client),
                         "attestationObject": b64(cbor(attestation))},
        }  # fmt: skip

    def signer(
        self, options: dict[str, Any], origine: str = ORIGINE, avancer: bool = True
    ) -> dict[str, Any]:
        if avancer:
            self.compteur += 1
        client = self._client("webauthn.get", options["challenge"], origine)
        donnees = self._donnees(0x05, False)
        message = donnees + hashlib.sha256(client).digest()
        if self.algorithme == -7:
            signature = self.privee.sign(message, ec.ECDSA(hashes.SHA256()))
        elif self.algorithme == -8:
            signature = self.privee.sign(message)
        else:
            signature = self.privee.sign(message, padding.PKCS1v15(), hashes.SHA256())
        return {
            "id": b64(self.identifiant), "type": "public-key",
            "response": {"clientDataJSON": b64(client), "authenticatorData": b64(donnees),
                         "signature": b64(signature)},
        }  # fmt: skip


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    definir_mot_de_passe(dossier.racine, BON)
    return dossier.racine


@pytest.fixture
def client(racine: Path, tmp_path: Path) -> TestClient:
    contexte = ContexteApi(
        DossierDonnees(racine), tmp_path / "interface.yaml", acces=GardienAcces(racine)
    )
    c = TestClient(creer_application(contexte), base_url=ORIGINE)
    assert c.post("/api/session", json={"mot_de_passe": BON}, headers=ENTETES).status_code == 200
    return c


def _inscrire(client: TestClient, cle: Authentificateur, nom: str = "Clé USB") -> dict[str, Any]:
    options = client.post("/api/session/cles/options", headers=ENTETES).json()
    reponse = client.post(
        "/api/session/cles", json={"nom": nom, "reponse": cle.creer(options)}, headers=ENTETES
    )
    assert reponse.status_code == 201, reponse.text
    return options


def _connecter(client: TestClient, cle: Authentificateur, **k: Any) -> Any:
    options = client.post("/api/session/cle/options", headers=ENTETES).json()
    return client.post(
        "/api/session/cle", json={"reponse": cle.signer(options, **k)}, headers=ENTETES
    )


@pytest.mark.parametrize("algorithme", [-7, -8, -257], ids=["ES256", "EdDSA", "RS256"])
def test_et_sec_07_inscrire_puis_se_connecter_sans_mot_de_passe(
    client: TestClient, racine: Path, algorithme: int
) -> None:
    cle = Authentificateur(algorithme)
    options = _inscrire(client, cle)
    assert options["rp"]["id"] == "localhost" and options["attestation"] == "none"
    assert [c["nom"] for c in client.get("/api/session/cles").json()["cles"]] == ["Clé USB"]
    # La clé publique seule est gardée, et le mot de passe n'a pas bougé.
    acces = json.loads((racine / "acces.json").read_text(encoding="utf-8"))
    assert acces["hash"].startswith("$argon2id$") and len(acces["cles"]) == 1
    client.delete("/api/session", headers=ENTETES)
    assert client.get("/api/etat").status_code == 401
    assert _connecter(client, cle).json() == {"connecte": True}
    assert client.get("/api/etat").status_code == 200


def test_defi_a_usage_unique_et_signature_verifiee(client: TestClient) -> None:
    cle = Authentificateur()
    _inscrire(client, cle)
    client.delete("/api/session", headers=ENTETES)
    options = client.post("/api/session/cle/options", headers=ENTETES).json()
    reponse = cle.signer(options)
    assert client.post("/api/session/cle", json={"reponse": reponse}, headers=ENTETES).is_success
    rejoue = client.post("/api/session/cle", json={"reponse": reponse}, headers=ENTETES)
    assert rejoue.status_code == 400 and "défi" in rejoue.json()["detail"]
    # Une autre clé, non inscrite, ne passe pas même avec un défi valide.
    intruse = Authentificateur()
    intruse.identifiant = cle.identifiant
    assert _connecter(client, intruse).status_code == 400


def test_origine_site_et_compteur_controles(client: TestClient) -> None:
    cle = Authentificateur()
    _inscrire(client, cle)
    options = client.post("/api/session/cle/options", headers=ENTETES).json()
    autre = client.post("/api/session/cle", json={"reponse": cle.signer(
        options, origine="http://localhost:9999")}, headers=ENTETES)  # fmt: skip
    assert autre.status_code == 400 and "origine" in autre.json()["detail"]
    ailleurs = Authentificateur(rp_id="exemple.fr")
    ailleurs.identifiant, ailleurs.privee, ailleurs.cose = cle.identifiant, cle.privee, cle.cose
    assert _connecter(client, ailleurs).status_code == 400
    assert _connecter(client, cle).status_code == 200
    clone = _connecter(client, cle, avancer=False)  # même compteur : clé clonée ?
    assert clone.status_code == 400 and "compteur" in clone.json()["detail"]


def test_adresse_ip_refusee_avec_le_bon_conseil(racine: Path, tmp_path: Path) -> None:
    contexte = ContexteApi(
        DossierDonnees(racine), tmp_path / "interface.yaml", acces=GardienAcces(racine)
    )
    client = TestClient(creer_application(contexte), base_url="http://127.0.0.1:8765")
    entetes = {"X-Estran": "1", "Origin": "http://127.0.0.1:8765"}
    reponse = client.post("/api/session/cle/options", headers=entetes)
    assert reponse.status_code == 409
    detail = reponse.json()["detail"]
    assert "adresse IP" in detail["message"]
    assert any("http://localhost:8765/" in c["resolution"] for c in detail["causes"])


def test_inscription_exige_une_session_et_retrait(client: TestClient, racine: Path) -> None:
    cle = Authentificateur()
    _inscrire(client, cle)
    assert client.post("/api/session/cles/options", headers=ENTETES).json()[
        "excludeCredentials"
    ] == [{"type": "public-key", "id": b64(cle.identifiant)}]
    identifiant = client.get("/api/session/cles").json()["cles"][0]["id"]
    # Changer le mot de passe garde les clés.
    definir_mot_de_passe(racine, "une-autre-phrase-2026")
    assert len(json.loads((racine / "acces.json").read_text("utf-8"))["cles"]) == 1
    assert client.post("/api/session", json={"mot_de_passe": "une-autre-phrase-2026"},
                       headers=ENTETES).is_success  # fmt: skip
    assert client.delete(f"/api/session/cles/{identifiant}", headers=ENTETES).is_success
    assert client.get("/api/session/cles").json()["cles"] == []
    client.delete("/api/session", headers=ENTETES)
    assert client.post("/api/session/cles/options", headers=ENTETES).status_code == 401
    refus = client.post("/api/session/cle/options", headers=ENTETES)
    assert refus.status_code == 400 and "aucune clé" in refus.json()["detail"]


def test_cbor_borne_et_robuste() -> None:
    assert decoder_cbor(cbor({1: [b"a", "b", -3, True, None]}))[0] == {
        1: [b"a", "b", -3, True, None]
    }
    imbrique = b"\x81" * 40 + b"\x00"
    with pytest.raises(ErreurWebAuthn, match="imbriqué"):
        decoder_cbor(imbrique)
    with pytest.raises(ErreurWebAuthn, match="tronqué"):
        decoder_cbor(b"\x5a\x00\x00\x10\x00abc")
    assert de_b64(b64(b"\x00\xff")) == b"\x00\xff"

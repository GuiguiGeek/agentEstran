"""Scanner de secrets lancé avant chaque commit du dépôt d'état (ET-VER-04, EF-VER-05).

Trois familles de règles :

- les **motifs de clés connus**, les mêmes que ceux du filtre de masquage (ET-SEC-02) :
  Anthropic, OpenAI, GitHub, Google, Slack, AWS, Telegram, ``Bearer``, clés privées PEM ;
- les **affectations de mot de passe** (``password: …``, ``mot_de_passe=…``) et les
  **identifiants dans une URL** (``https://compte:motdepasse@hote``) ;
- l'**entropie** : une longue suite de caractères base64 qui mêle minuscules, majuscules et
  chiffres et dont l'entropie dépasse 4,5 bits par caractère ressemble à une clé.

Les empreintes SHA-256 (hexadécimal en minuscules) et les ULID (majuscules) ne déclenchent pas
la règle d'entropie : ils ne mêlent pas les deux casses. Les chemins sont découpés en
segments, jugés chacun pour soi.

Les identifiants tirés au hasard par les fournisseurs de modèles ressemblent à des clés mais
n'en sont pas (ADR 0057) : la règle d'entropie ne s'applique pas à la valeur d'un champ
d'identifiant connu (``id``, ``tool_call_id``, ``signature``…, voir ``CHAMPS_IDENTIFIANTS``),
ni à un jeton qui porte un préfixe d'identifiant connu (``chatcmpl-``, ``call_``,
``toolu_``…). llama.cpp, par exemple, tire les identifiants d'appel d'outil parmi
62 caractères sur 32 positions : deux fois sur trois, l'entropie dépasse le seuil. Les
motifs de clés connus, les mots de passe et les identifiants d'URL restent vérifiés partout,
y compris dans ces champs.

Un faux positif se lève en ajoutant l'empreinte SHA-256 de la valeur détectée au fichier
``.secrets-autorises`` du dépôt d'état (une empreinte par ligne, ``#`` pour un commentaire).
La valeur elle-même n'est jamais affichée ni écrite : seules son empreinte et sa position le
sont.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from estran.core.masquage import MOTIFS_CLES

FICHIER_AUTORISATIONS = ".secrets-autorises"

#: Longueur minimale d'un jeton soumis à la règle d'entropie.
LONGUEUR_ENTROPIE = 32
#: Seuil d'entropie de Shannon (bits par caractère) au-delà duquel un jeton est suspect.
SEUIL_ENTROPIE = 4.5

_JETON = re.compile(r"[A-Za-z0-9+/_\-]{" + str(LONGUEUR_ENTROPIE) + r",}={0,2}")
_MOT_DE_PASSE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(?:password|passwd|pwd|mot_de_passe|motdepasse)"
    r"[\"']?\s*[:=]\s*[\"']?(?P<valeur>[^\s\"',}]{6,})"
)
_URL_AVEC_IDENTIFIANTS = re.compile(r"[a-z][a-z0-9+.\-]*://[^/\s:@\"']+:(?P<valeur>[^/\s@\"']+)@")

#: Valeurs d'exemple qui ne sont pas des secrets (documentation, gabarits).
_VALEURS_FACTICES = {"xxxxxx", "******", "changeme", "motdepasse", "password", "<secret>"}


@dataclass(frozen=True)
class Detection:
    """Un secret probable : où, selon quelle règle, et l'empreinte de la valeur."""

    chemin: str
    ligne: int
    regle: str
    empreinte: str

    def __str__(self) -> str:
        return f"{self.chemin}:{self.ligne} ({self.regle}, empreinte {self.empreinte})"


def entropie(texte: str) -> float:
    """Entropie de Shannon en bits par caractère."""
    if not texte:
        return 0.0
    total = len(texte)
    return -sum(n / total * math.log2(n / total) for n in Counter(texte).values())


def _empreinte(valeur: str) -> str:
    return hashlib.sha256(valeur.encode("utf-8")).hexdigest()


#: Champs (JSON, YAML, ``cle=valeur``) dont la valeur est un identifiant tiré au hasard par un
#: fournisseur de modèles ou par Estran : pas de règle d'entropie sur leur valeur.
CHAMPS_IDENTIFIANTS = frozenset(
    {
        "id", "call_id", "tool_call_id", "tool_use_id", "id_appel", "response_id",
        "previous_response_id", "request_id", "system_fingerprint", "signature",
        "thought_signature", "thoughtsignature", "encrypted_content", "cle_idempotence",
    }
)  # fmt: skip
#: Préfixes d'identifiants des fournisseurs (OpenAI, Anthropic, llama.cpp, vLLM…).
PREFIXES_IDENTIFIANTS = (
    "chatcmpl-", "cmpl-", "call_", "call-", "toolu_", "msg_", "resp_", "req_", "fc_", "rs_",
    "run_", "batch_",
)  # fmt: skip
#: Fenêtre de texte, avant un jeton, où chercher le nom du champ qui le porte.
_FENETRE_CHAMP = 80
_CHAMP_AVANT = re.compile(
    r"(?:\\*[\"'])?(?P<champ>[A-Za-z_][A-Za-z0-9_]*)(?:\\*[\"'])?\s*[:=]\s*(?:\\*[\"'])?$"
)


def _champ_identifiant(texte: str, debut: int) -> bool:
    """Le jeton qui commence à ``debut`` est-il la valeur d'un champ d'identifiant ?"""
    m = _CHAMP_AVANT.search(texte[max(0, debut - _FENETRE_CHAMP) : debut])
    return m is not None and m.group("champ").lower() in CHAMPS_IDENTIFIANTS


_ULID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
_HEXA = re.compile(r"[0-9a-f]+")


def _jeton_suspect(jeton: str) -> bool:
    nu = jeton.rstrip("=")
    if nu.lower().startswith(PREFIXES_IDENTIFIANTS):
        # Identifiant de réponse ou d'appel d'outil d'un fournisseur (« chatcmpl-… »).
        return False
    morceaux = re.split(r"[-_]", nu)
    if len(morceaux) >= 3 and max(len(m) for m in morceaux) < 20:
        # Mots reliés par des tirets (« 20261208T213529Z-apres-restauration-6d1f… ») :
        # un identifiant lisible, pas une clé tirée au hasard.
        return False
    if len(morceaux) >= 2 and all(_ULID.fullmatch(m) or _HEXA.fullmatch(m) for m in morceaux):
        # Identifiant composé d'un ULID et d'entiers ou d'empreintes hexadécimales : clé
        # d'idempotence d'une action (« 01M9…ZA2G-1-0-1265d73af2367e09 »), pas un secret.
        return False
    return (
        any(c.islower() for c in nu)
        and any(c.isupper() for c in nu)
        and any(c.isdigit() for c in nu)
        and entropie(nu) >= SEUIL_ENTROPIE
    )


class ScannerSecrets:
    """Cherche des secrets dans des textes ; ignore les valeurs explicitement autorisées."""

    def __init__(self, autorisees: Iterable[str] = ()) -> None:
        self.autorisees = frozenset(a.strip().lower() for a in autorisees if a.strip())

    @classmethod
    def pour_depot(cls, depot: Path) -> ScannerSecrets:
        fichier = depot / FICHIER_AUTORISATIONS
        if not fichier.is_file():
            return cls()
        lignes = fichier.read_text(encoding="utf-8").splitlines()
        return cls(ligne.split("#", 1)[0] for ligne in lignes)

    def scanner(self, chemin: str, texte: str) -> list[Detection]:
        detections: list[Detection] = []
        vues: set[tuple[int, str]] = set()

        def ajouter(debut: int, regle: str, valeur: str) -> None:
            empreinte = _empreinte(valeur)
            if empreinte in self.autorisees or valeur.lower() in _VALEURS_FACTICES:
                return
            numero = texte.count("\n", 0, debut) + 1
            if (numero, empreinte) in vues:
                return
            vues.add((numero, empreinte))
            detections.append(Detection(chemin, numero, regle, empreinte))

        for motif in MOTIFS_CLES:
            for m in motif.finditer(texte):
                ajouter(m.start(), "clé connue", m.group(0))
        for m in _MOT_DE_PASSE.finditer(texte):
            ajouter(m.start(), "mot de passe", m.group("valeur"))
        for m in _URL_AVEC_IDENTIFIANTS.finditer(texte):
            ajouter(m.start(), "identifiants dans une URL", m.group("valeur"))
        for m in _JETON.finditer(texte):
            if _champ_identifiant(texte, m.start()):
                continue
            # Un chemin (« agents/alpha/kanban/cartes/01J… ») n'est pas une clé : chaque
            # segment est jugé séparément.
            position = m.start()
            for segment in m.group(0).split("/"):
                if len(segment) >= LONGUEUR_ENTROPIE and _jeton_suspect(segment):
                    ajouter(position, "entropie élevée", segment)
                position += len(segment) + 1
        return sorted(detections, key=lambda d: (d.chemin, d.ligne, d.regle))

    def scanner_octets(self, chemin: str, donnees: bytes) -> list[Detection]:
        """Contenu binaire ignoré ; texte UTF-8 scanné comme du texte."""
        try:
            texte = donnees.decode("utf-8")
        except UnicodeDecodeError:
            return []
        return self.scanner(chemin, texte)

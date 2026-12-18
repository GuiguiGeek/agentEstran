"""Filtre de masquage des secrets (ET-SEC-02), appliqué ici à la télémétrie.

Deux protections complémentaires :

- les **valeurs connues** (lues dans le coffre au démarrage) sont remplacées partout où elles
  apparaissent ;
- les **motifs de clés** courants (Anthropic, OpenAI, GitHub, Google, Slack, AWS, jetons
  Telegram, en-têtes ``Bearer``, clés privées PEM) sont repérés même s'ils sont inconnus.

Le même filtre servira aux journaux, aux exports et au contexte des modèles (lot 4).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Mapping
from typing import Any

REMPLACEMENT = "[secret masqué]"

#: Valeurs trop courtes pour être masquées sans abîmer du texte ordinaire.
LONGUEUR_MINIMALE = 8

MOTIFS_CLES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(m)
    for m in (
        r"sk-ant-[A-Za-z0-9_\-]{16,}",  # Anthropic
        r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}",  # OpenAI et compatibles
        r"gh[pousr]_[A-Za-z0-9]{30,}",  # GitHub
        r"github_pat_[A-Za-z0-9_]{30,}",
        r"estran_[A-Za-z0-9_\-]{40,}",  # jetons d'API des programmes clients (ADR 0096)
        r"AIza[0-9A-Za-z_\-]{30,}",  # Google
        r"xox[abpors]-[A-Za-z0-9\-]{10,}",  # Slack
        r"AKIA[0-9A-Z]{16}",  # AWS
        r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b",  # Telegram
        r"(?i)bearer\s+[A-Za-z0-9._\-~+/]{16,}=*",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    )
)


class Masqueur:
    """Remplace secrets connus et motifs de clés ; sûr entre fils d'exécution."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._verrou = threading.Lock()
        self._valeurs: frozenset[str] = frozenset()
        self._motif_valeurs: re.Pattern[str] | None = None
        self.ajouter_secrets(secrets)

    def ajouter_secrets(self, secrets: Iterable[str]) -> None:
        nouvelles = {s for s in secrets if len(s) >= LONGUEUR_MINIMALE}
        if not nouvelles:
            return
        with self._verrou:
            self._valeurs = self._valeurs | nouvelles
            # Les plus longues d'abord : un secret qui en contient un autre est masqué entier.
            alternatives = sorted(self._valeurs, key=len, reverse=True)
            self._motif_valeurs = re.compile("|".join(re.escape(v) for v in alternatives))

    def texte(self, texte: str) -> str:
        motif = self._motif_valeurs
        if motif is not None:
            texte = motif.sub(REMPLACEMENT, texte)
        for cle in MOTIFS_CLES:
            texte = cle.sub(REMPLACEMENT, texte)
        return texte

    def valeur(self, valeur: Any) -> Any:
        """Masque récursivement les chaînes d'une valeur JSON (dict, liste, scalaire)."""
        if isinstance(valeur, str):
            return self.texte(valeur)
        if isinstance(valeur, Mapping):
            return {cle: self.valeur(v) for cle, v in valeur.items()}
        if isinstance(valeur, list | tuple):
            return [self.valeur(v) for v in valeur]
        return valeur

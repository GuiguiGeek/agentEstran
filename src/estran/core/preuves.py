"""Preuves des souvenirs : paroles du propriétaire et vérification des citations (ADR 0095).

Le curateur doit justifier chaque souvenir par des extraits, mot pour mot, de ce que le
propriétaire a écrit. Ce module dit quelles paroles comptent et vérifie mécaniquement que les
extraits cités s'y trouvent. Les résultats d'outils, les pages web, les livrables, les
réponses d'Estran et le texte rédigé par un modèle ne sont jamais des paroles du propriétaire :
une page piégée ne peut donc pas fabriquer une « préférence du propriétaire ».

Paroles retenues :

- les messages que le propriétaire envoie à la carte pendant la boucle (interface, Telegram,
  réponse à une question, consigne jointe à un refus d'approbation) ;
- la carte elle-même si le propriétaire l'a créée : sa ``demande`` quand un modèle en a rédigé
  le titre et la description (accueil conversationnel), sinon son titre et sa description,
  sans le rappel des échanges précédents qu'une ancienne carte de conversation y ajoutait.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence

from estran.interfaces.types import Carte

__all__ = [
    "MARQUE_CONTEXTE_CONVERSATION",
    "normaliser",
    "paroles_proprietaire",
    "verifier_preuves",
]

#: Début du rappel des échanges précédents ajouté à la description d'une carte confiée depuis
#: l'accueil (``api/conversations.py``) : il contient des réponses d'Estran et des livrables.
MARQUE_CONTEXTE_CONVERSATION = "Contexte de la conversation « "

_GUILLEMETS = str.maketrans(
    {
        "«": '"', "»": '"', "“": '"', "”": '"', "„": '"', "‟": '"',
        "‘": "'", "’": "'", "‚": "'", "‛": "'", "`": "'",
        "\u00a0": " ", "\u202f": " ", "–": "-", "—": "-",
    }
)  # fmt: skip
_ESPACES = re.compile(r"\s+")
_POINTS_DE_SUSPENSION = re.compile(r"\s*(?:…|\.\.\.|\[…\]|\[\.\.\.\])\s*")
#: Ponctuation et guillemets que le modèle ajoute volontiers autour d'un extrait.
_BORDS = " \"'.,;:!?()[]-*>"


def normaliser(texte: str) -> str:
    """Forme comparable : Unicode NFKC, casse ignorée, guillemets et espaces unifiés."""
    texte = unicodedata.normalize("NFKC", texte).translate(_GUILLEMETS).casefold()
    return _ESPACES.sub(" ", texte).strip()


def paroles_proprietaire(carte: Carte | None, messages: Iterable[str] = ()) -> list[str]:
    """Textes écrits par le propriétaire pour cette boucle, sans doublon, dans l'ordre."""
    paroles: list[str] = []
    if carte is not None and carte.auteur == "proprietaire":
        if carte.demande is not None:
            paroles.append(carte.demande)
        else:
            paroles.append(carte.titre)
            description = carte.description.split(MARQUE_CONTEXTE_CONVERSATION, 1)[0]
            paroles.append(description)
    paroles += [str(m) for m in messages]
    return [p for p in dict.fromkeys(p.strip() for p in paroles) if p]


def _fragments(citation: str) -> list[str]:
    """Une citation peut sauter un passage par « … » : chaque morceau doit se retrouver."""
    morceaux = (normaliser(m).strip(_BORDS) for m in _POINTS_DE_SUSPENSION.split(citation))
    return [m for m in morceaux if m]


def verifier_preuves(
    citations: Sequence[str], paroles: Sequence[str], longueur_min: int = 6
) -> tuple[list[str], list[str]]:
    """Sépare les citations retrouvées des autres : ``(retrouvees, introuvables)``.

    Une citation est retrouvée si chacun de ses morceaux (séparés par « … ») figure, après
    normalisation, dans une même parole du propriétaire. Une citation trop courte (moins de
    ``longueur_min`` caractères utiles, comme « oui ») ne prouve rien : elle est ignorée,
    sans compter comme introuvable.
    """
    textes = [normaliser(p) for p in paroles]
    retrouvees: list[str] = []
    introuvables: list[str] = []
    for citation in dict.fromkeys(c.strip() for c in citations):
        morceaux = _fragments(citation)
        if sum(len(m) for m in morceaux) < max(1, longueur_min):
            continue
        if any(all(m in t for m in morceaux) for t in textes):
            retrouvees.append(citation)
        else:
            introuvables.append(citation)
    return retrouvees, introuvables

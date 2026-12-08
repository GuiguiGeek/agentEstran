"""Analyse de la requête avant les trois recherches (spécifications techniques 7.2).

Par règles, sans modèle : noms propres (majuscule hors début de phrase), identifiants de
code (``CamelCase``, ``snake_case``, ``point.separe``), termes porteurs de sens. Les
hashtags candidats sont les termes et noms propres normalisés comme des hashtags. Un modèle
léger pourra compléter l'analyse (option prévue par la spécification) sans changer ce format.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from estran.modules.rag.etiquetage import normaliser_hashtag
from estran.modules.rag.normalisation import termes

_IDENTIFIANT = re.compile(
    r"\b(?:[A-Za-z]+[a-z0-9][A-Z]\w*|[a-z0-9]+(?:_[a-z0-9]+)+|[a-z]\w*(?:\.[a-z]\w*)+)\b"
)
_MOT_MAJUSCULE = re.compile(r"\b[A-ZÀ-Ý][\wÀ-ÿ'-]+")


@dataclass(frozen=True)
class AnalyseRequete:
    texte: str
    termes: list[str] = field(default_factory=list)
    noms_propres: list[str] = field(default_factory=list)
    identifiants: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)


def analyser_requete(requete: str, synonymes: dict[str, str] | None = None) -> AnalyseRequete:
    identifiants = list(dict.fromkeys(_IDENTIFIANT.findall(requete)))
    noms: list[str] = []
    for phrase in re.split(r"(?<=[.!?])\s+", requete.strip()):
        for position, trouve in enumerate(_MOT_MAJUSCULE.finditer(phrase)):
            premier = position == 0 and trouve.start() == 0
            # En début de phrase, la majuscule ne dit rien… sauf si le mot est tout en capitales.
            if (not premier or trouve.group().isupper()) and trouve.group() not in noms:
                noms.append(trouve.group())
    liste = list(dict.fromkeys(termes(requete)))
    hashtags = list(
        dict.fromkeys(
            h for h in (normaliser_hashtag(t, synonymes) for t in [*noms, *liste]) if len(h) >= 3
        )
    )
    return AnalyseRequete(
        texte=requete, termes=liste, noms_propres=noms, identifiants=identifiants,
        hashtags=hashtags,
    )  # fmt: skip

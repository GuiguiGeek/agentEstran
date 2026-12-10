"""Fusion des trois niveaux et mise en forme balisée (étape 3.5, EF-RAG-08).

**Reciprocal Rank Fusion pondérée** : une portion classée au rang *r* (à partir de 1) par un
niveau de poids *w* reçoit *w / (k + r)* ; les contributions s'additionnent. Seuls les rangs
comptent, pas les scores bruts, qui ne sont pas comparables d'un niveau à l'autre (cosinus,
IDF, distance d'édition). *k* = 60, valeur usuelle de la littérature.

Une portion trouvée par plusieurs niveaux reçoit en plus un bonus multiplicatif
(``bonus_multi`` par niveau supplémentaire, 10 % par défaut) : l'accord des niveaux est un
bon indice de pertinence.

Poids par défaut : vectoriel 1, hashtags 0,7, texte 1 (spécifications techniques 7.2).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from typing import ClassVar

from estran.interfaces.types import Portion, ResultatRecherche
from estran.modules.rag.decoupage import estimer_tokens

VECTORIEL = "vectoriel"
HASHTAGS = "hashtags"
TEXTE = "texte"
POIDS_PAR_DEFAUT: dict[str, float] = {VECTORIEL: 1.0, HASHTAGS: 0.7, TEXTE: 1.0}


@dataclass
class FusionRRF:
    """Implémentation par défaut du contrat ``Fusion``."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Fusion": "0.1.0"}

    k: int = 60
    bonus_multi: float = 0.1
    poids_par_defaut: dict[str, float] = field(default_factory=lambda: dict(POIDS_PAR_DEFAUT))

    def fusionner(
        self,
        listes: Mapping[str, Sequence[ResultatRecherche]],
        poids: Mapping[str, float] | None = None,
    ) -> list[ResultatRecherche]:
        poids_effectifs = {**self.poids_par_defaut, **(poids or {})}
        cumuls: dict[str, float] = {}
        niveaux: dict[str, int] = {}
        for niveau, resultats in listes.items():
            w = poids_effectifs.get(niveau, 1.0)
            if w <= 0:
                continue
            vus: set[str] = set()
            for rang, resultat in enumerate(resultats, start=1):
                if resultat.portion_id in vus:
                    continue
                vus.add(resultat.portion_id)
                cumuls[resultat.portion_id] = cumuls.get(resultat.portion_id, 0.0) + w / (
                    self.k + rang
                )
                niveaux[resultat.portion_id] = niveaux.get(resultat.portion_id, 0) + 1
        scores = {p: s * (1 + self.bonus_multi * (niveaux[p] - 1)) for p, s in cumuls.items()}
        classes = sorted(scores.items(), key=lambda e: (-e[1], e[0]))
        return [ResultatRecherche(portion_id=p, score=round(s, 8)) for p, s in classes]


def mettre_en_forme(
    portions: Sequence[Portion],
    budget_tokens: int = 2000,
    dates: Mapping[str, datetime] | None = None,
) -> str:
    """Portions balisées comme données, dans l'ordre reçu, jusqu'au budget de tokens.

    Chaque portion porte sa source, son emplacement (chemin et titres) et, si connue, sa
    date d'indexation : le modèle peut citer d'où vient l'information (EF-RAG-09). Le texte
    est échappé : une portion ne peut ni fermer sa balise ni en ouvrir une autre (ET-SEC,
    injection indirecte).
    """
    morceaux: list[str] = []
    utilises = 0
    for portion in portions:
        attributs = [f'source="{escape(portion.source)}"', f'chemin="{escape(portion.chemin)}"']
        if portion.titres:
            attributs.append(f'titres="{escape(" > ".join(portion.titres))}"')
        if dates and portion.id in dates:
            attributs.append(f'indexe_le="{dates[portion.id].date().isoformat()}"')
        bloc = f"<portion {' '.join(attributs)}>\n{escape(portion.texte, quote=False)}\n</portion>"
        cout = estimer_tokens(bloc)
        if utilises + cout > budget_tokens:
            if morceaux:
                break
            # La première portion est toujours donnée, tronquée au budget.
            reste = max(0, budget_tokens - estimer_tokens(bloc) + estimer_tokens(portion.texte))
            texte = portion.texte[: reste * 4].rstrip() + " […]"
            bloc = f"<portion {' '.join(attributs)}>\n{escape(texte, quote=False)}\n</portion>"
        morceaux.append(bloc)
        utilises += cout
    if not morceaux:
        return ""
    return '<documents nature="donnees">\n' + "\n".join(morceaux) + "\n</documents>"

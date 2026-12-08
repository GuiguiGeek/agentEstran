"""Mesure du rappel@k du RAG sur un jeu de questions de référence (ET-RAG-05).

Fichier YAML par projet ::

    k: 10                       # facultatif, 10 par défaut
    questions:
      - question: Comment le kanban protège-t-il une carte prise par un agent ?
        attendus: [estran/docs/adr/0006-kanban.md]    # source/chemin d'un document
      - question: Qui relance un agent tombé ?
        attendus: [estran/src/estran/core/superviseur.py]

Une question est réussie si au moins une portion d'un document attendu figure dans les *k*
premiers résultats ; le rappel est la part des documents attendus retrouvés, moyennée sur les
questions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from estran.modules.rag.pipeline import MoteurRag


class QuestionReference(BaseModel):
    question: str
    attendus: list[str] = Field(min_length=1)


class JeuReference(BaseModel):
    k: int = Field(default=10, ge=1)
    questions: list[QuestionReference] = Field(min_length=1)


def charger_jeu(chemin: Path) -> JeuReference:
    return JeuReference.model_validate(yaml.safe_load(chemin.read_text(encoding="utf-8")))


@dataclass
class ResultatQuestion:
    question: str
    rappel: float
    manquants: list[str]


@dataclass
class RapportRappel:
    k: int
    rappel: float
    questions: list[ResultatQuestion] = field(default_factory=list)


async def evaluer(
    moteur: MoteurRag, questions: Sequence[QuestionReference], k: int = 10
) -> RapportRappel:
    details: list[ResultatQuestion] = []
    for q in questions:
        resultats = await moteur.rechercher(q.question, k)
        trouves = {f"{r.portion.source}/{r.portion.chemin}" for r in resultats}
        manquants = [a for a in q.attendus if a not in trouves]
        rappel = 1 - len(manquants) / len(q.attendus)
        details.append(ResultatQuestion(q.question, rappel, manquants))
    moyenne = sum(d.rappel for d in details) / len(details) if details else 0.0
    return RapportRappel(k=k, rappel=moyenne, questions=details)

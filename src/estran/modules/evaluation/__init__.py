"""Harnais d'évaluation interne (EF-QUA-06) : perte après compaction (étape 2.7, ADR 0031).

Le rappel@k du RAG reste dans ``estran.modules.rag.evaluation``.
"""

from estran.modules.evaluation.compaction import (
    JeuScenarios,
    RapportPerte,
    ResultatScenario,
    charger_scenarios,
    construire_contexte,
    evaluer_perte,
)

__all__ = [
    "JeuScenarios",
    "RapportPerte",
    "ResultatScenario",
    "charger_scenarios",
    "construire_contexte",
    "evaluer_perte",
]

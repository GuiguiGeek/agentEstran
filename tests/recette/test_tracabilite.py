"""Recette : chaque exigence DOIT a un test ou un scénario documenté (13.2, ET-QUA-06).

La matrice est générée par ``evals/tracabilite.py`` depuis ``docs/exigences/exigences.yaml``.
Les seuls écarts admis sont ceux de ``ECARTS_LOT_1`` (``docs/recette/lot-1.md``) et, tous lots
confondus, de ``ECARTS`` (``docs/recette/lot-7.md``, ADR 0046) : fermer un écart oblige à le
retirer d'ici, en ouvrir un nouveau fait échouer ce test.
"""

from __future__ import annotations

import functools
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

RACINE = Path(__file__).resolve().parents[2]

#: Lot 1 : plus aucun écart depuis le lot 7 (EF-PLT-02 fermé par le catalogue des outils).
ECARTS_LOT_1: dict[str, str] = {}

#: Tous lots confondus : exigences DOIT encore sans test, avec ce qui les fermera (lot 7).
#: Fermer un écart oblige à le retirer d'ici ; en ouvrir un nouveau fait échouer le test.
ECARTS: dict[str, str] = {
    "EF-RAG-02": "connecteur e-mail IMAP (lot 7, PR RAG)",
    "EF-RAG-03": "surveillance périodique des sources (lot 7, PR RAG)",
    "EF-RAG-09": "consigne de citation des sources (lot 7, PR RAG)",
    "EF-RAG-10": "retrait d'une source entière (lot 7, PR RAG)",
    "EF-RAG-12": "requête d'essai depuis le tableau de bord (lot 7, PR RAG)",
    "EF-RAG-13": "réindexation en tâche de fond au changement d'embedding (lot 7, PR RAG)",
    "EF-QUA-03": "bible consultable depuis le tableau de bord (lot 7, PR interface)",
    "EF-GUI-03": "formulaires de configuration (lot 7, PR interface)",
    "EF-GUI-04": "actions fréquentes en deux clics (lot 7, PR interface)",
    "EF-GUI-05": "confirmations nommant ce qui est supprimé (lot 7, PR interface)",
    "EF-GUI-06": "système de composants unique vérifié (lot 7, PR interface)",
}


def _tracabilite() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "tracabilite", RACINE / "evals" / "tracabilite.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["tracabilite"] = module
    spec.loader.exec_module(module)
    return module


@functools.cache
def _lignes() -> list[Any]:
    lignes: list[Any] = _tracabilite().construire(RACINE)
    return lignes


def test_et_qua_06_exigences_doit_du_lot_1_couvertes() -> None:
    lignes = _lignes()
    lot_1 = [x for x in lignes if x.lot == 1 and x.niveau == "DOIT"]
    assert len(lot_1) >= 45
    manquantes = {x.id for x in lot_1 if not x.couverte}
    assert manquantes == set(ECARTS_LOT_1), (
        f"nouveaux écarts : {sorted(manquantes - set(ECARTS_LOT_1))} ; "
        f"écarts fermés à retirer : {sorted(set(ECARTS_LOT_1) - manquantes)}"
    )


def test_et_qua_06_exigences_doit_de_tous_les_lots_couvertes() -> None:
    lignes = _lignes()
    doit = [x for x in lignes if x.niveau == "DOIT"]
    assert len(doit) >= 200
    manquantes = {x.id for x in doit if not x.couverte}
    assert manquantes == set(ECARTS), (
        f"nouveaux écarts : {sorted(manquantes - set(ECARTS))} ; "
        f"écarts fermés à retirer : {sorted(set(ECARTS) - manquantes)}"
    )


def test_ecarts_documentes_dans_le_rapport_de_recette() -> None:
    rapport = (RACINE / "docs" / "recette" / "lot-1.md").read_text(encoding="utf-8")
    for identifiant in ECARTS_LOT_1:
        assert identifiant in rapport


def test_ecarts_documentes_dans_le_rapport_du_lot_7() -> None:
    rapport = (RACINE / "docs" / "recette" / "lot-7.md").read_text(encoding="utf-8")
    for identifiant in ECARTS:
        assert f"| {identifiant} |" in rapport


def test_matrice_complete_generee() -> None:
    module = _tracabilite()
    texte = module.markdown(_lignes())
    assert texte.count("\n| EF-") >= 200

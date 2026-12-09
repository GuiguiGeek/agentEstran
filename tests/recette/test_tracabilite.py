"""Recette du lot 1 : chaque exigence DOIT a un test ou un scénario documenté (13.2, ET-QUA-06).

La matrice est générée par ``evals/tracabilite.py`` depuis ``docs/exigences/exigences.yaml``.
Les seuls écarts admis sont ceux de ``ECARTS_LOT_1``, décrits dans ``docs/recette/lot-1.md`` :
fermer un écart oblige à le retirer d'ici, en ouvrir un nouveau fait échouer ce test.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

RACINE = Path(__file__).resolve().parents[2]

ECARTS_LOT_1 = {
    "EF-PLT-02": "aucun outil dépendant de la plateforme avant l'étape 4.5 (outils, bac à sable)",
    "EF-ACC-06": "aucun graphique dans l'interface du lot 1 (ECharts au lot 5, ET-UI-02)",
    "EF-VER-07": "liaison du dépôt d'état à GitHub depuis l'interface pas encore faite",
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


def test_et_qua_06_exigences_doit_du_lot_1_couvertes() -> None:
    lignes = _tracabilite().construire(RACINE)
    lot_1 = [x for x in lignes if x.lot == 1 and x.niveau == "DOIT"]
    assert len(lot_1) >= 45
    manquantes = {x.id for x in lot_1 if not x.couverte}
    assert manquantes == set(ECARTS_LOT_1), (
        f"nouveaux écarts : {sorted(manquantes - set(ECARTS_LOT_1))} ; "
        f"écarts fermés à retirer : {sorted(set(ECARTS_LOT_1) - manquantes)}"
    )


def test_ecarts_documentes_dans_le_rapport_de_recette() -> None:
    rapport = (RACINE / "docs" / "recette" / "lot-1.md").read_text(encoding="utf-8")
    for identifiant in ECARTS_LOT_1:
        assert identifiant in rapport


def test_matrice_complete_generee() -> None:
    module = _tracabilite()
    texte = module.markdown(module.construire(RACINE))
    assert texte.count("\n| EF-") >= 200

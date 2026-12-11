"""Configuration de l'application de bureau Tauri (ADR 0044, ADR 0056)."""

from __future__ import annotations

import json
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]


def test_prototype_non_gele_dans_la_fenetre() -> None:
    conf = json.loads((DEPOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text("utf-8"))
    securite = conf["app"]["security"]
    assert securite.get("freezePrototype", False) is False, (
        "freezePrototype gèle Object.prototype dans l'interface du cœur : ECharts (tslib "
        "__extends) plante alors sur Coûts, Machine et Observation (ADR 0056)."
    )

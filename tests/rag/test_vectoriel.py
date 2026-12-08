"""Index vectoriel sqlite-vec : recherche, filtres, un index par modèle et bascule (3.2)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from estran.interfaces import ErreurPermanente, IndexVectoriel
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.vectoriel import (
    ACTIF,
    CONSTRUCTION,
    IndexVectorielSQLite,
    modele_actif,
    nom_table,
)


@pytest.fixture
def base(tmp_path: Path) -> BaseRag:
    return BaseRag(tmp_path / "rag.db")


def test_recherche_et_filtres(base: BaseRag) -> None:
    idx = IndexVectorielSQLite(base, "modele-a@1", 3)
    assert isinstance(idx, IndexVectoriel)
    asyncio.run(idx.inserer("x", [1, 0, 0], source="docs"))
    asyncio.run(idx.inserer("y", [0.8, 0.6, 0], source="code"))
    asyncio.run(idx.inserer("z", [0, 0, 1], source="docs"))
    resultats = asyncio.run(idx.chercher([1, 0.1, 0], 2))
    assert [r.portion_id for r in resultats] == ["x", "y"]
    assert resultats[0].score > resultats[1].score > 0
    filtres = asyncio.run(idx.chercher([1, 0.1, 0], 2, {"source": "docs"}))
    assert [r.portion_id for r in filtres] == ["x", "z"]
    with pytest.raises(ErreurPermanente):
        idx.chercher_sync([1, 0, 0], 2, {"chemin": "a"})
    assert idx.chercher_sync([1, 0, 0], 0) == []


def test_remplacement_et_suppression(base: BaseRag) -> None:
    idx = IndexVectorielSQLite(base, "m", 2)
    idx.inserer_lot_sync([("a", [1, 0], ""), ("b", [0, 1], "")])
    idx.inserer_lot_sync([("a", [0, 1], "")])
    assert idx.nombre() == 2
    assert {r.portion_id for r in idx.chercher_sync([0, 1], 2)} == {"a", "b"}
    asyncio.run(idx.supprimer("a"))
    assert [r.portion_id for r in idx.chercher_sync([0, 1], 5)] == ["b"]


def test_dimension_verifiee(base: BaseRag) -> None:
    idx = IndexVectorielSQLite(base, "m", 2)
    with pytest.raises(ErreurPermanente):
        idx.inserer_lot_sync([("a", [1, 0, 0], "")])
    with pytest.raises(ErreurPermanente):
        IndexVectorielSQLite(base, "m", 3)


def test_ragp01_nouveau_modele_construit_a_cote_puis_bascule(base: BaseRag) -> None:
    ancien = IndexVectorielSQLite(base, "e5@1", 2)
    ancien.inserer_lot_sync([("a", [1, 0], "")])
    assert ancien.etat == ACTIF and modele_actif(base) == "e5@1"

    nouveau = IndexVectorielSQLite(base, "e5@2", 3)
    assert nouveau.etat == CONSTRUCTION and modele_actif(base) == "e5@1"
    nouveau.inserer_lot_sync([("a", [0, 0, 1], "")])
    assert [r.portion_id for r in ancien.chercher_sync([1, 0], 1)] == ["a"]  # sert toujours

    nouveau.activer()
    assert modele_actif(base) == "e5@2" and nouveau.etat == ACTIF
    tables = base.lire(
        lambda c: [r[0] for r in c.execute("SELECT name FROM sqlite_master").fetchall()]
    )
    assert nom_table("e5@1") not in tables


def test_persistance_et_reouverture(tmp_path: Path) -> None:
    IndexVectorielSQLite(tmp_path / "rag.db", "m", 2).inserer_lot_sync([("a", [1, 0], "")])
    rouvert = IndexVectorielSQLite(tmp_path / "rag.db", "m", 2)
    assert rouvert.nombre() == 1 and rouvert.etat == ACTIF


def test_nom_table_sur() -> None:
    assert nom_table("Multilingual-E5@761b; DROP TABLE x").startswith("vec_multilingual_e5_761b")
    assert nom_table("a") != nom_table("A")

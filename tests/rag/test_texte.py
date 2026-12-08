"""Index plein texte flou : trigrammes et distance d'édition (étape 3.3, EF-RAG-07)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from estran.interfaces import IndexTexte
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.texte import IndexTexteSQLite

PORTIONS = {
    "p1": "Guillaume Lefèvre a conçu l'Ordonnanceur du kanban.",
    "p2": "La boucle principale appelle le modèle léger.",
    "p3": "Le superviseur relance les agents tombés.",
    "p4": "Rendez-vous avec Éléonore Kerguelen à Douarnenez.",
}


@pytest.fixture
def index(tmp_path: Path) -> IndexTexteSQLite:
    idx = IndexTexteSQLite(tmp_path / "rag.db")
    for pid, texte in PORTIONS.items():
        asyncio.run(idx.inserer(pid, texte))
    return idx


def premiers(idx: IndexTexteSQLite, requete: str, tolerance: int = 2) -> list[str]:
    return [r.portion_id for r in asyncio.run(idx.chercher(requete, 3, tolerance))]


def test_contrat(index: IndexTexteSQLite) -> None:
    assert isinstance(index, IndexTexte)


def test_exact_casse_et_accents_ignores(index: IndexTexteSQLite) -> None:
    assert premiers(index, "eleonore")[0] == "p4"
    assert premiers(index, "ORDONNANCEUR")[0] == "p1"


def test_fragment_par_trigrammes(index: IndexTexteSQLite) -> None:
    assert premiers(index, "superviseu")[0] == "p3"


def test_nom_propre_mal_orthographie(index: IndexTexteSQLite) -> None:
    assert premiers(index, "Kerguelenn")[0] == "p4"
    assert premiers(index, "Douarnens")[0] == "p4"  # deux fautes
    assert premiers(index, "Lefebvre")[0] == "p1"
    assert premiers(index, "Kerguelenn", tolerance=0) == []


def test_mots_courts_moins_toleres(index: IndexTexteSQLite) -> None:
    # « boule » (5 lettres) n'a droit qu'à une faute : « boucle » est à 1, retenu.
    assert premiers(index, "boule")[0] == "p2"
    assert "p2" not in premiers(index, "boxle")


def test_suppression_et_remplacement(index: IndexTexteSQLite) -> None:
    asyncio.run(index.supprimer("p4"))
    assert premiers(index, "Kerguelen") == []
    asyncio.run(index.inserer("p1", "Texte remplacé sur les marées."))
    assert premiers(index, "Ordonnanceur") == []
    assert premiers(index, "marees") == ["p1"]
    assert index.nombre_portions() == 3


def test_requete_vide_ou_syntaxe_fts(index: IndexTexteSQLite) -> None:
    assert premiers(index, "le la les") == []
    assert asyncio.run(index.chercher('kanban" OR NEAR(x', 3)) != []


def test_base_partagee(tmp_path: Path) -> None:
    base = BaseRag(tmp_path / "rag.db")
    a = IndexTexteSQLite(base)
    a.inserer_sync("x", "persistance")
    assert IndexTexteSQLite(base).chercher_sync("persistance", 1)[0].portion_id == "x"
    base.fermer()

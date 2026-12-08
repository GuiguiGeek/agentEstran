"""Voisins sémantiques des hashtags et file d'embedding partagée (EF-RAG-06, ET-RAG-02)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from estran.interfaces import Embedder
from estran.modules.rag.etiquetage import IndexHashtags
from estran.modules.rag.file_embedding import FileEmbedding, VerrouFichier
from estran.modules.rag.stockage import BaseRag
from estran.modules.rag.voisins import VoisinsHashtags, fusionner_cibles

#: Petit espace sémantique fait main : mer, code, cuisine.
AXES = {
    "maree": [1, 0, 0], "ocean": [0.95, 0.1, 0], "coefficient": [0.9, 0.2, 0],
    "python": [0, 1, 0], "kanban": [0.1, 0.9, 0.1], "recette": [0, 0, 1],
}  # fmt: skip


class EmbedderAxes:
    identifiant_modele = "axes@1"
    dimension = 3

    def __init__(self) -> None:
        self.appels: list[tuple[list[str], bool]] = []

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        self.appels.append((list(textes), requete))
        sortie = []
        for texte in textes:
            v = np.asarray(AXES.get(texte, [0.3, 0.3, 0.3]), dtype=np.float32)
            sortie.append((v / np.linalg.norm(v)).tolist())
        return sortie


def test_voisins_semantiques(tmp_path: Path) -> None:
    base = BaseRag(tmp_path / "rag.db")
    embedder = EmbedderAxes()
    voisins = VoisinsHashtags(base, embedder)
    assert asyncio.run(voisins.mettre_a_jour(["ocean", "coefficient", "python", "recette"])) == 4
    assert asyncio.run(voisins.mettre_a_jour(["ocean", "kanban"])) == 1  # seul « kanban »
    assert all(requete for _, requete in embedder.appels)

    proches = asyncio.run(voisins.voisins(["maree"]))
    assert set(proches) == {"ocean", "coefficient"} and proches["ocean"] > proches["coefficient"]
    assert "python" in asyncio.run(voisins.voisins(["kanban"]))
    assert "kanban" not in asyncio.run(voisins.voisins(["kanban"]))  # pas lui-même
    assert asyncio.run(voisins.voisins(["recette"], seuil=0.99)) == {}
    assert asyncio.run(voisins.voisins([])) == {}


def test_recherche_par_voisins(tmp_path: Path) -> None:
    base = BaseRag(tmp_path / "rag.db")
    index = IndexHashtags(base)
    index.inserer_sync("plage", ["ocean", "sable"])
    index.inserer_sync("code", ["python"])
    voisins = VoisinsHashtags(base, EmbedderAxes())
    asyncio.run(voisins.mettre_a_jour(["ocean", "sable", "python"]))
    assert index.chercher_sync(["maree"], 5) == []  # aucune correspondance exacte ni approchée
    proches = asyncio.run(voisins.voisins(["maree"]))
    assert [r.portion_id for r in index.chercher_sync(["maree"], 5, proches)] == ["plage"]

    index.supprimer_sync("plage")
    voisins.oublier_absents()
    assert voisins.connus() == {"python"}


def test_fusionner_cibles() -> None:
    assert fusionner_cibles(["a"], {"a": 0.9, "b": 0.9}) == {"a": 1.0, "b": pytest.approx(0.72)}


class EmbedderLent:
    identifiant_modele = "lent@1"
    dimension = 1

    def __init__(self, journal: list[str], nom: str) -> None:
        self.journal = journal
        self.nom = nom

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        self.journal.append(f"{self.nom}:{'requete' if requete else 'lot'}:debut")
        await asyncio.sleep(0.02)
        self.journal.append(f"{self.nom}:{'requete' if requete else 'lot'}:fin")
        return [[1.0] for _ in textes]


def test_file_requetes_prioritaires_et_lots(tmp_path: Path) -> None:
    journal: list[str] = []
    file = FileEmbedding(EmbedderLent(journal, "a"), tmp_path / "e.lock", taille_lot_fond=2,
                         attente=0.001)  # fmt: skip
    assert isinstance(file, Embedder)

    async def scenario() -> None:
        indexation = asyncio.create_task(file.vectoriser([f"t{i}" for i in range(6)]))
        await asyncio.sleep(0.005)
        assert await file.vectoriser(["q"], requete=True) == [[1.0]]
        assert len(await indexation) == 6

    asyncio.run(scenario())
    assert file.lots_fond == 3
    # La requête passe juste après le lot en cours, avant les lots suivants.
    assert journal.index("a:requete:debut") == 2
    # Jamais deux calculs en même temps.
    assert all(journal[i].endswith("debut") for i in range(0, len(journal), 2))


def test_file_partagee_entre_deux_agents(tmp_path: Path) -> None:
    journal: list[str] = []
    verrou = tmp_path / "verrous" / "embedding.lock"
    a = FileEmbedding(EmbedderLent(journal, "a"), verrou, taille_lot_fond=1, attente=0.001)
    b = FileEmbedding(EmbedderLent(journal, "b"), verrou, taille_lot_fond=1, attente=0.001)

    async def scenario() -> None:
        await asyncio.gather(a.vectoriser(["1", "2", "3"]), b.vectoriser(["1", "2", "3"]))

    asyncio.run(scenario())
    # Deux « processus » (deux verrous sur le même fichier) ne calculent jamais ensemble.
    for i in range(0, len(journal), 2):
        assert journal[i].endswith("debut") and journal[i + 1].endswith("fin")
        assert journal[i].split(":")[0] == journal[i + 1].split(":")[0]


def test_verrou_entre_processus(tmp_path: Path) -> None:
    chemin = tmp_path / "e.lock"
    verrou = VerrouFichier(chemin)
    assert verrou.essayer()
    script = textwrap.dedent(f"""
        from pathlib import Path
        from estran.modules.rag.file_embedding import VerrouFichier
        print(VerrouFichier(Path({str(chemin)!r})).essayer())
    """)
    sortie = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert sortie.stdout.strip() == "False"
    verrou.liberer()
    sortie = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert sortie.stdout.strip() == "True"
    with pytest.raises(RuntimeError):
        verrou.essayer()
        verrou.essayer()

"""Pipeline RAG : indexation incrémentale, recherche à trois niveaux, rappel@k."""

from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from estran.modules.rag.connecteurs import ConnecteurDossier
from estran.modules.rag.evaluation import QuestionReference, charger_jeu, evaluer
from estran.modules.rag.normalisation import termes
from estran.modules.rag.pipeline import MoteurRag


class FauxEmbedder:
    """Sac de mots haché sur 64 dimensions : assez pour tester le classement sémantique."""

    identifiant_modele = "faux@1"
    dimension = 64

    def __init__(self) -> None:
        self.appels = 0

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        if not requete:  # seules les portions comptent (pas les requêtes ni les hashtags)
            self.appels += len(textes)
        sortie = []
        for texte in textes:
            v = np.zeros(self.dimension, dtype=np.float32)
            for mot in termes(texte):
                v[int(hashlib.md5(mot[:5].encode()).hexdigest(), 16) % self.dimension] += 1
            norme = float(np.linalg.norm(v)) or 1.0
            sortie.append((v / norme).tolist())
        return sortie


def ecrire(racine: Path, chemin: str, texte: str) -> None:
    fichier = racine / chemin
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(texte, encoding="utf-8")
    os.utime(fichier, ns=(hash(texte) & 0xFFFFFFF, hash(texte) & 0xFFFFFFF))


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    racine = tmp_path / "projet"
    ecrire(racine, "docs/kanban.md",
           "# Kanban\n\nChaque carte a un verrou à bail pris par un agent.\n\n"
           "## Escalade\n\nUn échec de validation fait monter la carte d'un niveau.")  # fmt: skip
    ecrire(racine, "docs/marees.md",
           "# Estran\n\nLa marée découvre l'estran deux fois par jour à Douarnenez.")  # fmt: skip
    ecrire(racine, "src/superviseur.py",
           "def relancer_agent(agent):\n    \"\"\"Relance un agent tombé.\"\"\"\n"
           "    return agent.redemarrer()\n")  # fmt: skip
    return racine


def moteur(tmp_path: Path) -> tuple[MoteurRag, FauxEmbedder]:
    embedder = FauxEmbedder()
    return MoteurRag(tmp_path / "agent" / "rag.db", embedder), embedder


def test_indexation_puis_recherche_trois_niveaux(tmp_path: Path, corpus: Path) -> None:
    m, _ = moteur(tmp_path)
    bilan = asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    assert bilan.documents == 3 and bilan.portions_nouvelles == 4
    assert m.statistiques() == {"portions": 4, "documents": 3, "sources": 1}

    resultats = asyncio.run(m.rechercher("verrou de la carte", 3))
    assert resultats[0].portion.chemin == "docs/kanban.md"
    assert resultats[0].portion.titres == ["Kanban"]
    assert set(resultats[0].niveaux) >= {"vectoriel", "texte"}

    # Nom propre mal orthographié : le plein texte flou le retrouve.
    noms = asyncio.run(m.rechercher("Douarnens", 1))
    assert noms[0].portion.chemin == "docs/marees.md" and "texte" in noms[0].niveaux

    contexte = asyncio.run(m.contexte("relancer un agent", budget_tokens=500, k=1))
    assert 'chemin="src/superviseur.py"' in contexte and "indexe_le=" in contexte


def test_indexation_incrementale(tmp_path: Path, corpus: Path) -> None:
    m, embedder = moteur(tmp_path)
    asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    avant = embedder.appels

    # Second passage, nouveau connecteur (redémarrage) : rien à refaire.
    bilan = asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    assert bilan.documents == 0 and embedder.appels == avant

    # Une section modifiée : seule sa portion est retraitée.
    ecrire(corpus, "docs/kanban.md",
           "# Kanban\n\nChaque carte a un verrou à bail pris par un agent.\n\n"
           "## Escalade\n\nAu-delà de deux escalades, la carte est bloquée.")  # fmt: skip
    (corpus / "docs" / "marees.md").unlink()
    bilan = asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    assert (bilan.portions_nouvelles, bilan.portions_inchangees) == (1, 1)
    assert bilan.portions_supprimees == 1
    assert embedder.appels == avant + 1
    restants = asyncio.run(m.rechercher("Douarnenez", 5))
    assert all(r.portion.chemin != "docs/marees.md" for r in restants)
    assert asyncio.run(m.rechercher("bloquée", 1))[0].portion.texte.endswith("bloquée.")


def test_doublons_et_filtre_par_source(tmp_path: Path, corpus: Path) -> None:
    m, _ = moteur(tmp_path)
    asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    copie = tmp_path / "copie"
    ecrire(copie, "marees.md",
           "# Estran\n\nLa marée découvre l'estran deux fois par jour à Douarnenez.")  # fmt: skip
    bilan = asyncio.run(m.indexer("copie", ConnecteurDossier(copie)))
    assert bilan.doublons == 1
    seuls = asyncio.run(m.rechercher("marée", 5, source="copie"))
    assert {r.portion.source for r in seuls} == {"copie"}


def test_rappel(tmp_path: Path, corpus: Path) -> None:
    m, _ = moteur(tmp_path)
    asyncio.run(m.indexer("projet", ConnecteurDossier(corpus)))
    jeu = tmp_path / "questions.yaml"
    jeu.write_text(
        "k: 2\nquestions:\n"
        "  - question: Qui relance un agent tombé ?\n    attendus: [projet/src/superviseur.py]\n"
        "  - question: Que se passe-t-il après un échec de validation ?\n"
        "    attendus: [projet/docs/kanban.md, projet/docs/absent.md]\n",
        encoding="utf-8",
    )
    reference = charger_jeu(jeu)
    rapport = asyncio.run(evaluer(m, reference.questions, reference.k))
    assert rapport.k == 2
    assert rapport.questions[0].rappel == 1.0
    assert rapport.questions[1].manquants == ["projet/docs/absent.md"]
    assert rapport.rappel == pytest.approx(0.75)
    vide = asyncio.run(evaluer(m, [QuestionReference(question="x", attendus=["a/b"])]))
    assert vide.rappel == 0.0


def test_cli_sans_modele(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from estran.cli import main

    code = main(["rag", "chercher", "x", "--racine", str(tmp_path), "--agent", "principal"])
    assert code == 1
    assert "telecharger" in capsys.readouterr().err


def test_jeu_de_reference_livre() -> None:
    jeu = charger_jeu(Path(__file__).resolve().parents[2] / "evals/rag/questions-estran.yaml")
    assert jeu.k == 10 and len(jeu.questions) >= 8


def test_filtrage_par_source_retrouve_source_minoritaire(tmp_path: Path) -> None:
    """50 documents très proches dans A et 2 dans B : rechercher(source='B') retrouve les 2."""
    dossier_a = tmp_path / "source_a"
    dossier_b = tmp_path / "source_b"
    dossier_a.mkdir()
    dossier_b.mkdir()
    for i in range(50):
        (dossier_a / f"doc_{i:02d}.md").write_text(
            f"# Architecture Estran {i}\n\nArchitecture Estran SQLite kanban boucle {i}.\n",
            encoding="utf-8",
        )
    (dossier_b / "guide_1.md").write_text(
        "# Guide Estran B1\n\nArchitecture Estran SQLite spécifique à la source B (un).\n",
        encoding="utf-8",
    )
    (dossier_b / "guide_2.md").write_text(
        "# Guide Estran B2\n\nArchitecture Estran SQLite spécifique à la source B (deux).\n",
        encoding="utf-8",
    )
    moteur = MoteurRag(tmp_path / "rag.db", FauxEmbedder())
    try:
        asyncio.run(moteur.indexer("A", ConnecteurDossier(dossier_a)))
        asyncio.run(moteur.indexer("B", ConnecteurDossier(dossier_b)))
        resultats = asyncio.run(moteur.rechercher("Architecture Estran SQLite", k=5, source="B"))
        chemins = {r.portion.chemin for r in resultats}
        assert chemins == {"guide_1.md", "guide_2.md"}
        assert all(r.portion.source == "B" for r in resultats)
    finally:
        moteur.base.fermer()

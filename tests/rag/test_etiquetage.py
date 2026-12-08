"""Hashtags : normalisation, étiquetage par règles et par modèle, index (étape 3.4)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest

from estran.core.appel_modeles import AppelModeles, ResultatAppel
from estran.core.registre_modeles import Role
from estran.interfaces import ErreurTemporaire, Etiqueteur
from estran.interfaces.types import MessageModele, Portion, ReponseModele
from estran.modules.rag.etiquetage import (
    EtiqueteurModele,
    EtiqueteurRegles,
    IndexHashtags,
    normaliser_hashtag,
)


def portion(texte: str, titres: list[str] | None = None, pid: str = "p") -> Portion:
    return Portion(id=pid, source="s", chemin="c", position=0, texte=texte, titres=titres or [])


@pytest.mark.parametrize(
    ("brut", "attendu"),
    [("#Agents", "agent"), ("Mémoire Transprojet", "memoire-transprojet"),
     ("agents_autonomes", "agent-autonome"), ("Jeux", "jeu"), ("chevaux", "cheval"),
     ("bus", "bus"), ("RaspberryPi", "raspberry-pi"), ("#  ", "")],
)  # fmt: skip
def test_normalisation(brut: str, attendu: str) -> None:
    assert normaliser_hashtag(brut) == attendu


def test_synonymes_du_projet() -> None:
    assert normaliser_hashtag("LLMs", {"llm": "modele-de-langage"}) == "modele-de-langage"


def test_etiqueteur_regles() -> None:
    e = EtiqueteurRegles()
    assert isinstance(e, Etiqueteur)
    p = portion(
        "Le KanbanSQLite verrouille les cartes. Le verrou à bail protège les cartes du kanban.",
        ["Kanban", "Verrous"],
    )
    hashtags = asyncio.run(e.etiqueter([p]))[0]
    assert hashtags[:2] == ["kanban", "verrou"]
    assert "carte" in hashtags and "kanban-sqlite" in hashtags
    assert 3 <= len(hashtags) <= 8


class FauxAppel:
    def __init__(self, reponses: list[str | Exception]) -> None:
        self.reponses = reponses
        self.messages: list[Sequence[MessageModele]] = []

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele], **_: Any
    ) -> ResultatAppel:
        assert role is Role.ETIQUETAGE
        self.messages.append(messages)
        reponse = self.reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return ResultatAppel(reponse=ReponseModele(contenu=reponse), modele="local")


def test_etiqueteur_modele_par_lots_avec_secours() -> None:
    faux = FauxAppel([
        'Voici : ```json\n{"1": ["Agents", "#Boucle", "Contexte", "agent"], "2": ["Relance"]}\n```',
        ErreurTemporaire("hors ligne"),
    ])  # fmt: skip
    e = EtiqueteurModele(cast(AppelModeles, faux), taille_lot=2)
    assert isinstance(e, Etiqueteur)
    portions = [
        portion("La boucle gère le contexte.", ["Boucle"]),
        portion("Le superviseur relance les agents.", ["Superviseur"]),
        portion("Les marées de l'estran.", ["Estran"]),
    ]
    resultat = asyncio.run(e.etiqueter(portions))
    assert resultat[0] == ["agent", "boucle", "contexte"]
    assert resultat[1][0] == "relance" and "superviseur" in resultat[1]  # complété par les règles
    assert "estran" in resultat[2]  # modèle indisponible : règles seules
    assert len(faux.messages) == 2
    assert '<portion numero="2" titres="Superviseur">' in str(faux.messages[0][1].contenu)


def test_reponse_inexploitable() -> None:
    faux = FauxAppel(["pas de JSON ici"])
    e = EtiqueteurModele(cast(AppelModeles, faux))
    assert "estran" in asyncio.run(e.etiqueter([portion("L'estran et la marée.")]))[0]


def test_index_hashtags(tmp_path: Path) -> None:
    idx = IndexHashtags(tmp_path / "rag.db")
    idx.inserer_sync("a", ["Kanban", "verrou", "carte"])
    idx.inserer_sync("b", ["boucle", "kanban"])
    idx.inserer_sync("c", ["boucle", "contexte", "compaction"])
    assert idx.hashtags_de("a") == ["kanban", "verrou", "carte"]
    assert [r.portion_id for r in idx.chercher_sync(["#Verrous"], 5)] == ["a"]
    assert next(r.portion_id for r in idx.chercher_sync(["kanban", "boucle"], 5)) == "b"
    # Approché : « compactions » est normalisé, « contextes » aussi ; « contexe » est voisin.
    assert [r.portion_id for r in idx.chercher_sync(["contexe"], 5)] == ["c"]
    asyncio.run(idx.supprimer("c"))
    assert asyncio.run(idx.chercher(["compaction"], 5)) == []
    assert idx.chercher_sync(["inconnu"], 5) == []

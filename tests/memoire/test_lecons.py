"""Leçons opérationnelles : pas de décroissance avec l'âge, part plafonnée (ADR 0088)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.cli import main
from estran.core.config import ConfigMemoire
from estran.core.curation import CONSIGNES_CURATEUR, Curation, lire_elements
from estran.core.memoire import InjecteurContexte, OutilRappel, priorite
from estran.interfaces.types import (
    Carte,
    DestinationCuration,
    ElementCuration,
    EtageMemoire,
    NatureSouvenir,
    Souvenir,
    SouvenirTrouve,
    StatutSouvenir,
)
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.persistance import DossierDonnees, initialiser

D = DestinationCuration
E = EtageMemoire
N = NatureSouvenir


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d.agent_db("principal")


@pytest.fixture
def memoire(base: Path) -> Iterator[MemoireSQLite]:
    m = MemoireSQLite(base)
    yield m
    m.fermer()


def carte() -> Carte:
    return Carte(projet="Estran", titre="Lancer les tests avec uv")


def injecteur(memoire: MemoireSQLite, quand: datetime, **config: Any) -> InjecteurContexte:
    return InjecteurContexte(memoire, None, ConfigMemoire(**config), horloge=lambda: quand)


# --- Priorité ---------------------------------------------------------------------------------


def test_une_lecon_ne_decroit_pas_avec_l_age() -> None:
    maintenant = datetime(2026, 12, 15, tzinfo=UTC)

    def t(jours: float, nature: N, confiance: float = 1.0) -> SouvenirTrouve:
        s = Souvenir(
            etage=E.PROJET, projet="p", contenu="c", nature=nature, confiance=confiance,
            cree_le=maintenant - timedelta(days=jours),
        )  # fmt: skip
        return SouvenirTrouve(souvenir=s, score=1.0)

    neuve, ancienne = (
        priorite(t(0, N.LECON), maintenant, 30),
        priorite(t(365, N.LECON), maintenant, 30),
    )
    assert ancienne == pytest.approx(neuve)
    assert ancienne > priorite(t(30, N.FAIT), maintenant, 30)
    # La confiance compte toujours.
    assert priorite(t(365, N.LECON, confiance=0.2), maintenant, 30) < ancienne


# --- Injection --------------------------------------------------------------------------------


def test_lecon_ancienne_garde_sa_place_face_a_un_fait(memoire: MemoireSQLite) -> None:
    """Critère d'acceptation de l'issue 136."""
    lecon = run(
        memoire.ecrire(
            Souvenir(
                etage=E.PROJET, projet="Estran", nature=N.LECON,
                contenu="Tests avec uv : toujours passer --no-sync.",
            )
        )
    )  # fmt: skip
    fait = run(
        memoire.ecrire(
            Souvenir(
                etage=E.PROJET, projet="Estran",
                contenu="Tests avec uv : la suite prend six minutes.",
            )
        )
    )  # fmt: skip
    plus_tard = datetime.now(UTC) + timedelta(days=400)
    # Budget pour l'en-tête et une seule ligne : la plus prioritaire passe.
    bloc = run(
        injecteur(memoire, plus_tard, budget_injection_tokens=40, part_lecons_max=1)(carte())
    )
    assert bloc is not None
    assert lecon.id in bloc and "leçon" in bloc and fait.id not in bloc

    # Sans la nature « lecon », la même entrée vieillie perd sa place derrière le fait.
    run(memoire.modifier(lecon.id, {"nature": "fait"}))
    run(memoire.noter_usage([fait.id]))
    bloc = run(
        injecteur(memoire, plus_tard, budget_injection_tokens=40, part_lecons_max=1)(carte())
    )
    assert bloc is not None and fait.id in bloc and lecon.id not in bloc


def test_les_lecons_ne_prennent_qu_une_part_du_budget(memoire: MemoireSQLite) -> None:
    ids = [
        run(
            memoire.ecrire(
                Souvenir(
                    etage=E.PROJET, projet="Estran", nature=N.LECON,
                    contenu=f"Leçon {i} sur les tests avec uv : vérifier le point {i}.",
                )
            )
        ).id
        for i in range(10)
    ]  # fmt: skip
    fait = run(
        memoire.ecrire(
            Souvenir(etage=E.PROJET, projet="Estran", contenu="Les tests avec uv tournent en CI.")
        )
    )
    quand = datetime.now(UTC)
    bloc = run(
        injecteur(memoire, quand, budget_injection_tokens=300, part_lecons_max=0.25)(carte())
    )
    assert bloc is not None
    lignes_lecons = [ligne for ligne in bloc.splitlines() if "leçon," in ligne]
    assert 0 < len(lignes_lecons) < len(ids)
    assert sum(len(ligne) / 3.5 for ligne in lignes_lecons) <= 300 * 0.25
    assert fait.id in bloc  # le reste du budget sert aux faits

    rien = run(injecteur(memoire, quand, part_lecons_max=0)(carte())) or ""
    assert not any(i in rien for i in ids) and fait.id in rien


def test_une_lecon_remplacee_ou_annulee_n_est_plus_injectee(memoire: MemoireSQLite) -> None:
    lecons = [
        run(
            memoire.ecrire(Souvenir(etage=E.PROJET, projet="Estran", nature=N.LECON, contenu=texte))
        )
        for texte in ("Tests avec uv : passer --frozen.", "Tests avec uv : passer --offline.")
    ]
    run(memoire.modifier(lecons[0].id, {"statut": StatutSouvenir.REMPLACE.value}))
    run(memoire.modifier(lecons[1].id, {"statut": StatutSouvenir.ANNULE.value}))
    assert run(injecteur(memoire, datetime.now(UTC))(carte())) is None


# --- Magasin, rappel, curateur ----------------------------------------------------------------


def test_magasin_filtre_modifie_et_fusionne_les_lecons(memoire: MemoireSQLite) -> None:
    lecon = run(
        memoire.ecrire(
            Souvenir(etage=E.TRANSPROJET, nature=N.LECON, contenu="Toujours passer --no-sync.")
        )
    )
    fait = run(memoire.ecrire(Souvenir(etage=E.TRANSPROJET, contenu="uv est installé.")))
    assert [s.id for s in run(memoire.lister(nature=N.LECON))] == [lecon.id]
    assert [s.id for s in run(memoire.lister(nature=N.FAIT))] == [fait.id]
    assert run(memoire.lire(lecon.id)).nature is N.LECON  # type: ignore[union-attr]
    fusion = run(memoire.fusionner([fait.id, lecon.id]))
    assert fusion.nature is N.LECON
    assert run(memoire.modifier(fusion.id, {"nature": "fait"})).nature is N.FAIT
    with pytest.raises(ValueError):
        run(memoire.modifier(fusion.id, {"nature": "regle"}))


def test_le_rappel_signale_les_lecons(memoire: MemoireSQLite) -> None:
    run(memoire.ecrire(Souvenir(etage=E.TRANSPROJET, nature=N.LECON, contenu="Passer --no-sync.")))
    sortie = run(OutilRappel(memoire).executer({"requete": "no-sync"}, {}))
    assert "(transprojet, leçon," in sortie


class FauxCurateur:
    def __init__(self, elements: list[ElementCuration]) -> None:
        self.elements = elements
        self.voisins: list[dict[str, Any]] = []

    async def proposer(
        self, delta: dict[str, Any], voisins: Sequence[dict[str, Any]] = ()
    ) -> list[ElementCuration]:
        self.voisins = list(voisins)
        return self.elements


def test_le_curateur_propose_des_lecons(base: Path, memoire: MemoireSQLite) -> None:
    assert '"lecon"' in CONSIGNES_CURATEUR
    elements = lire_elements(
        json.dumps(
            [
                {"destination": "projet", "contenu": "Passer --no-sync à uv.", "confiance": 0.9,
                 "nature": "lecon"},
                {"destination": "projet", "contenu": "La CI dure 6 min.", "confiance": 0.9,
                 "nature": "astuce"},
                {"destination": "projet", "contenu": "Le dépôt est public.", "confiance": 0.9},
            ]
        )
    )  # fmt: skip
    assert [e.nature for e in elements] == [N.LECON, N.FAIT, N.FAIT]

    bible, journal = BibleSQLite(base), JournalCurationSQLite(base)
    try:
        curateur = FauxCurateur(elements)
        c = Curation(
            curateur, memoire, bible, journal, ConfigMemoire(preuves_exigees=[]), agent="principal"
        )
        delta = {"boucle": "B1", "carte": "C1", "projet": "Estran", "titre": "uv no-sync"}
        ecritures = run(c.traiter(delta))
        assert ecritures is not None
        natures = [run(memoire.lire(e.id_cible)).nature for e in ecritures]  # type: ignore[union-attr]
        assert natures == [N.LECON, N.FAIT, N.FAIT]
        # Les voisins montrés au curateur disent leur nature.
        run(c.traiter({**delta, "boucle": "B2"}))
        assert any(v.get("nature") == "lecon" for v in curateur.voisins)
    finally:
        bible.fermer()
        journal.fermer()


def test_cli_ajoute_et_filtre_les_lecons(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    racine = ["--racine", str(tmp_path / "donnees")]
    assert main(["memoire", "ajouter", "Passer --no-sync.", "--nature", "lecon", *racine]) == 0
    lecon = capsys.readouterr().out.strip()
    assert main(["memoire", "ajouter", "Répondre en français.", *racine]) == 0
    fait = capsys.readouterr().out.strip()
    assert main(["memoire", "lister", "--nature", "lecon", *racine]) == 0
    sortie = capsys.readouterr().out
    assert lecon in sortie and "\tlecon\t" in sortie and fait not in sortie
    assert main(["memoire", "modifier", fait, "--nature", "lecon", *racine]) == 0
    assert json.loads(capsys.readouterr().out)["nature"] == "lecon"

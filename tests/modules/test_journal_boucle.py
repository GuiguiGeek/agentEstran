"""Journal des boucles SQLite : points de reprise, tours, actions idempotentes (étape 1.5)."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from estran.core.chargeur import charger, verifier_compatibilite
from estran.interfaces import CONTRATS, ErreurPermanente, JournalBoucle
from estran.interfaces.types import Carte, PointReprise, Recu, StatutAction, StatutBoucle
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.persistance import DossierDonnees, MagasinObjets, initialiser

S = StatutAction
AGENT = "principal"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [AGENT])
    return d


@pytest.fixture
def journal(dossier: DossierDonnees) -> Iterator[JournalBoucleSQLite]:
    j = JournalBoucleSQLite(dossier.agent_db(AGENT), dossier.objets)
    yield j
    j.fermer()


@pytest.fixture
def id_carte(dossier: DossierDonnees) -> str:
    k = KanbanSQLite(dossier.agent_db(AGENT))
    try:
        return run(k.creer(Carte(projet="Estran", titre="Carte")))
    finally:
        k.fermer()


@pytest.fixture
def id_boucle(journal: JournalBoucleSQLite, id_carte: str) -> str:
    return run(journal.ouvrir_boucle(id_carte, "standard"))


def test_respecte_le_contrat(journal: JournalBoucleSQLite) -> None:
    assert isinstance(journal, JournalBoucle)
    verifier_compatibilite(CONTRATS["JournalBoucle"], JournalBoucleSQLite)
    assert charger("journal_boucle.sqlite", CONTRATS["JournalBoucle"]) is JournalBoucleSQLite


def test_boucle_ouverte_jusqu_a_sa_cloture(
    journal: JournalBoucleSQLite, id_carte: str, id_boucle: str
) -> None:
    assert run(journal.boucle_ouverte(id_carte)) == id_boucle
    a = datetime(2026, 12, 8, 21, tzinfo=UTC)
    recu = Recu(carte=id_carte, boucle=id_boucle, statut=StatutBoucle.TERMINEE, debut=a, fin=a,
                modeles=["claude-standard"], cout=0.5, motif="ok")  # fmt: skip
    run(journal.cloturer_boucle(id_boucle, StatutBoucle.TERMINEE, recu))
    assert run(journal.boucle_ouverte(id_carte)) is None
    assert run(journal.lire_recu(id_boucle)) == recu


def test_une_boucle_ne_se_clot_pas_en_cours(
    journal: JournalBoucleSQLite, id_carte: str, id_boucle: str
) -> None:
    a = datetime(2026, 12, 8, tzinfo=UTC)
    recu = Recu(carte=id_carte, boucle=id_boucle, statut=StatutBoucle.EN_COURS, debut=a, fin=a)
    with pytest.raises(ErreurPermanente):
        run(journal.cloturer_boucle(id_boucle, StatutBoucle.EN_COURS, recu))


def test_qua_01_le_dernier_point_de_reprise_fait_foi_et_survit_a_la_reouverture(
    dossier: DossierDonnees, journal: JournalBoucleSQLite, id_boucle: str
) -> None:
    assert run(journal.dernier_point(id_boucle)) is None
    run(journal.ecrire_point(PointReprise(boucle=id_boucle, etape="selection")))
    run(journal.ecrire_point(PointReprise(boucle=id_boucle, etape="tours",
                                          contexte={"rang": 2, "texte": "é"})))  # fmt: skip
    journal.fermer()
    autre = JournalBoucleSQLite(dossier.agent_db(AGENT), dossier.objets)
    try:
        point = run(autre.dernier_point(id_boucle))
    finally:
        autre.fermer()
    assert point is not None
    assert (point.etape, point.contexte) == ("tours", {"rang": 2, "texte": "é"})
    assert point.date is not None


def test_et_don_03_le_contexte_vit_dans_le_magasin_d_objets(
    dossier: DossierDonnees, journal: JournalBoucleSQLite, id_boucle: str
) -> None:
    avant = set(MagasinObjets(dossier.objets).lister())
    run(journal.ecrire_point(PointReprise(boucle=id_boucle, etape="tours",
                                          contexte={"gros": "x" * 1000})))  # fmt: skip
    assert len(set(MagasinObjets(dossier.objets).lister()) - avant) == 1


def test_un_tour_n_est_enregistre_qu_une_fois(journal: JournalBoucleSQLite, id_boucle: str) -> None:
    run(journal.enregistrer_tour(id_boucle, 1, [{"role": "assistant"}], []))
    run(journal.enregistrer_tour(id_boucle, 1, [{"role": "autre"}], []))  # rejeu : sans effet


def test_et_bcl_01_une_cle_d_idempotence_ne_cree_qu_une_action(
    journal: JournalBoucleSQLite, id_boucle: str
) -> None:
    a = run(journal.prevoir_action(id_boucle, "ecrire", {"x": 1}, "cle-1"))
    b = run(journal.prevoir_action(id_boucle, "ecrire", {"x": 1}, "cle-1"))
    assert a.id == b.id and a.statut is S.PREVUE
    run(journal.marquer_action(a.id, S.EN_COURS))
    fait = run(journal.marquer_action(a.id, S.FAITE, "résultat"))
    assert fait.statut is S.FAITE
    assert run(journal.prevoir_action(id_boucle, "ecrire", {"x": 1}, "cle-1")).statut is S.FAITE
    assert run(journal.lire_resultat(a.id)) == "résultat"


@pytest.mark.parametrize(
    ("chemin", "interdit"),
    [((), S.FAITE), ((S.EN_COURS, S.FAITE), S.EN_COURS), ((S.ECHOUEE,), S.FAITE),
     ((S.EN_COURS, S.FAITE), S.ECHOUEE)],
)  # fmt: skip
def test_et_bcl_01_un_statut_final_ne_change_plus(
    journal: JournalBoucleSQLite, id_boucle: str, chemin: tuple[StatutAction, ...],
    interdit: StatutAction,
) -> None:  # fmt: skip
    action = run(journal.prevoir_action(id_boucle, "o", {}, "cle"))
    for statut in chemin:
        run(journal.marquer_action(action.id, statut))
    with pytest.raises(ErreurPermanente):
        run(journal.marquer_action(action.id, interdit))


def test_et_bcl_01_au_redemarrage_en_cours_devient_inconnue(
    journal: JournalBoucleSQLite, id_boucle: str
) -> None:
    prevue = run(journal.prevoir_action(id_boucle, "o", {}, "a"))
    en_cours = run(journal.prevoir_action(id_boucle, "o", {}, "b"))
    run(journal.marquer_action(en_cours.id, S.EN_COURS))
    inconnues = run(journal.declarer_inconnues(id_boucle))
    assert [a.id for a in inconnues] == [en_cours.id]
    statuts = {a.id: a.statut for a in run(journal.actions(id_boucle))}
    assert statuts == {prevue.id: S.PREVUE, en_cours.id: S.INCONNUE}
    assert [a.id for a in run(journal.actions(id_boucle, [S.INCONNUE]))] == [en_cours.id]
    # Vérifiée non faite : elle peut repartir.
    assert run(journal.marquer_action(en_cours.id, S.EN_COURS)).statut is S.EN_COURS


def test_migration_0003_ajoute_motif_et_recu_et_se_defait(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    from estran.persistance import Base, migrer, revenir

    chemin = tmp_path / "agent.db"
    migrer(chemin, Base.AGENT, cible="0002")
    with closing(sqlite3.connect(chemin)) as c:
        c.execute(
            "INSERT INTO projet VALUES ('Estran', 'actif', '[]', 'P', "
            "'2026-12-08T00:00:00.000000Z', '2026-12-08T00:00:00.000000Z', 2)"
        )
        c.execute(
            "INSERT INTO carte (id, projet_id, titre, description, priorite, etat, "
            "criteres, mode_validation, auteur, rang, nb_escalades, revision, cree_le, "
            "modifie_le, version_schema) VALUES ('C', 'P', 't', '', 3, 'en_cours', '[]', "
            "'auto_evaluation', 'proprietaire', 0, 0, 0, '2026-12-08T00:00:00.000000Z', "
            "'2026-12-08T00:00:00.000000Z', 2)"
        )
        c.execute(
            "INSERT INTO boucle (id, carte_id, debut, statut, cout, tokens_entree, "
            "tokens_sortie, cree_le, modifie_le, version_schema) VALUES ('B', 'C', "
            "'2026-12-08T00:00:00.000000Z', 'en_cours', 0, 0, 0, "
            "'2026-12-08T00:00:00.000000Z', '2026-12-08T00:00:00.000000Z', 2)"
        )
        c.commit()
    assert migrer(chemin, Base.AGENT).actuelle == "0003"
    with closing(sqlite3.connect(chemin)) as c:
        assert c.execute("SELECT motif, recu, version_schema FROM boucle").fetchone() == (
            None,
            None,
            3,
        )
    assert revenir(chemin, Base.AGENT, "0002").actuelle == "0002"
    with closing(sqlite3.connect(chemin)) as c:
        assert c.execute("SELECT id, version_schema FROM boucle").fetchone() == ("B", 2)

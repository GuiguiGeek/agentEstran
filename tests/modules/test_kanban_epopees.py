"""Épopées du kanban à statut et avancement calculés (issue #139, ADR 0093)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from estran.core.chargeur import verifier_compatibilite
from estran.core.kanban import statut_epopee
from estran.interfaces import CONTRATS, DependanceCyclique, ErreurPermanente
from estran.interfaces.types import Acteur, Epopee, EtatCarte, StatutEpopee
from estran.modules.kanban import KanbanSQLite

sys.path.insert(0, str(Path(__file__).parent))
from test_kanban import AGENT, Horloge, amener_en_validation, creer, run

from estran.persistance import DossierDonnees, initialiser

E = EtatCarte
S = StatutEpopee


@pytest.fixture
def kanban(tmp_path: Path) -> Iterator[KanbanSQLite]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    k = KanbanSQLite(dossier.agent_db(AGENT), horloge=Horloge())
    yield k
    k.fermer()


def epopee(k: KanbanSQLite, titre: str, **champs: object) -> str:
    return run(k.creer_epopee(Epopee(projet="Estran", titre=titre, **champs)))  # type: ignore[arg-type]


def terminer(k: KanbanSQLite, id_carte: str) -> None:
    run(k.conclure_validation(id_carte, AGENT, True))


def test_contrat_epopees(kanban: KanbanSQLite) -> None:
    verifier_compatibilite(CONTRATS["Epopees"], KanbanSQLite)


@pytest.mark.parametrize(
    ("etats", "attendu"),
    [
        ([], (S.A_FAIRE, 0, 0)),
        ([E.A_FAIRE, E.A_FAIRE], (S.A_FAIRE, 0, 2)),
        ([E.TERMINE, E.A_FAIRE], (S.EN_COURS, 1, 2)),
        ([E.EN_COURS, E.BLOQUE], (S.BLOQUE, 0, 2)),
        ([E.TERMINE, E.ANNULE], (S.TERMINE, 1, 1)),
        ([E.ANNULE], (S.A_FAIRE, 0, 0)),
        ([E.TERMINE, E.EN_VALIDATION], (S.EN_COURS, 1, 2)),
    ],
)
def test_statut_calcule(etats: list[EtatCarte], attendu: tuple[StatutEpopee, int, int]) -> None:
    assert statut_epopee(etats) == attendu


def test_avancement_et_statut_suivent_les_cartes(kanban: KanbanSQLite) -> None:
    id_epopee = epopee(kanban, "Publier la v1")
    premiere = amener_en_validation(kanban, "Écrire", epopee=id_epopee)
    seconde = creer(kanban, "Relire", epopee=id_epopee)
    lue = run(kanban.lire_epopee(id_epopee))
    assert (lue.statut, lue.terminees, lue.total) == (S.EN_COURS, 0, 2)
    terminer(kanban, premiere)
    lue = run(kanban.lire_epopee(id_epopee))
    assert (lue.statut, lue.terminees, lue.total, lue.avancement) == (S.EN_COURS, 1, 2, 0.5)
    # Impossible de la dire terminée tant qu'une carte ne l'est pas : rien ne fixe le statut.
    assert run(kanban.lire(seconde)).epopee == id_epopee
    run(kanban.transitionner(seconde, E.ANNULE, acteur=Acteur.PROPRIETAIRE))
    assert run(kanban.lire_epopee(id_epopee)).statut is S.TERMINE


def test_carte_attend_l_epopee_requise(kanban: KanbanSQLite) -> None:
    fondations = epopee(kanban, "Fondations")
    facade = epopee(kanban, "Façade", dependances=[fondations])
    creer(kanban, "Peindre", epopee=facade, priorite=1)
    # L'épopée requise n'a aucune carte : elle n'est pas terminée.
    assert run(kanban.prendre_prochaine(AGENT, 60)) is None
    socle = amener_en_validation(kanban, "Couler la dalle", epopee=fondations, priorite=5)
    assert run(kanban.prendre_prochaine(AGENT, 60)) is None  # dalle pas encore validée
    terminer(kanban, socle)
    prise = run(kanban.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.titre == "Peindre"


def test_dependances_d_epopees_acycliques(kanban: KanbanSQLite) -> None:
    a = epopee(kanban, "A")
    b = epopee(kanban, "B", dependances=[a])
    with pytest.raises(DependanceCyclique):
        run(kanban.ajouter_dependance_epopee(a, b))
    run(kanban.retirer_dependance_epopee(b, a))
    run(kanban.ajouter_dependance_epopee(a, b))
    assert run(kanban.lire_epopee(a)).dependances == [b]


def test_rattacher_detacher_et_lister(kanban: KanbanSQLite) -> None:
    id_epopee = epopee(kanban, "Site")
    id_carte = creer(kanban, "Page")
    run(kanban.modifier(id_carte, {"epopee": id_epopee}))
    assert run(kanban.lister_epopees("Estran"))[0].total == 1
    run(kanban.modifier(id_carte, {"epopee": None}))
    assert run(kanban.lister_epopees())[0].total == 0
    assert run(kanban.lister_epopees("Autre")) == []
    with pytest.raises(ErreurPermanente):
        run(kanban.modifier(id_carte, {"epopee": "inconnue"}))
    with pytest.raises(ErreurPermanente):
        creer(kanban, "x", epopee="inconnue")

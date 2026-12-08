"""Machine d'états des cartes et règles pures du kanban (EF-KAN, section 3)."""

import pytest

from estran.core.kanban import (
    ETATS_FINAUX,
    TRANSITIONS,
    apres_echec_validation,
    cree_un_cycle,
    mode_par_defaut,
    niveau_superieur,
    peut_demarrer,
    transition_permise,
    verifier_transition,
    verifier_transition_generique,
)
from estran.interfaces import TransitionInterdite
from estran.interfaces.types import Acteur, EtatCarte, ModeValidation

E = EtatCarte
A = Acteur


def test_ef_kan_02_les_sept_etats_par_defaut() -> None:
    assert len(EtatCarte) == 7
    assert {d for d, _ in TRANSITIONS} | {a for _, a in TRANSITIONS} == set(EtatCarte)


@pytest.mark.parametrize(
    ("depart", "arrivee", "acteur"),
    [
        (E.A_FAIRE, E.EN_COURS, A.AGENT),
        (E.EN_COURS, E.EN_VALIDATION, A.AGENT),
        (E.EN_VALIDATION, E.TERMINE, A.AGENT),
        (E.EN_VALIDATION, E.EN_COURS, A.AGENT),
        (E.EN_COURS, E.EN_ATTENTE_APPROBATION, A.AGENT),
        (E.EN_ATTENTE_APPROBATION, E.EN_COURS, A.PROPRIETAIRE),
        (E.EN_COURS, E.BLOQUE, A.AGENT),
        (E.A_FAIRE, E.BLOQUE, A.PROPRIETAIRE),
        (E.BLOQUE, E.A_FAIRE, A.PROPRIETAIRE),
    ],
)
def test_section_3_transitions_du_schema(
    depart: EtatCarte, arrivee: EtatCarte, acteur: Acteur
) -> None:
    verifier_transition(depart, arrivee, acteur)


@pytest.mark.parametrize("depart", [e for e in EtatCarte if e not in ETATS_FINAUX])
def test_ef_kan_05_le_proprietaire_annule_depuis_tout_etat_non_final(depart: EtatCarte) -> None:
    assert transition_permise(depart, E.ANNULE, A.PROPRIETAIRE)
    assert not transition_permise(depart, E.ANNULE, A.AGENT)


@pytest.mark.parametrize("final", sorted(ETATS_FINAUX))
@pytest.mark.parametrize("arrivee", list(EtatCarte))
def test_les_etats_finaux_sont_definitifs(final: EtatCarte, arrivee: EtatCarte) -> None:
    with pytest.raises(TransitionInterdite, match="état final"):
        verifier_transition(final, arrivee, A.PROPRIETAIRE)


@pytest.mark.parametrize(
    ("depart", "arrivee"),
    [(E.A_FAIRE, E.TERMINE), (E.EN_COURS, E.TERMINE), (E.A_FAIRE, E.EN_VALIDATION)],
)
def test_ef_kan_06_pas_de_raccourci_vers_termine(depart: EtatCarte, arrivee: EtatCarte) -> None:
    for acteur in Acteur:
        with pytest.raises(TransitionInterdite, match="impossible"):
            verifier_transition(depart, arrivee, acteur)


def test_seul_le_proprietaire_debloque() -> None:
    with pytest.raises(TransitionInterdite, match="réservé au propriétaire"):
        verifier_transition(E.BLOQUE, E.A_FAIRE, A.AGENT)


def test_le_proprietaire_ne_demarre_pas_une_carte_a_la_place_de_l_agent() -> None:
    with pytest.raises(TransitionInterdite, match="réservé à l'agent"):
        verifier_transition(E.A_FAIRE, E.EN_COURS, A.PROPRIETAIRE)


@pytest.mark.parametrize(
    ("depart", "arrivee"), [(E.EN_VALIDATION, E.TERMINE), (E.A_FAIRE, E.EN_COURS)]
)
def test_transitions_dediees_refusees_par_la_voie_generique(
    depart: EtatCarte, arrivee: EtatCarte
) -> None:
    with pytest.raises(TransitionInterdite, match="passe par"):
        verifier_transition_generique(depart, arrivee, A.AGENT)


def test_ef_kan_07_demarrage_apres_les_dependances() -> None:
    assert peut_demarrer([])
    assert peut_demarrer([E.TERMINE, E.TERMINE])
    assert not peut_demarrer([E.TERMINE, E.EN_COURS])
    assert not peut_demarrer([E.ANNULE])


def test_cycles_detectes() -> None:
    aretes = {"c": ["b"], "b": ["a"]}
    assert cree_un_cycle(aretes, "a", "c")
    assert cree_un_cycle(aretes, "a", "a")
    assert not cree_un_cycle(aretes, "d", "c")
    assert not cree_un_cycle(aretes, "c", "a")  # Raccourci, pas un cycle.


def test_cycle_long_et_graphe_en_losange() -> None:
    aretes = {str(i): [str(i - 1)] for i in range(1, 500)}
    assert cree_un_cycle(aretes, "0", "499")
    losange = {"d": ["b", "c"], "b": ["a"], "c": ["a"]}
    assert not cree_un_cycle(losange, "e", "d")
    assert cree_un_cycle(losange, "a", "d")


def test_ef_rout_05_06_escalade_puis_blocage() -> None:
    assert apres_echec_validation(0, 2) == (E.EN_COURS, 1)
    assert apres_echec_validation(1, 2) == (E.EN_COURS, 2)
    assert apres_echec_validation(2, 2) == (E.BLOQUE, 3)
    assert apres_echec_validation(0, 0) == (E.BLOQUE, 1)


def test_niveau_superieur() -> None:
    niveaux = ("leger", "standard", "expert")
    assert niveau_superieur(niveaux, "leger") == "standard"
    assert niveau_superieur(niveaux, "expert") == "expert"
    assert niveau_superieur(niveaux, None) == "leger"
    assert niveau_superieur(niveaux, "inconnu") == "inconnu"
    assert niveau_superieur((), "leger") == "leger"


def test_ef_kan_06_mode_par_defaut_selon_le_niveau() -> None:
    assert mode_par_defaut("leger") is ModeValidation.AUTO_EVALUATION
    assert mode_par_defaut("expert") is ModeValidation.HUMAIN
    assert mode_par_defaut(None) is ModeValidation.AUTO_EVALUATION
    assert mode_par_defaut("x", {"x": ModeValidation.TESTS}) is ModeValidation.TESTS

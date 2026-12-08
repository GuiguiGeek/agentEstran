"""Détecteur de non-progrès (ET-BCL-04)."""

from estran.core.non_progres import DetecteurNonProgres, signature_appel


def test_et_bcl_04_meme_appel_n_fois() -> None:
    d = DetecteurNonProgres(repetitions_max=3)
    assert d.observer_appel("lire", {"a": 1, "b": 2}) is None
    assert d.observer_appel("lire", {"b": 2, "a": 1}) is None
    assert d.observer_appel("lire", {"a": 2}) is None
    motif = d.observer_appel("lire", {"a": 1, "b": 2})
    assert motif is not None and "3 fois" in motif


def test_et_bcl_04_tours_sans_nouveaute() -> None:
    d = DetecteurNonProgres(tours_max=2)
    assert d.observer_tour(["Je cherche.", "résultat A"]) is None
    assert d.observer_tour(["je  CHERCHE.", "résultat A"]) is None  # rien de neuf : 1
    assert d.observer_tour(["résultat B"]) is None  # nouveau : remis à zéro
    assert d.observer_tour(["résultat A", ""]) is None
    assert d.observer_tour(["résultat B"]) is not None


def test_etat_serialisable() -> None:
    d = DetecteurNonProgres(repetitions_max=2, tours_max=2)
    d.observer_appel("o", {})
    d.observer_tour(["x"])
    d.observer_tour(["x"])
    copie = DetecteurNonProgres(repetitions_max=2, tours_max=2)
    copie.restaurer(d.etat())
    assert copie.etat() == d.etat()
    assert copie.observer_appel("o", {}) is not None
    assert copie.observer_tour(["x"]) is not None


def test_signature_distingue_les_outils() -> None:
    assert signature_appel("a", {}) != signature_appel("b", {})

"""Calculs de couleur : contrastes WCAG, OKLCH et simulation des daltonismes."""

import pytest

from estran.themes.couleurs import (
    Couleur,
    Vision,
    contraste,
    distance,
    eclaircir_pour_contraste,
    simuler,
)

BLANC, NOIR = Couleur.depuis_hex("#ffffff"), Couleur.depuis_hex("#000000")


def test_contrastes_de_reference_wcag() -> None:
    assert contraste(BLANC, NOIR) == pytest.approx(21.0)
    assert contraste(Couleur.depuis_hex("#767676"), BLANC) == pytest.approx(4.54, abs=0.01)
    assert contraste(Couleur.depuis_hex("#949494"), BLANC) == pytest.approx(3.03, abs=0.01)
    assert contraste(BLANC, BLANC) == pytest.approx(1.0)


def test_lecture_hex_courte_et_erreur() -> None:
    assert Couleur.depuis_hex("#fa0").hex == "#ffaa00"
    with pytest.raises(ValueError, match="hexadécimale"):
        Couleur.depuis_hex("rouge")


@pytest.mark.parametrize("hexa", ["#0b6b78", "#ff3cb4", "#f6f4ee", "#121212"])
def test_aller_retour_oklch(hexa: str) -> None:
    assert Couleur.depuis_oklch(*Couleur.depuis_hex(hexa).oklch).hex == hexa


def test_achromatopsie_donne_un_gris_de_meme_luminance() -> None:
    rouge = Couleur.depuis_hex("#d0021b")
    gris = simuler(rouge, Vision.ACHROMATOPSIE)
    assert gris.r == pytest.approx(gris.g) == pytest.approx(gris.b)
    assert gris.luminance == pytest.approx(rouge.luminance, rel=1e-3)


def test_rouge_et_vert_se_confondent_en_deuteranopie() -> None:
    rouge, vert = Couleur.depuis_hex("#c0392b"), Couleur.depuis_hex("#4f8f00")
    normale = distance(rouge, vert)
    deuteranope = distance(simuler(rouge, Vision.DEUTERANOPIE), simuler(vert, Vision.DEUTERANOPIE))
    assert deuteranope < normale / 2


def test_correction_garde_la_teinte_et_atteint_la_cible() -> None:
    orange = Couleur.depuis_hex("#ff8800")
    corrige = eclaircir_pour_contraste(orange, BLANC, 4.5)
    assert corrige is not None
    assert contraste(corrige, BLANC) >= 4.5
    assert abs(corrige.oklch[2] - orange.oklch[2]) < 5


def test_correction_impossible_renvoie_none() -> None:
    gris = Couleur.depuis_hex("#777777")
    assert eclaircir_pour_contraste(gris, gris, 25) is None

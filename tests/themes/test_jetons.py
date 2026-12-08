"""Format Design Tokens (ET-THM-01) et sûreté des valeurs CSS."""

import pytest

from estran.themes.jetons import ErreurJetons, Jeton, aplatir, chaine_css_sure, resoudre, valeur_css


def test_type_herite_du_groupe_et_alias_resolu() -> None:
    jetons = resoudre(
        aplatir(
            {
                "couleur": {
                    "$type": "color",
                    "fond": {"$value": "#ffffff"},
                    "carte": {"$value": "{couleur.fond}"},
                }
            }
        )
    )
    assert jetons["couleur.carte"].type == "color"
    assert valeur_css(jetons["couleur.carte"]) == "#ffffff"


def test_couleur_au_format_officiel_2025() -> None:
    jeton = Jeton("c", "color", {"colorSpace": "srgb", "components": [1, 0.5, 0]})
    assert valeur_css(jeton) == "#ff8000"


def test_alias_circulaire_et_cible_absente() -> None:
    with pytest.raises(ErreurJetons, match="circulaire"):
        resoudre(
            aplatir(
                {
                    "a": {"$type": "number", "$value": "{b}"},
                    "b": {"$type": "number", "$value": "{a}"},
                }
            )
        )
    with pytest.raises(ErreurJetons, match="n'existe pas"):
        resoudre(aplatir({"a": {"$type": "number", "$value": "{z}"}}))


def test_type_manquant_ou_inconnu() -> None:
    with pytest.raises(ErreurJetons, match=r"\$type manquant"):
        aplatir({"a": {"$value": 1}})
    with pytest.raises(ErreurJetons, match="inconnu"):
        aplatir({"a": {"$type": "gradient-magique", "$value": 1}})


@pytest.mark.parametrize(
    "valeur",
    [
        "red; } body { display: none",
        "url(https://exemple.org/pisteur.png)",
        "url('//exemple.org/x.png')",
        "url(../../secret)",
        "@import 'x.css'",
        "expression(alert(1))",
        "</style><script>",
    ],
)
def test_injection_css_refusee(valeur: str) -> None:
    with pytest.raises(ErreurJetons):
        chaine_css_sure(valeur, "decorations.fond")


def test_ressource_locale_du_theme_acceptee() -> None:
    valeur = "url('assets/trame.svg') 0 0 / 8px 8px"
    assert chaine_css_sure(valeur, "decorations.fond") == valeur


def test_nom_de_police_ne_peut_pas_sortir_de_la_declaration() -> None:
    with pytest.raises(ErreurJetons):
        valeur_css(Jeton("p", "fontFamily", ["Police; color: red"]))
    assert (
        valeur_css(Jeton("p", "fontFamily", ["Ma Police", "sans-serif"]))
        == '"Ma Police", sans-serif'
    )


def test_dimensions_et_ombres() -> None:
    assert valeur_css(Jeton("d", "dimension", {"value": 0, "unit": "px"})) == "0"
    assert valeur_css(Jeton("d", "dimension", {"value": 1.5, "unit": "rem"})) == "1.5rem"
    ombre = {
        "color": {"colorSpace": "srgb", "components": [0, 0, 0], "alpha": 0.5},
        "offsetX": {"value": 0, "unit": "px"},
        "offsetY": {"value": 2, "unit": "px"},
        "blur": {"value": 4, "unit": "px"},
        "spread": {"value": 0, "unit": "px"},
    }
    assert valeur_css(Jeton("o", "shadow", ombre)) == "0 2px 4px 0 rgb(0 0 0 / 0.5)"

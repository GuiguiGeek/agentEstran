"""Compilation en propriétés CSS et couche d'adaptation (ET-THM-02, ET-THM-04, EF-THM-07, 09)."""

import re

from estran.themes.catalogue import Catalogue
from estran.themes.compilateur import compiler_css
from estran.themes.contrat import JETONS_OBLIGATOIRES
from estran.themes.modele import ConfigInterface, Preference, ReglagesAdaptation

CATALOGUE = Catalogue(plugins=False)


def _css(theme: str = "systeme", **reglages: object) -> str:
    return compiler_css(
        CATALOGUE, ConfigInterface(theme=theme, reglages=ReglagesAdaptation(**reglages))
    )


def _bloc_principal(css: str) -> str:
    return css.split("\n\n")[0]


def test_tous_les_jetons_du_contrat_deviennent_des_proprietes() -> None:
    css = _css("borne-arcade")
    for chemin in JETONS_OBLIGATOIRES:
        assert f"--estran-{chemin.replace('.', '-')}:" in css


def test_preferences_du_systeme_suivies_par_requetes_media() -> None:
    """EF-THM-09, ET-THM-04."""
    css = _css()
    for media in (
        "(prefers-color-scheme: dark)",
        "(prefers-contrast: more)",
        "(prefers-reduced-motion: reduce)",
        "(prefers-reduced-transparency: reduce)",
        "(forced-colors: active)",
    ):
        assert f"@media {media}" in css or media in css, media
    forcees = css.split("@media (forced-colors: active)")[1]
    assert "--estran-couleur-fond: Canvas;" in forcees
    assert "--estran-couleur-lien: LinkText;" in forcees


def test_reglage_explicite_prioritaire_sur_le_systeme() -> None:
    css = _css(
        animations=Preference.NORMALES, transparences=Preference.REDUITES, contraste="normal"
    )
    assert "prefers-reduced-motion" not in css
    assert "prefers-reduced-transparency" not in css
    assert "prefers-contrast" not in css
    assert "--estran-transparence-voile: 1;" in _bloc_principal(css)


def test_taille_du_texte_jusqu_a_200_pourcent() -> None:
    css = _bloc_principal(_css("estran-clair", taille_texte=200))
    assert "--estran-typographie-taille-base: calc(16px * 2);" in css


def test_reglages_d_espacement_focus_et_police() -> None:
    css = _bloc_principal(
        _css(
            "case-et-bulle",
            focus_epaisseur=6,
            interlignage=2,
            espacement_lettres=0.12,
            espacement_mots=0.16,
            police="lisibilite",
        )
    )
    assert "--estran-focus-epaisseur: 6px;" in css
    assert "--estran-typographie-interlignage: 2;" in css
    assert "--estran-texte-espacement-lettres: 0.12em;" in css
    assert "--estran-texte-espacement-mots: 0.16em;" in css
    assert re.search(r"--estran-typographie-police-texte: \"Luciole\"", css)


def test_decorations_desactivables_et_masquees_en_contraste_eleve() -> None:
    """ET-THM-07."""
    assert "--estran-decor-fond: repeating" in _css("borne-arcade")
    assert "--estran-decor-fond: none;" in _bloc_principal(_css("borne-arcade", decorations=False))
    assert "--estran-decor-fond: none;" in _bloc_principal(_css("borne-arcade", contraste="eleve"))
    assert "--estran-sons: 0;" in _css("borne-arcade")


def test_contraste_eleve_et_palette_daltonisme_appliques() -> None:
    css = _bloc_principal(
        _css("neon-nocturne", contraste="eleve", palette_graphiques="deuteranopie")
    )
    assert "--estran-couleur-fond: #000000;" in css
    assert "--estran-graphique-fond: #14181c;" in css


def test_sombre_attenue_sur_un_theme_clair() -> None:
    css = _bloc_principal(_css("case-et-bulle", sombre_attenue=True))
    assert "color-scheme: dark;" in css
    assert "--estran-couleur-fond: #121212;" in css


def test_schema_force_clair_ou_sombre() -> None:
    assert "prefers-color-scheme" not in _css(schema_couleurs="sombre")
    assert "color-scheme: dark;" in _bloc_principal(_css(schema_couleurs="sombre"))


def test_selecteur_personnalisable_pour_l_apercu() -> None:
    assert _css().startswith("/*")
    css = compiler_css(CATALOGUE, ConfigInterface(theme="estran-clair"), selecteur=".zone")
    assert ".zone {" in css and ":root" not in css

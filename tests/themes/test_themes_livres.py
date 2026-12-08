"""Thèmes livrés, couches d'adaptation et palettes daltonisme.

EF-THM-03 à 06, EF-THM-08, EF-ACC-04, ET-THM-03, ET-THM-05, ET-THM-08.
"""

import json
import re
from pathlib import Path

import pytest

from estran.themes import contrat
from estran.themes.catalogue import DOSSIER_COUCHES, DOSSIER_LIVRES, Catalogue
from estran.themes.compilateur import couche
from estran.themes.couleurs import Vision, contraste
from estran.themes.jetons import couleur, fusionner, resoudre
from estran.themes.modele import PaletteGraphiques
from estran.themes.validateur import verifier, verifier_series

CATALOGUE = Catalogue(plugins=False)
IDS = CATALOGUE.ids()
POP = [t.id for t in CATALOGUE.themes() if t.manifeste.pop_culture]


def test_au_moins_six_themes_pop_culture_et_deux_de_base() -> None:
    """EF-THM-03 : arcade, terminal, néon, space opera, bande dessinée, steampunk."""
    assert len(POP) >= 6
    assert {"estran-clair", "estran-sombre"} <= set(IDS)


@pytest.mark.parametrize("identifiant", IDS)
def test_chaque_theme_livre_est_conforme_sans_correction(identifiant: str) -> None:
    """EF-THM-06, EF-ACC-04, ET-THM-03 : un thème livré n'a jamais besoin d'être corrigé."""
    theme = CATALOGUE.theme(identifiant)
    rapport = verifier(theme.jetons, theme.manifeste.decorations)
    assert rapport.conforme, rapport.texte()
    assert len(rapport.contrastes) == len(contrat.PAIRES)


@pytest.mark.parametrize("mode", ["clair", "sombre"])
def test_contraste_eleve_atteint_le_niveau_aaa(mode: str) -> None:
    """EF-THM-07 : la couche de contraste élevé vise 7:1 pour tout texte."""
    base = CATALOGUE.theme(f"estran-{mode}").jetons
    jetons = resoudre(fusionner(base, couche(f"contraste-eleve-{mode}")))
    rapport = verifier(jetons)
    assert rapport.conforme, rapport.texte()
    for paire in contrat.PAIRES:
        if paire.minimum == 4.5:
            assert rapport.contrastes[(paire.avant_plan, paire.fond)] >= 7.0, paire


def test_sombre_attenue_est_conforme_et_moins_lumineux() -> None:
    """EF-THM-07 : mode sombre à luminance réduite."""
    jetons = resoudre(fusionner(CATALOGUE.theme("estran-sombre").jetons, couche("sombre-attenue")))
    assert verifier(jetons).conforme
    texte = couleur(jetons["couleur.texte"])
    assert (
        texte.luminance
        < couleur(CATALOGUE.theme("estran-sombre").jetons["couleur.texte"]).luminance
    )


PALETTES = [
    (p, m)
    for p in PaletteGraphiques
    if p is not PaletteGraphiques.THEME
    for m in ("clair", "sombre")
]


@pytest.mark.parametrize(("palette", "mode"), PALETTES)
def test_palettes_daltonisme_distinctes_en_simulation(
    palette: PaletteGraphiques, mode: str
) -> None:
    """EF-THM-08, ET-THM-05 : séries distinctes pour la vision visée et en vision normale,
    et contraste de 3:1 sur le fond du graphique."""
    jetons = couche(f"palette-{palette}-{mode}")
    fond = couleur(jetons["graphique.fond"])
    series = [couleur(jetons[s]) for s in contrat.SERIES]
    assert all(contraste(s, fond) >= 3.0 for s in series)
    vision = Vision(palette.value)
    # En achromatopsie, seule la luminosité sépare les séries : l'écart exigé est plus faible
    # et les motifs des graphiques (EF-ACC-05) portent le reste de l'information.
    seuil = 7.0 if vision is Vision.ACHROMATOPSIE else 15.0
    visions = [vision] if vision is Vision.ACHROMATOPSIE else [vision, Vision.NORMALE]
    assert verifier_series(series, visions, seuil) == []


def test_toutes_les_couches_sont_lisibles() -> None:
    for fichier in DOSSIER_COUCHES.glob("*.tokens.json"):
        assert couche(fichier.name.removesuffix(".tokens.json"))


# ET-THM-08 : garde-fou automatique de la revue d'originalité. Cette liste n'est pas
# exhaustive : la revue humaine documentée dans chaque manifeste reste obligatoire.
NOMS_PROTEGES = (
    "tron",
    "matrix",
    "blade runner",
    "star wars",
    "star trek",
    "jedi",
    "sith",
    "dune",
    "alien",
    "pac-man",
    "pacman",
    "mario",
    "zelda",
    "nintendo",
    "sega",
    "atari",
    "tetris",
    "space invaders",
    "galaga",
    "marvel",
    "batman",
    "superman",
    "spider-man",
    "tintin",
    "astérix",
    "asterix",
    "fallout",
    "cyberpunk 2077",
    "akira",
    "ghost in the shell",
    "commodore",
    "amiga",
    "ibm",
    "apple",
    "windows",
    "bioshock",
    "nautilus",
    "half-life",
)


@pytest.mark.parametrize("identifiant", POP)
def test_revue_d_originalite_documentee(identifiant: str) -> None:
    """EF-THM-04, EF-THM-05, ET-THM-08."""
    theme = CATALOGUE.theme(identifiant)
    revue = theme.manifeste.revue_originalite
    assert revue is not None and revue.elements_verifies
    assert theme.manifeste.assets == [] or all(
        a.provenance and a.licence for a in theme.manifeste.assets
    )
    texte = " ".join(
        p.read_text(encoding="utf-8").lower()
        for p in (DOSSIER_LIVRES / identifiant).rglob("*.json")
    )
    trouves = [n for n in NOMS_PROTEGES if re.search(rf"\b{re.escape(n)}\b", texte)]
    assert trouves == []


def test_aucun_asset_non_declare_dans_les_themes_livres() -> None:
    """EF-THM-05 : tout fichier d'un thème livré est déclaré avec provenance et licence."""
    for dossier in DOSSIER_LIVRES.iterdir():
        declares = (
            {
                a["fichier"]
                for a in json.loads((dossier / "theme.json").read_text("utf-8"))["assets"]
            }
            if "assets" in json.loads((dossier / "theme.json").read_text("utf-8"))
            else set()
        )
        presents = (
            {
                str(p.relative_to(dossier)).replace("\\", "/")
                for p in (dossier / "assets").rglob("*")
                if p.is_file()
            }
            if (dossier / "assets").is_dir()
            else set()
        )
        assert presents <= declares, dossier.name


def test_les_fichiers_sont_du_json_lisible() -> None:
    for fichier in Path(DOSSIER_LIVRES).rglob("*.json"):
        json.loads(fichier.read_text(encoding="utf-8"))

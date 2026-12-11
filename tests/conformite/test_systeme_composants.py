"""EF-GUI-06 : un seul système de composants, cohérent sur toutes les vues (ADR 0048).

Contrôles statiques de l'interface (``ui/src``) :

- couleurs, polices et espacements de la feuille de style passent par les jetons du thème
  (``--estran-*``), seule source de vérité des thèmes clair et sombre ;
- chaque jeton utilisé sans valeur de repli est défini par chaque thème livré ;
- aucun composant ne fixe sa propre couleur, police ou marge en ligne ;
- les boutons et champs viennent du même jeu de classes (``bouton``, ``champ``) ;
- chaque page déclarée dans la navigation est construite avec ces composants.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from estran.themes.catalogue import Catalogue
from estran.themes.compilateur import compiler_css
from estran.themes.modele import ConfigInterface

RACINE = Path(__file__).resolve().parents[2]
UI = RACINE / "ui" / "src"
FEUILLE = UI / "styles.css"

#: Mots-clés de couleur admis hors jetons : transparence, héritage, couleurs système du mode
#: de contraste forcé (Windows), qui doivent justement ignorer le thème.
MOTS_CLES = {
    "transparent", "none", "inherit", "currentcolor", "unset", "initial",
    "highlight", "highlighttext", "canvas", "canvastext", "buttontext", "buttonface",
    "graytext", "linktext", "field", "fieldtext", "mark", "marktext",
}  # fmt: skip
PROPRIETES_COULEUR = re.compile(
    r"^\s*(color|background(?:-color)?|border(?:-[a-z-]+)?-color|outline-color|fill|stroke|"
    r"caret-color|accent-color|text-decoration-color)\s*:\s*([^;]+);",
    re.M,
)
PROPRIETES_ESPACE = re.compile(
    r"^\s*((?:margin|padding)(?:-[a-z-]+)?|gap|row-gap|column-gap)\s*:\s*([^;]+);", re.M
)
COULEUR_LITTERALE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|oklch|lab)\(")
#: Petits réglages optiques en em admis (alignement d'une icône sur la ligne de texte).
AJUSTEMENT_OPTIQUE = re.compile(r"^-?0?\.\d+em$")


def _feuille() -> str:
    return re.sub(r"/\*.*?\*/", "", FEUILLE.read_text(encoding="utf-8"), flags=re.S)


def _sources_tsx() -> list[Path]:
    return sorted(UI.rglob("*.tsx"))


def test_ef_gui_06_couleurs_de_la_feuille_tirees_des_jetons() -> None:
    fautes = []
    for propriete, valeur in PROPRIETES_COULEUR.findall(_feuille()):
        v = valeur.strip().lower()
        if "var(--estran-" in v or v in MOTS_CLES or v.split()[0] in MOTS_CLES:
            continue
        fautes.append(f"{propriete}: {valeur}")
    assert not COULEUR_LITTERALE.search(_feuille()), "couleur littérale dans styles.css"
    assert fautes == []


def test_ef_gui_06_polices_tirees_des_jetons() -> None:
    familles = re.findall(r"font-family\s*:\s*([^;]+);", _feuille())
    assert familles
    assert all(f.strip().startswith("var(--estran-typographie-") for f in familles), familles


def test_ef_gui_06_espacements_tires_de_l_echelle() -> None:
    fautes = []
    for propriete, valeur in PROPRIETES_ESPACE.findall(_feuille()):
        for terme in valeur.split():
            if (
                terme in {"0", "auto", "inherit"}
                or terme.startswith(
                    ("var(--estran-espace-", "calc(var(--estran-espace-", "var(--estran-texte-")
                )
                or AJUSTEMENT_OPTIQUE.match(terme)
            ):
                continue
            fautes.append(f"{propriete}: {valeur}")
            break
    assert fautes == []


@pytest.mark.parametrize("theme", sorted(Catalogue(plugins=False).ids()))
def test_ef_gui_06_chaque_theme_definit_les_jetons_de_l_interface(theme: str) -> None:
    """Un jeton sans repli manquant dans un thème laisserait une vue sans couleur."""
    utilises = set(re.findall(r"var\((--estran-[a-z0-9-]+)\)", _feuille()))
    css = compiler_css(Catalogue(plugins=False), ConfigInterface(theme=theme))
    definis = set(re.findall(r"(--estran-[a-z0-9-]+)\s*:", css))
    assert utilises - definis == set()


def test_ef_gui_06_aucun_style_en_ligne_de_couleur_police_ou_marge() -> None:
    interdits = re.compile(
        r"style=\{\{[^}]*\b(color|background|font[A-Za-z]*|padding[A-Za-z]*|margin(?:Top|Bottom|Left|Right)?|border[A-Za-z]*)\s*:"
    )
    fautes = [
        f"{p.relative_to(UI)} : {m.group(0)[:60]}"
        for p in _sources_tsx()
        for m in interdits.finditer(p.read_text(encoding="utf-8"))
    ]
    assert fautes == []


def test_ef_gui_06_couleurs_des_composants_lues_dans_le_theme() -> None:
    """Les dessins (ECharts, canevas) lisent les jetons ; un littéral n'est qu'un repli."""
    fautes = []
    for chemin in _sources_tsx():
        for numero, ligne in enumerate(chemin.read_text(encoding="utf-8").splitlines(), 1):
            if COULEUR_LITTERALE.search(ligne) and "jeton(" not in ligne:
                fautes.append(f"{chemin.relative_to(UI)}:{numero}")
    assert fautes == []


def test_ef_gui_06_boutons_et_champs_d_un_seul_jeu() -> None:
    classes_boutons: set[str] = set()
    for chemin in _sources_tsx():
        texte = chemin.read_text(encoding="utf-8")
        for bloc in re.findall(r"<Button\b[^>]*>", texte, flags=re.S):
            if 'slot="' in bloc and "className" not in bloc:
                continue  # boutons internes d'un champ (incrément, déclencheur)
            classe = re.search(r'className=(?:"([^"]*)"|\{`([^`]*)`\})', bloc)
            assert classe, f"{chemin.relative_to(UI)} : bouton sans classe du système\n{bloc}"
            classes_boutons.add((classe.group(1) or classe.group(2)).split()[0])
        for bloc in re.findall(r"<(?:TextField|Select|NumberField)\b[^>]*>", texte, flags=re.S):
            assert 'className="champ"' in bloc, f"{chemin.relative_to(UI)} : {bloc[:80]}"
    # « etape-lien » : navigation entre les étapes de l'assistant (liste d'étapes).
    assert classes_boutons <= {"bouton", "etape-lien"}, classes_boutons


def test_ef_gui_06_etats_visuels_communs() -> None:
    """Focus (pour tout élément), survol, appui et désactivé stylés une fois pour les boutons."""
    feuille = _feuille()
    assert re.search(r"^:focus-visible,\s*\[data-focus-visible\]\s*\{", feuille, re.M)
    for etat in ("[data-hovered]", "[data-disabled]", "[data-pressed]"):
        assert re.search(r"\.bouton" + re.escape(etat), feuille), etat


def test_ef_gui_06_feuille_bien_formee() -> None:
    """Accolades équilibrées : une règle non fermée avalerait toutes les suivantes."""
    profondeur = 0
    for numero, ligne in enumerate(_feuille().splitlines(), 1):
        profondeur += ligne.count("{") - ligne.count("}")
        assert profondeur >= 0, f"styles.css : accolade fermante en trop, ligne {numero}"
    assert profondeur == 0, "styles.css : règle non fermée"

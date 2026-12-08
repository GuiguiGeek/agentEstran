"""Lecture des jetons au format Design Tokens (DTCG, version stable 2025.10).

Le fichier ``jetons.tokens.json`` d'un thème est un arbre de groupes ; une feuille est un objet
qui porte ``$value`` (et éventuellement ``$type``, hérité du groupe parent sinon). Les alias
``{groupe.jeton}`` sont résolus après fusion des couches. Les couleurs s'écrivent sous la forme
officielle ``{"colorSpace": "srgb", "components": [r, g, b], "hex": "#rrggbb"}`` ; la forme courte
``"#rrggbb"`` est aussi acceptée pour faciliter l'écriture à la main.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from estran.themes.couleurs import Couleur

__all__ = [
    "ErreurJetons",
    "Jeton",
    "aplatir",
    "fusionner",
    "resoudre",
    "valeur_css",
]

TYPES_CONNUS = frozenset(
    {
        "color",
        "dimension",
        "fontFamily",
        "fontWeight",
        "duration",
        "cubicBezier",
        "number",
        "shadow",
        "strokeStyle",
    }
)
_ALIAS = re.compile(r"^\{([^{}]+)\}$")
# Valeurs CSS autorisées dans une chaîne libre : ni bloc, ni fin de déclaration, ni balise,
# ni ressource distante. Un thème importé ne peut donc pas injecter de CSS ni charger d'URL.
_CSS_INTERDIT = re.compile(r"[;{}<>\\]|/\*|@import|expression\s*\(|javascript:", re.IGNORECASE)
_URL = re.compile(r"url\(\s*(['\"]?)([^'\")]*)\1\s*\)", re.IGNORECASE)


class ErreurJetons(ValueError):
    """Fichier de jetons mal formé : chemin du jeton et correction attendue."""


@dataclass(frozen=True, slots=True)
class Jeton:
    chemin: str
    type: str
    valeur: Any


def aplatir(
    arbre: Mapping[str, Any], prefixe: str = "", type_herite: str | None = None
) -> dict[str, Jeton]:
    """Transforme l'arbre DTCG en dictionnaire ``chemin.pointe -> Jeton`` (alias non résolus)."""
    resultat: dict[str, Jeton] = {}
    type_groupe = arbre.get("$type", type_herite)
    for cle, noeud in arbre.items():
        if cle.startswith("$"):
            continue
        chemin = f"{prefixe}.{cle}" if prefixe else cle
        if not isinstance(noeud, Mapping):
            raise ErreurJetons(f"{chemin} : un groupe ou un jeton (objet JSON) est attendu")
        if "$value" in noeud:
            type_jeton = noeud.get("$type", type_groupe)
            if type_jeton is None:
                raise ErreurJetons(f"{chemin} : $type manquant (sur le jeton ou son groupe)")
            if type_jeton not in TYPES_CONNUS:
                raise ErreurJetons(
                    f"{chemin} : $type {type_jeton!r} inconnu, attendu parmi {sorted(TYPES_CONNUS)}"
                )
            resultat[chemin] = Jeton(chemin, type_jeton, noeud["$value"])
        else:
            resultat.update(aplatir(noeud, chemin, type_groupe))
    return resultat


def fusionner(*couches: Mapping[str, Jeton]) -> dict[str, Jeton]:
    """Fusionne des couches aplaties ; la dernière l'emporte."""
    resultat: dict[str, Jeton] = {}
    for couche in couches:
        resultat.update(couche)
    return resultat


def resoudre(jetons: Mapping[str, Jeton]) -> dict[str, Jeton]:
    """Remplace les alias ``{a.b}`` par la valeur visée ; détecte cycles et cibles absentes."""

    def valeur(chemin: str, pile: tuple[str, ...]) -> Any:
        jeton = jetons[chemin]
        if isinstance(jeton.valeur, str) and (m := _ALIAS.match(jeton.valeur)):
            cible = m.group(1)
            if cible in pile:
                raise ErreurJetons(f"{chemin} : alias circulaire ({' -> '.join((*pile, cible))})")
            if cible not in jetons:
                raise ErreurJetons(f"{chemin} : l'alias vise {cible}, qui n'existe pas")
            return valeur(cible, (*pile, cible))
        return jeton.valeur

    return {c: Jeton(c, j.type, valeur(c, (c,))) for c, j in jetons.items()}


def couleur(jeton: Jeton) -> Couleur:
    v = jeton.valeur
    if isinstance(v, str):
        return Couleur.depuis_hex(v)
    if isinstance(v, Mapping):
        if v.get("hex"):
            return Couleur.depuis_hex(str(v["hex"]))
        if v.get("colorSpace") == "srgb" and len(v.get("components", [])) == 3:
            r, g, b = (float(c) for c in v["components"])
            return Couleur(r, g, b)
    raise ErreurJetons(f"{jeton.chemin} : couleur sRGB attendue (hex ou colorSpace srgb)")


def dimension_px(jeton: Jeton, base_px: float = 16.0) -> float:
    v = jeton.valeur
    if isinstance(v, Mapping) and "value" in v:
        unite = v.get("unit", "px")
        if unite == "px":
            return float(v["value"])
        if unite == "rem":
            return float(v["value"]) * base_px
    raise ErreurJetons(f"{jeton.chemin} : dimension attendue, ex. {{'value': 16, 'unit': 'px'}}")


def _dimension_css(v: Any, chemin: str) -> str:
    if isinstance(v, Mapping) and "value" in v and v.get("unit", "px") in ("px", "rem"):
        nombre = float(v["value"])
        texte = f"{nombre:g}"
        return "0" if nombre == 0 else f"{texte}{v.get('unit', 'px')}"
    raise ErreurJetons(f"{chemin} : dimension attendue, ex. {{'value': 16, 'unit': 'px'}}")


def _chaine_sure(texte: str, chemin: str) -> str:
    if _CSS_INTERDIT.search(texte):
        raise ErreurJetons(f"{chemin} : caractère ou mot-clé interdit dans une valeur CSS")
    for m in _URL.finditer(texte):
        cible = m.group(2)
        if ":" in cible or cible.startswith(("/", "..")) or "/../" in cible:
            raise ErreurJetons(
                f"{chemin} : seules les ressources du dossier assets/ du thème sont permises"
            )
    return texte


def valeur_css(jeton: Jeton) -> str:
    """Valeur CSS d'un jeton résolu ; refuse toute valeur qui pourrait injecter du CSS."""
    v, t, c = jeton.valeur, jeton.type, jeton.chemin
    if t == "color":
        return couleur(jeton).hex
    if t == "dimension":
        return _dimension_css(v, c)
    if t == "duration":
        if isinstance(v, Mapping) and v.get("unit") in ("ms", "s"):
            return f"{float(v['value']):g}{v['unit']}"
        raise ErreurJetons(f"{c} : durée attendue, ex. {{'value': 150, 'unit': 'ms'}}")
    if t == "number":
        if isinstance(v, int | float) and not isinstance(v, bool):
            return f"{float(v):g}"
        raise ErreurJetons(f"{c} : nombre attendu")
    if t == "fontWeight":
        if isinstance(v, int) and 1 <= v <= 1000:
            return str(v)
        raise ErreurJetons(f"{c} : graisse attendue entre 1 et 1000")
    if t == "fontFamily":
        familles = [v] if isinstance(v, str) else v
        if not isinstance(familles, list) or not all(isinstance(f, str) for f in familles):
            raise ErreurJetons(f"{c} : nom de police ou liste de noms attendu")
        generiques = {
            "serif",
            "sans-serif",
            "monospace",
            "cursive",
            "fantasy",
            "system-ui",
            "ui-monospace",
            "ui-sans-serif",
            "ui-serif",
            "ui-rounded",
            "math",
        }
        morceaux = [
            f if f in generiques else '"' + _chaine_sure(f, c).replace('"', "") + '"'
            for f in familles
        ]
        return ", ".join(morceaux)
    if t == "cubicBezier":
        if isinstance(v, list) and len(v) == 4:
            return "cubic-bezier(" + ", ".join(f"{float(x):g}" for x in v) + ")"
        raise ErreurJetons(f"{c} : quatre nombres attendus")
    if t == "strokeStyle":
        if v in ("solid", "dashed", "dotted", "double", "groove", "ridge", "outset", "inset"):
            return str(v)
        raise ErreurJetons(f"{c} : style de trait CSS attendu (solid, dashed…)")
    if t == "shadow":
        ombres = v if isinstance(v, list) else [v]
        rendu = []
        for o in ombres:
            if not isinstance(o, Mapping):
                raise ErreurJetons(f"{c} : ombre attendue (color, offsetX, offsetY, blur, spread)")
            teinte = couleur(Jeton(c, "color", o["color"]))
            brut = o["color"]
            alpha = float(brut.get("alpha", 1)) if isinstance(brut, Mapping) else 1.0
            r, g, b = (round(x * 255) for x in (teinte.r, teinte.g, teinte.b))
            morceaux = [
                _dimension_css(o.get(k, {"value": 0, "unit": "px"}), c)
                for k in ("offsetX", "offsetY", "blur", "spread")
            ]
            prefixe = "inset " if o.get("inset") else ""
            rendu.append(f"{prefixe}{' '.join(morceaux)} rgb({r} {g} {b} / {alpha:g})")
        return ", ".join(rendu) if rendu else "none"
    raise ErreurJetons(f"{c} : type {t!r} non pris en charge")


def chaine_css_sure(texte: str, chemin: str) -> str:
    """Valide une chaîne CSS libre (décorations) : pas d'injection, pas d'URL externe."""
    return _chaine_sure(texte, chemin)

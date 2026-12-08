"""Contrat des jetons : ce que tout thème complet définit, et les règles qu'il doit tenir.

Les composants de l'interface n'utilisent que ces jetons sémantiques (ET-THM-02) ; c'est ce qui
permet de vérifier un thème une fois pour toutes, sans connaître les écrans.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "JETONS_OBLIGATOIRES",
    "MINIMUMS_PX",
    "PAIRES",
    "SERIES",
    "SEUIL_DISTANCE_SERIES",
    "Paire",
]

SERIES = tuple(f"graphique.serie-{i}" for i in range(1, 7))

JETONS_OBLIGATOIRES: dict[str, str] = {
    **{
        f"couleur.{n}": "color"
        for n in (
            "fond",
            "surface",
            "surface-relevee",
            "texte",
            "texte-attenue",
            "lien",
            "accent",
            "texte-sur-accent",
            "bordure-controle",
            "separateur",
            "focus",
            "selection-fond",
            "selection-texte",
            "succes",
            "alerte",
            "erreur",
            "info",
        )
    },
    "graphique.fond": "color",
    **dict.fromkeys(SERIES, "color"),
    "typographie.police-texte": "fontFamily",
    "typographie.police-titre": "fontFamily",
    "typographie.police-code": "fontFamily",
    "typographie.taille-base": "dimension",
    "typographie.taille-petite": "dimension",
    "typographie.echelle-titres": "number",
    "typographie.interlignage": "number",
    "typographie.graisse-texte": "fontWeight",
    "typographie.graisse-titre": "fontWeight",
    **{f"espace.{n}": "dimension" for n in ("xs", "s", "m", "l", "xl")},
    **{f"arrondi.{n}": "dimension" for n in ("petit", "moyen", "grand")},
    "bordure.epaisseur": "dimension",
    "bordure.style": "strokeStyle",
    "focus.epaisseur": "dimension",
    "focus.decalage": "dimension",
    "focus.style": "strokeStyle",
    "cible.taille-min": "dimension",
    "ombre.relief": "shadow",
    "animation.duree-courte": "duration",
    "animation.duree-longue": "duration",
    "animation.courbe": "cubicBezier",
    "transparence.voile": "number",
    "transparence.flou": "dimension",
}


@dataclass(frozen=True, slots=True)
class Paire:
    avant_plan: str
    fond: str
    minimum: float
    critere: str


def _paires() -> tuple[Paire, ...]:
    texte, composant = 4.5, 3.0
    fonds = ("couleur.fond", "couleur.surface", "couleur.surface-relevee")
    paires: list[Paire] = []
    for f in fonds:
        for t in ("texte", "texte-attenue", "lien", "succes", "alerte", "erreur", "info"):
            paires.append(Paire(f"couleur.{t}", f, texte, "RGAA 3.2 / WCAG 1.4.3"))
        for c in ("accent", "bordure-controle", "focus"):
            paires.append(Paire(f"couleur.{c}", f, composant, "RGAA 3.3 / WCAG 1.4.11"))
    paires.append(Paire("couleur.texte-sur-accent", "couleur.accent", texte, "RGAA 3.2"))
    paires.append(Paire("couleur.selection-texte", "couleur.selection-fond", texte, "RGAA 3.2"))
    paires.extend(Paire(s, "graphique.fond", composant, "RGAA 3.3 / WCAG 1.4.11") for s in SERIES)
    return tuple(paires)


PAIRES = _paires()

# Tailles minimales (en px, à 100 % de zoom).
MINIMUMS_PX: dict[str, tuple[float, str]] = {
    "typographie.taille-base": (16.0, "texte courant d'au moins 16 px"),
    "typographie.taille-petite": (14.0, "petit texte d'au moins 14 px"),
    "focus.epaisseur": (2.0, "indicateur de focus d'au moins 2 px (WCAG 2.4.13)"),
    # Le contour de focus est détaché du composant : il se dessine sur le fond de la page,
    # dont le contraste est vérifié, quelle que soit la couleur du composant lui-même.
    "focus.decalage": (2.0, "contour de focus détaché d'au moins 2 px du composant"),
    "cible.taille-min": (24.0, "cible cliquable d'au moins 24 px (WCAG 2.5.8)"),
}
INTERLIGNAGE_MIN = 1.4
DUREE_LONGUE_MAX_MS = 500.0

# Écart perceptuel minimal (OKLab, sur 100) entre deux séries d'un graphique.
SEUIL_DISTANCE_SERIES = 12.0

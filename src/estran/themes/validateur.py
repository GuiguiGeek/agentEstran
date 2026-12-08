"""Validateur de thème (EF-THM-06, ET-THM-03).

Vérifie, sur les jetons complets d'un thème : présence et type des jetons du contrat, contrastes
de toutes les paires déclarées, tailles minimales, focus, durées d'animation, séparation des
séries de graphiques et sûreté des valeurs CSS. :func:`corriger` propose, pour chaque point en
échec, la valeur conforme la plus proche de l'intention du thème.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from estran.themes import contrat
from estran.themes.couleurs import Couleur, Vision, contraste, distance, eclaircir_pour_contraste
from estran.themes.couleurs import simuler as simuler_vision
from estran.themes.jetons import (
    ErreurJetons,
    Jeton,
    chaine_css_sure,
    couleur,
    dimension_px,
    valeur_css,
)

__all__ = ["Constat", "Gravite", "Rapport", "corriger", "verifier", "verifier_series"]


class Gravite(StrEnum):
    ERREUR = "erreur"
    AVERTISSEMENT = "avertissement"


@dataclass(frozen=True, slots=True)
class Constat:
    regle: str
    jeton: str
    message: str
    gravite: Gravite = Gravite.ERREUR
    correction: Jeton | None = None


@dataclass
class Rapport:
    constats: list[Constat] = field(default_factory=list)
    contrastes: dict[tuple[str, str], float] = field(default_factory=dict)

    @property
    def erreurs(self) -> list[Constat]:
        return [c for c in self.constats if c.gravite is Gravite.ERREUR]

    @property
    def conforme(self) -> bool:
        return not self.erreurs

    def texte(self) -> str:
        if not self.constats:
            return "Conforme : aucun point en échec."
        lignes = []
        for c in self.constats:
            ligne = f"[{c.gravite}] {c.regle} — {c.jeton} : {c.message}"
            if c.correction is not None:
                ligne += f" → proposé : {valeur_css(c.correction)}"
            lignes.append(ligne)
        return "\n".join(lignes)


def _hex(c: Couleur) -> dict[str, object]:
    return {"colorSpace": "srgb", "components": c.composantes, "hex": c.hex}


def _structure(jetons: Mapping[str, Jeton], rapport: Rapport) -> bool:
    ok = True
    for chemin, attendu in contrat.JETONS_OBLIGATOIRES.items():
        jeton = jetons.get(chemin)
        if jeton is None:
            rapport.constats.append(Constat("THM-STRUCTURE", chemin, f"jeton {attendu} manquant"))
            ok = False
        elif jeton.type != attendu:
            rapport.constats.append(
                Constat("THM-STRUCTURE", chemin, f"type {jeton.type!r}, attendu {attendu!r}")
            )
            ok = False
    for chemin, jeton in jetons.items():
        try:
            valeur_css(jeton)
        except ErreurJetons as exc:
            rapport.constats.append(Constat("THM-VALEUR", chemin, str(exc)))
            ok = False
    return ok


def _contrastes(jetons: Mapping[str, Jeton], rapport: Rapport) -> None:
    for paire in contrat.PAIRES:
        avant, fond = couleur(jetons[paire.avant_plan]), couleur(jetons[paire.fond])
        ratio = contraste(avant, fond)
        rapport.contrastes[(paire.avant_plan, paire.fond)] = ratio
        if ratio + 1e-9 >= paire.minimum:
            continue
        corrige = eclaircir_pour_contraste(avant, fond, paire.minimum)
        rapport.constats.append(
            Constat(
                "THM-CONTRASTE",
                paire.avant_plan,
                f"contraste {ratio:.2f}:1 sur {paire.fond}, minimum {paire.minimum}:1 "
                f"({paire.critere})",
                correction=None
                if corrige is None
                else Jeton(paire.avant_plan, "color", _hex(corrige)),
            )
        )


def _tailles(jetons: Mapping[str, Jeton], rapport: Rapport) -> None:
    for chemin, (minimum, libelle) in contrat.MINIMUMS_PX.items():
        valeur = dimension_px(jetons[chemin])
        if valeur < minimum:
            rapport.constats.append(
                Constat(
                    "THM-TAILLE",
                    chemin,
                    f"{valeur:g} px : {libelle}",
                    correction=Jeton(chemin, "dimension", {"value": minimum, "unit": "px"}),
                )
            )
    interlignage = float(jetons["typographie.interlignage"].valeur)
    if interlignage < contrat.INTERLIGNAGE_MIN:
        rapport.constats.append(
            Constat(
                "THM-TAILLE",
                "typographie.interlignage",
                f"{interlignage:g} : interlignage d'au moins {contrat.INTERLIGNAGE_MIN}",
                correction=Jeton("typographie.interlignage", "number", contrat.INTERLIGNAGE_MIN),
            )
        )
    if jetons["focus.style"].valeur not in ("solid", "double", "dashed"):
        rapport.constats.append(
            Constat(
                "THM-FOCUS",
                "focus.style",
                "style de focus peu visible ; utiliser solid, double ou dashed",
                correction=Jeton("focus.style", "strokeStyle", "solid"),
            )
        )
    duree = jetons["animation.duree-longue"].valeur
    ms = float(duree["value"]) * (1000 if duree.get("unit") == "s" else 1)
    if ms > contrat.DUREE_LONGUE_MAX_MS:
        rapport.constats.append(
            Constat(
                "THM-ANIMATION",
                "animation.duree-longue",
                f"{ms:g} ms : animations longues déconseillées "
                f"(maximum {contrat.DUREE_LONGUE_MAX_MS:g} ms)",
                gravite=Gravite.AVERTISSEMENT,
            )
        )


def verifier_series(
    series: Iterable[Couleur],
    visions: Iterable[Vision],
    seuil: float = contrat.SEUIL_DISTANCE_SERIES,
) -> list[tuple[Vision, int, int, float]]:
    """Paires de séries trop proches pour chaque vision simulée : (vision, i, j, écart)."""
    liste = list(series)
    echecs = []
    for vision in visions:
        vues = [simuler_vision(c, vision) for c in liste]
        for (i, a), (j, b) in itertools.combinations(enumerate(vues, 1), 2):
            ecart = distance(a, b)
            if ecart < seuil:
                echecs.append((vision, i, j, ecart))
    return echecs


def _series(jetons: Mapping[str, Jeton], rapport: Rapport) -> None:
    couleurs = [couleur(jetons[s]) for s in contrat.SERIES]
    for vision, i, j, ecart in verifier_series(couleurs, [Vision.NORMALE]):
        rapport.constats.append(
            Constat(
                "THM-GRAPHIQUE",
                f"graphique.serie-{i}",
                f"trop proche de graphique.serie-{j} ({ecart:.1f} < {contrat.SEUIL_DISTANCE_SERIES}"
                f", vision {vision})",
            )
        )


def _decorations(decorations: Mapping[str, str], rapport: Rapport) -> None:
    for nom, valeur in decorations.items():
        try:
            chaine_css_sure(valeur, f"decorations.{nom}")
        except ErreurJetons as exc:
            rapport.constats.append(Constat("THM-SECURITE", f"decorations.{nom}", str(exc)))


def verifier(jetons: Mapping[str, Jeton], decorations: Mapping[str, str] | None = None) -> Rapport:
    rapport = Rapport()
    if _structure(jetons, rapport):
        _contrastes(jetons, rapport)
        _tailles(jetons, rapport)
        _series(jetons, rapport)
    _decorations(decorations or {}, rapport)
    return rapport


def corriger(
    jetons: Mapping[str, Jeton], decorations: Mapping[str, str] | None = None
) -> tuple[dict[str, Jeton], Rapport]:
    """Applique les corrections proposées jusqu'à stabilité (six passes au plus).

    Renvoie les jetons corrigés et le rapport du thème d'origine. Un point sans correction
    possible (structure, sécurité) reste en échec : l'appelant retombe alors sur le thème de base.
    """
    initial = verifier(jetons, decorations)
    courant = dict(jetons)
    for _ in range(6):
        rapport = verifier(courant, decorations)
        corrections = [c.correction for c in rapport.constats if c.correction is not None]
        if not corrections:
            break
        for correction in corrections:
            courant[correction.chemin] = correction
    return courant, initial

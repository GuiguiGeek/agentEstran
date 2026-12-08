"""Calculs de couleur sans dépendance : contrastes WCAG, OKLab/OKLCH, simulation des daltonismes.

- Contraste : formule de luminance relative des WCAG 2.2 (critères 1.4.3, 1.4.6 et 1.4.11,
  repris par les critères 3.2 et 3.3 du RGAA 4.1.2).
- Distance perceptuelle : écart euclidien dans OKLab (Björn Ottosson, 2020), exprimé sur
  100 (une différence juste perceptible vaut environ 2).
- Daltonismes : matrices de Machado, Oliveira et Fernandes (2009), sévérité 1,0, appliquées
  en sRGB linéaire ; achromatopsie = luminance seule.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "Couleur",
    "Vision",
    "contraste",
    "distance",
    "eclaircir_pour_contraste",
    "simuler",
]

_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _vers_lineaire(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _vers_gamma(c: float) -> float:
    c = min(1.0, max(0.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


@dataclass(frozen=True, slots=True)
class Couleur:
    """Couleur sRGB opaque, composantes entre 0 et 1."""

    r: float
    g: float
    b: float

    @classmethod
    def depuis_hex(cls, texte: str) -> Couleur:
        m = _HEX.match(texte.strip())
        if not m:
            raise ValueError(f"couleur hexadécimale invalide : {texte!r} (attendu #rrggbb)")
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return cls(int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255)

    @classmethod
    def depuis_lineaire(cls, r: float, g: float, b: float) -> Couleur:
        return cls(_vers_gamma(r), _vers_gamma(g), _vers_gamma(b))

    @classmethod
    def depuis_oklch(cls, lum: float, chroma: float, teinte: float) -> Couleur:
        """Convertit depuis OKLCH en réduisant la chroma jusqu'à rentrer dans le gamut sRGB."""
        bas, haut = 0.0, chroma
        rgb = _oklch_vers_lineaire(lum, chroma, teinte)
        if _dans_gamut(rgb):
            return cls.depuis_lineaire(*rgb)
        for _ in range(24):
            milieu = (bas + haut) / 2
            if _dans_gamut(_oklch_vers_lineaire(lum, milieu, teinte)):
                bas = milieu
            else:
                haut = milieu
        return cls.depuis_lineaire(*_oklch_vers_lineaire(lum, bas, teinte))

    @property
    def hex(self) -> str:
        return "#" + "".join(
            f"{round(min(1, max(0, c)) * 255):02x}" for c in (self.r, self.g, self.b)
        )

    @property
    def composantes(self) -> list[float]:
        """Composantes arrondies, pour le format Design Tokens (``colorSpace: srgb``)."""
        return [round(c, 4) for c in (self.r, self.g, self.b)]

    @property
    def lineaire(self) -> tuple[float, float, float]:
        return (_vers_lineaire(self.r), _vers_lineaire(self.g), _vers_lineaire(self.b))

    @property
    def luminance(self) -> float:
        """Luminance relative WCAG."""
        r, g, b = self.lineaire
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    @property
    def oklab(self) -> tuple[float, float, float]:
        r, g, b = self.lineaire
        lc = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
        mc = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
        sc = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
        return (
            0.2104542553 * lc + 0.7936177850 * mc - 0.0040720468 * sc,
            1.9779984951 * lc - 2.4285922050 * mc + 0.4505937099 * sc,
            0.0259040371 * lc + 0.7827717662 * mc - 0.8086757660 * sc,
        )

    @property
    def oklch(self) -> tuple[float, float, float]:
        lum, a, b = self.oklab
        return lum, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _oklab_vers_lineaire(lum: float, a: float, b: float) -> tuple[float, float, float]:
    lc = (lum + 0.3963377774 * a + 0.2158037573 * b) ** 3
    mc = (lum - 0.1055613458 * a - 0.0638541728 * b) ** 3
    sc = (lum - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (
        4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
        -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
        -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc,
    )


def _oklch_vers_lineaire(lum: float, chroma: float, teinte: float) -> tuple[float, float, float]:
    h = math.radians(teinte)
    return _oklab_vers_lineaire(lum, chroma * math.cos(h), chroma * math.sin(h))


def _dans_gamut(rgb: tuple[float, float, float]) -> bool:
    return all(-1e-6 <= c <= 1 + 1e-6 for c in rgb)


def contraste(a: Couleur, b: Couleur) -> float:
    """Rapport de contraste WCAG, entre 1 et 21."""
    clair, sombre = sorted((a.luminance, b.luminance), reverse=True)
    return (clair + 0.05) / (sombre + 0.05)


def distance(a: Couleur, b: Couleur) -> float:
    """Écart perceptuel OKLab, sur 100."""
    return 100 * math.dist(a.oklab, b.oklab)


class Vision(StrEnum):
    NORMALE = "normale"
    PROTANOPIE = "protanopie"
    DEUTERANOPIE = "deuteranopie"
    TRITANOPIE = "tritanopie"
    ACHROMATOPSIE = "achromatopsie"


_MATRICES: dict[Vision, tuple[tuple[float, float, float], ...]] = {
    Vision.PROTANOPIE: (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    Vision.DEUTERANOPIE: (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    Vision.TRITANOPIE: (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}


def simuler(couleur: Couleur, vision: Vision) -> Couleur:
    """Couleur telle que perçue avec la vision donnée."""
    if vision is Vision.NORMALE:
        return couleur
    if vision is Vision.ACHROMATOPSIE:
        y = couleur.luminance
        return Couleur.depuis_lineaire(y, y, y)
    m = _MATRICES[vision]
    rgb = couleur.lineaire
    r, g, b = (sum(m[i][j] * rgb[j] for j in range(3)) for i in range(3))
    return Couleur.depuis_lineaire(r, g, b)


def eclaircir_pour_contraste(
    avant_plan: Couleur, fond: Couleur, cible: float, marge: float = 0.05
) -> Couleur | None:
    """Couleur la plus proche de ``avant_plan`` (même teinte et chroma OKLCH, luminosité
    ajustée) qui atteint le contraste ``cible`` sur ``fond`` ; ``None`` si impossible.

    On essaie les deux sens (plus clair, plus sombre) et on garde le plus petit déplacement.
    """
    if contraste(avant_plan, fond) >= cible:
        return avant_plan
    lum, chroma, teinte = avant_plan.oklch
    visee = cible + marge
    candidats: list[tuple[float, Couleur]] = []
    for extreme in (0.0, 1.0):
        bout = Couleur.depuis_oklch(extreme, chroma, teinte)
        if contraste(bout, fond) < visee:
            continue
        pres, loin = lum, extreme
        for _ in range(30):
            milieu = (pres + loin) / 2
            if contraste(Couleur.depuis_oklch(milieu, chroma, teinte), fond) >= visee:
                loin = milieu
            else:
                pres = milieu
        candidats.append((abs(loin - lum), Couleur.depuis_oklch(loin, chroma, teinte)))
    if not candidats:
        return None
    return min(candidats, key=lambda c: c[0])[1]

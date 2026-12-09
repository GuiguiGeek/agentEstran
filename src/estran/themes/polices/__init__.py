"""Polices de lisibilité embarquées (ET-THM-06).

- **Atkinson Hyperlegible** (Braille Institute, licence SIL OFL 1.1) : conçue pour la basse
  vision ; repli de la police « lisibilité » tant que Luciole n'est pas présente.
- **Luciole** (Laurent Bourcellier et Jonathan Perez pour le Centre technique régional pour
  la déficience visuelle, licence CC BY 4.0) : police de référence pour la basse vision. Ses
  fichiers se déposent dans ``luciole/`` (voir son ``LISEZMOI.md``) ; elle est utilisée dès
  qu'ils sont là.
- **OpenDyslexic** (Abbie Gonzalez, licence SIL OFL 1.1) : police pour les lecteurs
  dyslexiques.

Les fichiers viennent des paquets Fontsource 5.3.1 (sous-ensemble latin, WOFF2), qui
redistribuent les polices d'origine sans modification. Les règles ``@font-face`` sont
servies par l'API locale avec la feuille du thème ; ``font-display: swap`` affiche le texte
tout de suite dans la police de repli.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

__all__ = ["DOSSIER_POLICES", "POLICES", "FichierPolice", "Police", "regles_font_face"]

DOSSIER_POLICES = Path(__file__).resolve().parent


@dataclass(frozen=True)
class FichierPolice:
    poids: int
    style: str  # normal ou italic
    #: Noms acceptés, du préféré au moins bon : le premier présent est servi.
    noms: tuple[str, ...]


@dataclass(frozen=True)
class Police:
    famille: str
    dossier: str
    licence: str
    fichiers: tuple[FichierPolice, ...]

    def presents(self) -> list[tuple[FichierPolice, str]]:
        """Fichiers disponibles sur le disque, avec le nom retenu pour chacun."""
        trouves: list[tuple[FichierPolice, str]] = []
        for f in self.fichiers:
            for nom in f.noms:
                if (DOSSIER_POLICES / self.dossier / nom).is_file():
                    trouves.append((f, nom))
                    break
        return trouves


def _fontsource(prefixe: str) -> tuple[FichierPolice, ...]:
    return tuple(
        FichierPolice(poids, style, (f"{prefixe}-latin-{poids}-{style}.woff2",))
        for poids in (400, 700)
        for style in ("normal", "italic")
    )


#: Noms des fichiers de l'archive officielle de Luciole (TTF), ou convertis en WOFF2.
_LUCIOLE = (
    FichierPolice(400, "normal", ("Luciole-Regular.woff2", "Luciole-Regular.ttf")),
    FichierPolice(700, "normal", ("Luciole-Bold.woff2", "Luciole-Bold.ttf")),
    FichierPolice(400, "italic", ("Luciole-Regular-Italic.woff2", "Luciole-Regular-Italic.ttf")),
    FichierPolice(700, "italic", ("Luciole-Bold-Italic.woff2", "Luciole-Bold-Italic.ttf")),
)

POLICES: tuple[Police, ...] = (
    Police("Luciole", "luciole", "CC-BY-4.0", _LUCIOLE),
    Police(
        "Atkinson Hyperlegible",
        "atkinson-hyperlegible",
        "OFL-1.1",
        _fontsource("atkinson-hyperlegible"),
    ),
    Police("OpenDyslexic", "opendyslexic", "OFL-1.1", _fontsource("opendyslexic")),
)

_FORMATS = {".woff2": "woff2", ".ttf": "truetype"}


def regles_font_face(url_base: str = "/polices") -> str:
    """Règles ``@font-face`` des polices présentes, adresses relatives à ``url_base``."""
    regles: list[str] = []
    for police in POLICES:
        for fichier, nom in police.presents():
            format_ = _FORMATS[Path(nom).suffix]
            regles.append(
                "@font-face {\n"
                f'  font-family: "{police.famille}";\n'
                f"  font-style: {fichier.style};\n"
                f"  font-weight: {fichier.poids};\n"
                "  font-display: swap;\n"
                f'  src: url("{url_base}/{police.dossier}/{nom}") format("{format_}");\n'
                "}"
            )
    return "\n".join(regles) + ("\n" if regles else "")

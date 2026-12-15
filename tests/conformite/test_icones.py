"""Icônes marines de l'interface (ADR 0081) : décoratives, jamais seules porteuses du sens.

- le composant ``Icone`` est masqué des technologies d'assistance (``aria-hidden``) et ne
  prend pas le focus ;
- un lien ou un bouton dont le seul contenu est une icône a un nom accessible
  (``aria-label``), critère RGAA 6.2 et 11.9 ;
- les tracés sont dessinés au trait, à la couleur du texte : pas de couleur littérale.
"""

from __future__ import annotations

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
UI = RACINE / "ui" / "src"
ICONE = UI / "icones" / "Icone.tsx"
CHEMINS = UI / "icones" / "chemins.ts"

#: Contrôle (lien, bouton) dont le contenu n'est qu'une icône.
CONTROLE_ICONE_SEULE = re.compile(
    r"<(a|button|Button|Link)\b([^>]*)>\s*<Icone\b[^>]*/>\s*</\1>", re.S
)


def test_icone_decorative() -> None:
    texte = ICONE.read_text(encoding="utf-8")
    assert 'aria-hidden="true"' in texte
    assert 'focusable="false"' in texte
    assert "<title" not in texte


def test_controle_a_icone_seule_nomme() -> None:
    fautes = [
        f"{p.relative_to(UI)} : {m.group(0)[:80]}"
        for p in sorted(UI.rglob("*.tsx"))
        for m in CONTROLE_ICONE_SEULE.finditer(p.read_text(encoding="utf-8"))
        if "aria-label" not in m.group(2)
    ]
    assert fautes == []


def test_traces_sans_couleur() -> None:
    texte = CHEMINS.read_text(encoding="utf-8")
    noms = re.findall(r"^\s+(\w+): \"(M[^\"]+)\",$", texte, re.M)
    assert len(noms) >= 30
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|fill=|stroke=", texte)

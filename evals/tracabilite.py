"""Matrice de traçabilité générée automatiquement (ET-QUA-06, étape 1.10).

Relie chaque exigence fonctionnelle (EF-*) aux exigences techniques (ET-*) qui la servent et
aux fichiers de test qui citent l'une ou l'autre, d'après ``docs/exigences/exigences.yaml``.
Un test « cite » une exigence quand son identifiant apparaît dans le fichier (nom de test,
docstring, commentaire de section) : ``EF-KAN-06``, ``KAN-06`` ou ``test_kan_06_…``.
Un scénario de recette documenté compte aussi (critère 13.2 des spécifications) : une ligne
``- Scénario EF-XXX-NN : …`` d'un fichier de ``docs/recette/``.

    uv run python evals/tracabilite.py                   # matrice complète en Markdown
    uv run python evals/tracabilite.py --lot 1 --manques  # exigences DOIT du lot 1 sans test
    uv run python evals/tracabilite.py --sortie matrice.md
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RACINE_DEPOT = Path(__file__).resolve().parents[1]
EXIGENCES = RACINE_DEPOT / "docs" / "exigences" / "exigences.yaml"
DOSSIERS_TESTS = ("tests", "ui/e2e")
DOSSIER_SCENARIOS = "docs/recette"
SCENARIO = re.compile(r"^- Scénario ((?:EF-[A-Z]+-\d+)(?:,\s*EF-[A-Z]+-\d+)*)\s*:", re.M)
SUFFIXES = (".py", ".ts", ".tsx")


@dataclass
class Ligne:
    id: str
    niveau: str
    lot: int | None
    texte: str
    techniques: list[str] = field(default_factory=list)
    tests_directs: set[str] = field(default_factory=set)
    tests_via: dict[str, set[str]] = field(default_factory=dict)
    scenarios: set[str] = field(default_factory=set)

    @property
    def couverte(self) -> bool:
        return bool(self.tests_directs or self.scenarios) or any(self.tests_via.values())


def charger_exigences(chemin: Path = EXIGENCES) -> dict[str, Any]:
    donnees: dict[str, Any] = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    return donnees


def _motif(identifiant: str) -> re.Pattern[str]:
    prefixe, categorie, numero = identifiant.split("-")
    cat, pre = categorie.lower(), prefixe.lower()
    if prefixe == "EF":
        # « KAN-06 » ou « test_kan_06 » seuls valent EF-KAN-06, sauf après « ET- » / « et_ ».
        return re.compile(
            rf"(?<![A-Za-z]-)\b(?:EF-)?{categorie}-{numero}(?![0-9])|"
            rf"(?<![a-z0-9])(?<!et_)(?:ef_)?{cat}_{numero}(?![0-9])"
        )
    return re.compile(rf"\b{identifiant}(?![0-9])|(?<![a-z0-9]){pre}_{cat}_{numero}(?![0-9])")


def fichiers_de_test(racine: Path = RACINE_DEPOT) -> dict[str, str]:
    contenus: dict[str, str] = {}
    for dossier in DOSSIERS_TESTS:
        base = racine / dossier
        if not base.is_dir():
            continue
        for chemin in sorted(base.rglob("*")):
            # Le test de la matrice cite les écarts sans les couvrir.
            ignore = "node_modules" in chemin.parts or chemin.name == "test_tracabilite.py"
            if chemin.suffix in SUFFIXES and not ignore:
                relatif = chemin.relative_to(racine).as_posix()
                contenus[relatif] = chemin.read_text(encoding="utf-8", errors="replace")
    return contenus


def construire(racine: Path = RACINE_DEPOT) -> list[Ligne]:
    exigences = charger_exigences(racine / "docs" / "exigences" / "exigences.yaml")
    tests = fichiers_de_test(racine)

    def citants(identifiant: str) -> set[str]:
        motif = _motif(identifiant)
        return {f for f, contenu in tests.items() if motif.search(contenu)}

    lignes = {
        e["id"]: Ligne(e["id"], e["niveau"], e["lot"], e["texte"])
        for e in exigences["fonctionnelles"]
    }
    for et in exigences["techniques"]:
        cibles: set[str] = set()
        for ref in et["ef"]:
            if ref.count("-") == 1:  # « EF-QUA » : toute la catégorie
                cibles |= {i for i in lignes if i.startswith(ref + "-")}
            elif ref in lignes:
                cibles.add(ref)
        if not cibles:
            continue
        fichiers = citants(et["id"])
        for cible in cibles:
            lignes[cible].techniques.append(et["id"])
            lignes[cible].tests_via[et["id"]] = fichiers
    for ligne in lignes.values():
        ligne.tests_directs = citants(ligne.id)
    for chemin in sorted((racine / DOSSIER_SCENARIOS).glob("*.md")):
        relatif = chemin.relative_to(racine).as_posix()
        for trouve in SCENARIO.finditer(chemin.read_text(encoding="utf-8")):
            for identifiant in re.split(r",\s*", trouve.group(1)):
                if identifiant in lignes:
                    lignes[identifiant].scenarios.add(relatif)
    return list(lignes.values())


def markdown(lignes: Sequence[Ligne]) -> str:
    sortie = [
        "| Exigence | Niveau | Lot | Exigences techniques | Tests | Couverte |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for ligne in lignes:
        fichiers = set(ligne.tests_directs) | {f"{s} (scénario)" for s in ligne.scenarios}
        for liste in ligne.tests_via.values():
            fichiers |= liste
        tests = "<br>".join(sorted(fichiers)) or "—"
        sortie.append(
            f"| {ligne.id} | {ligne.niveau} | {ligne.lot or '—'} | "
            f"{', '.join(ligne.techniques) or '—'} | {tests} | "
            f"{'oui' if ligne.couverte else 'non'} |"
        )
    return "\n".join(sortie)


def main(arguments: Sequence[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description="Matrice de traçabilité EF → ET → tests")
    parseur.add_argument("--lot", type=int, help="Seulement les exigences de ce lot")
    parseur.add_argument("--manques", action="store_true", help="Seulement les DOIT sans test")
    parseur.add_argument("--sortie", type=Path, help="Écrit la matrice dans ce fichier")
    options = parseur.parse_args(arguments)

    lignes = construire()
    if options.lot is not None:
        lignes = [x for x in lignes if x.lot == options.lot]
    if options.manques:
        lignes = [x for x in lignes if x.niveau == "DOIT" and not x.couverte]
    couvertes = sum(1 for x in lignes if x.couverte)
    texte = f"{couvertes} exigences couvertes sur {len(lignes)}.\n\n" + markdown(lignes) + "\n"
    if options.sortie:
        options.sortie.write_text(texte, encoding="utf-8")
    else:
        print(texte, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

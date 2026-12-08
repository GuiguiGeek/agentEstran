"""ET-ARC-01 : le noyau ne dépend d'aucune implémentation concrète."""

import ast
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2] / "src" / "estran"
INTERDITS_DANS_LE_NOYAU = (
    "estran.modules",
    "estran.persistance",
    "estran.api",
    "estran.cli",
    "sqlalchemy",
    "alembic",
    "dulwich",
)
INTERDITS_DANS_LES_INTERFACES = ("estran.core", *INTERDITS_DANS_LE_NOYAU)


def _imports(fichier: Path) -> set[str]:
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    noms: set[str] = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            noms.update(a.name for a in noeud.names)
        elif isinstance(noeud, ast.ImportFrom) and noeud.module:
            noms.add(noeud.module)
    return noms


def _violations(dossier: Path, interdits: tuple[str, ...]) -> list[str]:
    trouvees = []
    for fichier in sorted(dossier.rglob("*.py")):
        for nom in _imports(fichier):
            if nom.startswith(interdits):
                trouvees.append(f"{fichier.relative_to(RACINE)} importe {nom}")
    return trouvees


def test_le_noyau_ne_depend_que_des_interfaces() -> None:
    assert _violations(RACINE / "core", INTERDITS_DANS_LE_NOYAU) == []


def test_les_interfaces_ne_dependent_de_rien_d_autre() -> None:
    assert _violations(RACINE / "interfaces", INTERDITS_DANS_LES_INTERFACES) == []

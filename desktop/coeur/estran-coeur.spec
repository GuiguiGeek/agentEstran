# -*- mode: python ; coding: utf-8 -*-
"""Gel du cœur Python en exécutable autonome (ET-PLT-01, EF-INS-02 ; ADR 0044).

Construit depuis la racine du dépôt, après la construction de l'interface web (ui/) :

    uv run --with pyinstaller==6.22.3 pyinstaller --noconfirm desktop/coeur/estran-coeur.spec

Sortie : dist/estran-coeur/ (mode « dossier », pas « fichier unique » : un fichier unique se
décompresserait à chaque lancement d'agent, ce qui ralentit et remplit le dossier temporaire).
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

DEPOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 (fourni par PyInstaller)

datas = []
binaries = []
hiddenimports = []

# Estran : tous les modules (les implémentations sont chargées par points d'entrée), ses
# données (thèmes, polices, interface construite) et les migrations Alembic, que celui-ci
# lit comme fichiers .py.
hiddenimports += collect_submodules("estran")
datas += collect_data_files("estran", include_py_files=True, includes=["persistance/migrations/**"])
datas += collect_data_files("estran", excludes=["**/*.py", "**/*.pyc", "**/__pycache__/**"])
if not (DEPOT / "src/estran/api/statique/index.html").is_file():
    raise SystemExit("Interface web absente : construire ui/ (pnpm build) avant le gel.")

# Points d'entrée « estran.modules » et versions lues par importlib.metadata.
datas += copy_metadata("estran", recursive=True)

# Dépendances qui chargent des données ou des modules à l'exécution.
# LiteLLM : sans l'interface web de son proxy, inutile ici (23 Mo).
datas += collect_data_files("litellm", excludes=["proxy/_experimental/**"])
hiddenimports += collect_submodules("litellm")
binaries += collect_all("litellm")[1]

for paquet in (
    "tiktoken",
    "tiktoken_ext",
    "tokenizers",
    "onnxruntime",
    "sqlite_vec",
    "uvicorn",
    "mcp",
    "dulwich",
    "alembic",
    "argon2",
    "rapidfuzz",
    "psutil",
    "pypdf",
    # Coffre des secrets : trousseau du système (Windows, macOS, Secret Service).
    "keyring",
    "cryptography",
    # HTTPS : magasin de certificats du système, liste certifi en repli (ADR 0053).
    "truststore",
    "certifi",
):
    try:
        d, b, h = collect_all(paquet)
    except Exception:  # paquet absent sur cette cible (onnxruntime sur macOS Intel)
        continue
    datas += d
    binaries += b
    hiddenimports += h

# L'exécutable sert aussi d'interpréteur aux scripts de l'outil « exécuter du code » : toute
# la bibliothèque standard y est, sauf les interfaces graphiques et les tests.
EXCLUS = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip", "venv"}
hiddenimports += sorted(
    nom for nom in sys.stdlib_module_names if nom not in EXCLUS and not nom.startswith("_")
)

# Configuration par défaut, copiée dans le dossier de données par « estran bureau preparer ».
datas += [(str(chemin), "config_defaut") for chemin in sorted((DEPOT / "config").glob("*.yaml"))]

a = Analysis(  # noqa: F821
    [str(DEPOT / "desktop/coeur/estran_coeur.py")],
    pathex=[str(DEPOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=sorted(EXCLUS),
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="estran-coeur",
    console=True,
    strip=False,
    upx=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="estran-coeur",
)

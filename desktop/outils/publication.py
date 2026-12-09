"""Outils de publication des installateurs (EF-INS-01, ET-QUA-05 ; ADR 0045).

Utilisé par le workflow manuel « Installateurs » (.github/workflows/installateurs.yml) :

- ``version`` : version du produit (pyproject.toml) au format semver exigé par Tauri ;
- ``collecter`` : copie les livrables d'une cible depuis le dossier ``bundle`` de Tauri, en
  donnant un nom unique aux archives de mise à jour macOS (``Estran.app.tar.gz``) ;
- ``manifeste`` : écrit ``latest.json`` (lu par le module de mise à jour) et ``SHA256SUMS``.

Sans dépendance : bibliothèque standard seulement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

#: Livrables reconnus dans le dossier ``bundle`` de Tauri.
SUFFIXES = (".exe", ".msi", ".dmg", ".app.tar.gz", ".AppImage", ".deb", ".rpm")

#: Cible du workflow → (système, architecture) au sens du module de mise à jour de Tauri.
CIBLES = {
    "windows-x64": ("windows", "x86_64"),
    "macos-arm64": ("darwin", "aarch64"),
    "macos-x64": ("darwin", "x86_64"),
    "linux-x64": ("linux", "x86_64"),
    "linux-arm64": ("linux", "aarch64"),
}

#: Type d'installateur → suffixe du fichier qui sert à la mise à jour.
INSTALLATEURS = {
    "nsis": "-setup.exe",
    "app": ".app.tar.gz",
    "appimage": ".AppImage",
    "deb": ".deb",
    "rpm": ".rpm",
}

#: Installateur par défaut d'un système (clé « système-architecture » sans suffixe).
PAR_DEFAUT = {"windows": "nsis", "darwin": "app", "linux": "appimage"}


def version_semver(version: str) -> str:
    """PEP 440 → semver : ``0.1.0.dev0`` → ``0.1.0-dev.0``, ``1.2.0rc1`` → ``1.2.0-rc.1``."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:\.?(dev|a|b|rc)\.?(\d+))?", version)
    if m is None:
        raise ValueError(f"Version non prise en charge : {version}")
    base = ".".join(m.group(i) for i in (1, 2, 3))
    if m.group(4) is None:
        return base
    etiquette = {"a": "alpha", "b": "beta"}.get(m.group(4), m.group(4))
    return f"{base}-{etiquette}.{m.group(5)}"


def lire_version(pyproject: Path) -> str:
    donnees = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return version_semver(donnees["project"]["version"])


def est_livrable(chemin: Path) -> bool:
    return chemin.is_file() and any(chemin.name.endswith(s) for s in SUFFIXES)


def collecter(bundle: Path, cible: str, version: str, sortie: Path) -> list[Path]:
    """Copie les livrables (et leurs signatures ``.sig``) d'une cible dans ``sortie``."""
    if cible not in CIBLES:
        raise ValueError(f"Cible inconnue : {cible}")
    _systeme, architecture = CIBLES[cible]
    sortie.mkdir(parents=True, exist_ok=True)
    copies = []
    for fichier in sorted(p for p in bundle.rglob("*") if est_livrable(p)):
        nom = fichier.name
        if nom.endswith(".app.tar.gz"):
            nom = f"Estran_{version}_{architecture}.app.tar.gz"
        destination = sortie / nom
        shutil.copy2(fichier, destination)
        copies.append(destination)
        signature = fichier.with_name(fichier.name + ".sig")
        if signature.is_file():
            shutil.copy2(signature, sortie / (nom + ".sig"))
    if not copies:
        raise FileNotFoundError(f"Aucun livrable dans {bundle}")
    return copies


def _type_installateur(nom: str) -> str | None:
    for type_, suffixe in INSTALLATEURS.items():
        if nom.endswith(suffixe):
            return type_
    return None


def manifeste(dossiers: dict[str, Path], version: str, depot: str, notes: str) -> dict[str, object]:
    """``latest.json`` : une entrée par système, architecture et installateur signé."""
    plateformes: dict[str, dict[str, str]] = {}
    for cible, dossier in sorted(dossiers.items()):
        systeme, architecture = CIBLES[cible]
        for fichier in sorted(dossier.iterdir()):
            type_ = _type_installateur(fichier.name)
            signature = fichier.with_name(fichier.name + ".sig")
            if type_ is None or not signature.is_file():
                continue
            entree = {
                "signature": signature.read_text(encoding="utf-8").strip(),
                "url": f"{depot}/releases/download/v{version}/{fichier.name}",
            }
            plateformes[f"{systeme}-{architecture}-{type_}"] = entree
            if PAR_DEFAUT[systeme] == type_:
                plateformes[f"{systeme}-{architecture}"] = entree
    return {
        "version": version,
        "notes": notes,
        "pub_date": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "platforms": plateformes,
    }


def empreintes(fichiers: list[Path]) -> str:
    """Contenu de ``SHA256SUMS`` (format de ``sha256sum``, vérifiable par ``sha256sum -c``)."""
    lignes = []
    for fichier in sorted(fichiers, key=lambda p: p.name):
        h = hashlib.sha256()
        with fichier.open("rb") as f:
            for bloc in iter(lambda: f.read(1 << 20), b""):
                h.update(bloc)
        lignes.append(f"{h.hexdigest()}  {fichier.name}")
    return "\n".join(lignes) + "\n"


def principal(arguments: list[str]) -> int:
    p = argparse.ArgumentParser(prog="publication", description=__doc__)
    sous = p.add_subparsers(dest="action", required=True)
    v = sous.add_parser("version")
    v.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    c = sous.add_parser("collecter")
    c.add_argument("--bundle", type=Path, required=True)
    c.add_argument("--cible", required=True, choices=sorted(CIBLES))
    c.add_argument("--version", required=True)
    c.add_argument("--sortie", type=Path, required=True)
    m = sous.add_parser("manifeste")
    m.add_argument("--entree", type=Path, required=True, help="Un sous-dossier par cible")
    m.add_argument("--version", required=True)
    m.add_argument("--depot", required=True)
    m.add_argument("--notes", default="")
    m.add_argument("--sortie", type=Path, required=True)
    args = p.parse_args(arguments)

    if args.action == "version":
        print(lire_version(args.pyproject))
        return 0
    if args.action == "collecter":
        for chemin in collecter(args.bundle, args.cible, args.version, args.sortie):
            print(chemin)
        return 0
    dossiers = {d.name: d for d in args.entree.iterdir() if d.is_dir() and d.name in CIBLES}
    if not dossiers:
        print(f"Aucune cible dans {args.entree}", file=sys.stderr)
        return 1
    args.sortie.mkdir(parents=True, exist_ok=True)
    tous = []
    for dossier in dossiers.values():
        for fichier in dossier.iterdir():
            if fichier.is_file():
                tous.append(fichier)
                shutil.copy2(fichier, args.sortie / fichier.name)
    latest = manifeste(dossiers, args.version, args.depot.rstrip("/"), args.notes)
    (args.sortie / "latest.json").write_text(
        json.dumps(latest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    livres = [args.sortie / f.name for f in tous] + [args.sortie / "latest.json"]
    (args.sortie / "SHA256SUMS").write_text(empreintes(livres), encoding="utf-8")
    print(f"{len(latest['platforms'])} entrées de mise à jour, {len(livres)} fichiers.")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))

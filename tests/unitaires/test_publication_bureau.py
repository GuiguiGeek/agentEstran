"""Publication des installateurs : version semver, livrables, latest.json et empreintes
(EF-INS-01, EF-INS-07, ET-QUA-05 ; ADR 0045)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

DEPOT = Path(__file__).resolve().parents[2]


def _module() -> ModuleType:
    chemin = DEPOT / "desktop" / "outils" / "publication.py"
    spec = importlib.util.spec_from_file_location("publication", chemin)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pub = _module()


@pytest.mark.parametrize(
    ("pep440", "semver"),
    [("0.1.0", "0.1.0"), ("0.1.0.dev0", "0.1.0-dev.0"), ("1.2.0rc1", "1.2.0-rc.1"),
     ("2.0.0a3", "2.0.0-alpha.3"), ("2.0.0b1", "2.0.0-beta.1")],
)  # fmt: skip
def test_version_semver(pep440: str, semver: str) -> None:
    assert pub.version_semver(pep440) == semver


def test_version_du_depot_lisible() -> None:
    assert pub.lire_version(DEPOT / "pyproject.toml")


def test_version_refusee() -> None:
    with pytest.raises(ValueError):
        pub.version_semver("1.0")


def _bundle(racine: Path, fichiers: dict[str, str]) -> Path:
    for nom, contenu in fichiers.items():
        chemin = racine / nom
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")
    return racine


def test_collecter_puis_manifeste_et_empreintes(tmp_path: Path) -> None:
    mac = _bundle(
        tmp_path / "mac",
        {"macos/Estran.app.tar.gz": "a", "macos/Estran.app.tar.gz.sig": "SIG-MAC",
         "dmg/Estran_0.2.0_aarch64.dmg": "d", "macos/Estran.app/Contents/Info.plist": "x"},
    )  # fmt: skip
    linux = _bundle(
        tmp_path / "linux",
        {"appimage/Estran_0.2.0_amd64.AppImage": "i",
         "appimage/Estran_0.2.0_amd64.AppImage.sig": "SIG-AI",
         "deb/Estran_0.2.0_amd64.deb": "b", "deb/Estran_0.2.0_amd64.deb.sig": "SIG-DEB",
         "rpm/Estran-0.2.0-1.x86_64.rpm": "r"},
    )  # fmt: skip
    win = _bundle(
        tmp_path / "win",
        {"nsis/Estran_0.2.0_x64-setup.exe": "e", "nsis/Estran_0.2.0_x64-setup.exe.sig": "SIG-WIN"},
    )
    livres = tmp_path / "livres"
    copies = pub.collecter(mac, "macos-arm64", "0.2.0", livres / "macos-arm64")
    assert {c.name for c in copies} == {
        "Estran_0.2.0_aarch64.app.tar.gz",
        "Estran_0.2.0_aarch64.dmg",
    }
    assert (livres / "macos-arm64" / "Estran_0.2.0_aarch64.app.tar.gz.sig").read_text() == "SIG-MAC"
    pub.collecter(linux, "linux-x64", "0.2.0", livres / "linux-x64")
    pub.collecter(win, "windows-x64", "0.2.0", livres / "windows-x64")

    sortie = tmp_path / "publication"
    code = pub.principal(
        ["manifeste", "--entree", str(livres), "--version", "0.2.0",
         "--depot", "https://github.com/x/y/", "--notes", "Notes", "--sortie", str(sortie)]
    )  # fmt: skip
    assert code == 0
    latest = json.loads((sortie / "latest.json").read_text())
    plateformes = latest["platforms"]
    assert latest["version"] == "0.2.0"
    assert plateformes["darwin-aarch64"] == plateformes["darwin-aarch64-app"]
    assert plateformes["darwin-aarch64"]["signature"] == "SIG-MAC"
    assert plateformes["linux-x86_64"]["url"].endswith("/v0.2.0/Estran_0.2.0_amd64.AppImage")
    assert plateformes["linux-x86_64-deb"]["signature"] == "SIG-DEB"
    assert "linux-x86_64-rpm" not in plateformes  # pas de signature, pas de mise à jour
    assert plateformes["windows-x86_64"]["url"] == (
        "https://github.com/x/y/releases/download/v0.2.0/Estran_0.2.0_x64-setup.exe"
    )

    sommes = dict(
        reversed(ligne.split("  ")) for ligne in (sortie / "SHA256SUMS").read_text().splitlines()
    )
    assert sommes["Estran_0.2.0_amd64.deb"] == hashlib.sha256(b"b").hexdigest()
    assert "latest.json" in sommes and "Estran-0.2.0-1.x86_64.rpm" in sommes


def test_collecter_sans_livrable(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        pub.collecter(tmp_path, "linux-x64", "0.1.0", tmp_path / "sortie")

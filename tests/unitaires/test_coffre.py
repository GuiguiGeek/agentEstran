"""Coffre des secrets (ET-SEC-01, ADR 0041)."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from estran.modules.coffre import (
    CoffreCompose,
    CoffreEnvironnement,
    CoffreFichier,
    CoffreTrousseau,
    coffre_par_defaut,
    definir_coffre,
    lire_secret,
)


class TrousseauMemoire:
    def __init__(self) -> None:
        self.valeurs: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.valeurs.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.valeurs[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.valeurs.pop((service, username), None)


def test_et_sec_01_ordre_environnement_trousseau_fichier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trousseau = TrousseauMemoire()
    fichier = CoffreFichier(tmp_path / "coffre.json")
    coffre = CoffreCompose([CoffreEnvironnement(), CoffreTrousseau(trousseau), fichier])
    coffre.ecrire("telegram_jeton", "du-trousseau")
    assert trousseau.valeurs == {("estran", "telegram_jeton"): "du-trousseau"}
    assert not (tmp_path / "coffre.json").exists()
    fichier.ecrire("autre", "du-fichier")
    assert coffre.lire("telegram_jeton") == "du-trousseau"
    assert coffre.lire("autre") == "du-fichier"
    monkeypatch.setenv("TELEGRAM_JETON", "de-l-environnement")
    assert coffre.lire("telegram_jeton") == "de-l-environnement"
    coffre.supprimer("autre")
    assert coffre.lire("autre") is None
    assert coffre.emplacement == "trousseau du système"


@pytest.mark.skipif(sys.platform == "win32", reason="droits POSIX")
def test_coffre_fichier_lisible_par_son_seul_proprietaire(tmp_path: Path) -> None:
    coffre = CoffreFichier(tmp_path / "coffre.json")
    coffre.ecrire("cle", "valeur")
    assert stat.S_IMODE((tmp_path / "coffre.json").stat().st_mode) == 0o600
    assert CoffreFichier(tmp_path / "coffre.json").lire("cle") == "valeur"


def test_repli_fichier_sans_trousseau(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COFFRE_ESTRAN", "fichier")
    coffre = coffre_par_defaut(tmp_path)
    assert coffre.emplacement == f"fichier {tmp_path / 'coffre.json'}"
    coffre.ecrire("x", "1")
    definir_coffre(coffre)
    try:
        assert lire_secret("x") == "1"
        assert lire_secret("") is None
    finally:
        definir_coffre(None)


def test_environnement_seul_refuse_l_ecriture() -> None:
    coffre = CoffreCompose([CoffreEnvironnement()])
    with pytest.raises(PermissionError):
        coffre.ecrire("x", "1")

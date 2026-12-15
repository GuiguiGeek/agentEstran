"""Tests unitaires de lire_yaml(), SourceYaml.ligne()/position() et valider() (issue 107)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from estran.core.yaml_source import lire_yaml, valider
from estran.interfaces.erreurs import ErreurConfiguration


class _ModeleX(BaseModel):
    x: int


def _ecrire(tmp_path: Path, nom: str, texte: str) -> Path:
    fichier = tmp_path / nom
    fichier.write_text(texte, encoding="utf-8")
    return fichier


def test_lire_yaml_sur_fichier_absent_leve_erreur_configuration(tmp_path: Path) -> None:
    with pytest.raises(ErreurConfiguration):
        lire_yaml(tmp_path / "absent.yaml")


def test_lire_yaml_sur_yaml_illisible_leve_erreur_configuration(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "casse.yaml", "a: [")
    with pytest.raises(ErreurConfiguration):
        lire_yaml(fichier)


def test_lire_yaml_sur_fichier_vide_renvoie_donnees_vide(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "vide.yaml", "")
    source = lire_yaml(fichier)
    assert source.donnees == {}


def test_lire_yaml_sur_liste_a_la_racine_leve_erreur_configuration(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "liste.yaml", "- 1\n- 2\n")
    with pytest.raises(ErreurConfiguration):
        lire_yaml(fichier)


def test_ligne_retrouve_la_ligne_des_valeurs_imbriquees(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "imbrique.yaml", "a: 1\nb:\n c: 2\n")
    source = lire_yaml(fichier)
    assert source.ligne(["b", "c"]) == 3
    assert source.ligne(["a"]) == 1


def test_ligne_traverse_les_listes_par_index(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "modeles.yaml", "modeles:\n - nom: x\n - nom: y\n")
    source = lire_yaml(fichier)
    assert source.ligne(["modeles", 1, "nom"]) == 3


def test_emplacement_inconnu_renvoie_la_ligne_du_parent_le_plus_proche(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "parent.yaml", "a:\n  b: 1\n")
    source = lire_yaml(fichier)
    assert source.ligne(["a", "inconnu"]) == source.ligne(["a"]) == 2


def test_position_renvoie_le_fichier_suivi_des_deux_points(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "pos.yaml", "a:\n  b: 1\n")
    source = lire_yaml(fichier)
    assert source.position(["a", "b"]) == f"{fichier}:2"


def test_valider_leve_une_erreur_mentionnant_le_fichier(tmp_path: Path) -> None:
    fichier = _ecrire(tmp_path, "mauvais.yaml", "x: abc")
    source = lire_yaml(fichier)
    with pytest.raises(ErreurConfiguration, match=fichier.name):
        valider(source, _ModeleX)

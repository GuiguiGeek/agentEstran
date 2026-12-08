"""ET-DON-01 : toutes les données sous un seul dossier racine."""

from pathlib import Path

import pytest

from estran.core.config import ConfigEstran
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, resoudre_racine


def test_et_don_01_racine_par_defaut_resolue_par_la_plateforme(tmp_path: Path) -> None:
    plateforme = PlateformeLocale(systeme="linux", env={"HOME": str(tmp_path)})
    assert resoudre_racine(ConfigEstran(), plateforme) == tmp_path / ".local/share/estran"


def test_et_don_01_racine_choisie_a_l_installation(tmp_path: Path) -> None:
    config = ConfigEstran(dossier_donnees=tmp_path / "ailleurs")
    assert resoudre_racine(config, PlateformeLocale()) == tmp_path / "ailleurs"


def test_et_don_01_tout_est_sous_la_racine(tmp_path: Path) -> None:
    d = DossierDonnees(tmp_path)
    for chemin in (d.commun_db, d.agent_db("a1"), d.objets, d.sauvegardes_avant_migration,
                   d.depot_etat(ConfigEstran())):  # fmt: skip
        assert chemin.is_relative_to(tmp_path)


@pytest.mark.parametrize("nom", ["", "../x", "Majuscule", "con", "a/b", "x" * 64])
def test_noms_d_agent_refuses(tmp_path: Path, nom: str) -> None:
    with pytest.raises(ErreurConfiguration):
        DossierDonnees(tmp_path).agent_db(nom)

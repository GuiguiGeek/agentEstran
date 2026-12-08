"""ET-CTR-01, ET-PLG-01 : l'adaptateur LiteLLM respecte le contrat FournisseurModele."""

from pathlib import Path

from estran.core.chargeur import charger, lister_modules
from estran.core.registre_modeles import charger_config_modeles
from estran.interfaces import CONTRATS, FournisseurModele
from estran.modules.modeles import FournisseurLiteLLM

CONFIG = Path(__file__).resolve().parents[2] / "config"


def test_fournisseur_litellm_respecte_son_contrat() -> None:
    config = charger_config_modeles(CONFIG / "modeles.yaml", CONFIG / "roles.yaml")
    for entree in config.registre.modeles:
        assert isinstance(FournisseurLiteLLM(entree), FournisseurModele)


def test_fournisseur_litellm_declare_par_point_d_entree() -> None:
    assert "modeles.litellm" in {m.nom for m in lister_modules()}
    assert charger("modeles.litellm", CONTRATS["FournisseurModele"]) is FournisseurLiteLLM

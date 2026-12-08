import json
from pathlib import Path

import pytest

from estran.core.config import charger_config, schema_json
from estran.interfaces import ErreurConfiguration

RACINE = Path(__file__).resolve().parents[2]
CONFIG_DEFAUT = RACINE / "config" / "estran.yaml"


def test_la_config_livree_est_valide() -> None:
    config = charger_config(CONFIG_DEFAUT, env={})
    assert config.api.hote == "127.0.0.1"
    assert config.langue == "fr"


def test_fichier_absent_donne_les_valeurs_par_defaut(tmp_path: Path) -> None:
    config = charger_config(tmp_path / "absent.yaml", env={})
    assert config.api.port == 8765


def test_surcharge_par_variable_d_environnement() -> None:
    config = charger_config(CONFIG_DEFAUT, env={"ESTRAN_API__PORT": "8800", "AUTRE": "x"})
    assert config.api.port == 8800


def test_cle_inconnue_signalee_avec_son_emplacement(tmp_path: Path) -> None:
    fichier = tmp_path / "estran.yaml"
    fichier.write_text("api:\n  prot: 80\n", encoding="utf-8")
    with pytest.raises(ErreurConfiguration, match=r"api\.prot"):
        charger_config(fichier, env={})


def test_le_schema_publie_est_a_jour() -> None:
    publie = json.loads((RACINE / "config" / "schemas" / "estran.schema.json").read_text("utf-8"))
    assert publie == schema_json(), (
        "Regénérer : uv run estran config schema > config/schemas/estran.schema.json"
    )

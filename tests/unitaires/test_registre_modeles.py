"""Registre de modèles et affectations (EF-MOD-03, EF-MOD-04, EF-MOD-06, EF-ROUT-04, ET-CFG-01)."""

import json
from pathlib import Path

import pytest
from donnees_modeles import MODELES, ROLES, ecrire

from estran.core.registre_modeles import (
    Prix,
    Role,
    charger_config_modeles,
    schema_registre,
    schema_roles,
)
from estran.interfaces import ErreurConfiguration
from estran.interfaces.types import Niveau

RACINE = Path(__file__).resolve().parents[2]
CONFIG = RACINE / "config"


def test_la_config_livree_est_valide() -> None:
    config = charger_config_modeles(CONFIG / "modeles.yaml", CONFIG / "roles.yaml")
    assert config.registre.noms()
    for niveau in Niveau:
        assert config.modeles_pour_niveau(niveau)
    for role in Role:
        assert config.modeles_pour_role(role)


def test_ef_plt_04_config_livree_sans_modele_execute_sur_la_machine() -> None:
    """La configuration par défaut (Raspberry Pi compris) n'utilise que des modèles en API ou
    le serveur de modèles du réseau, jamais un modèle lancé sur la machine elle-même."""
    config = charger_config_modeles(CONFIG / "modeles.yaml", CONFIG / "roles.yaml")
    for nom in config.registre.noms():
        modele = config.registre.obtenir(nom)
        if modele.point_acces:
            hote = modele.point_acces.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
            assert hote not in {"localhost", "127.0.0.1", "::1", "[::1]"}, nom


def test_mod03_ajouter_un_modele_sans_code(tmp_path: Path) -> None:
    config = charger_config_modeles(*ecrire(tmp_path))
    fort = config.registre.obtenir("fort")
    assert fort.fenetre == 1_000_000
    assert fort.a_la_capacite("thinking")
    assert fort.secret == "anthropic_cle"


def test_rout04_liste_ordonnee_avec_replis_sans_doublon(tmp_path: Path) -> None:
    config = charger_config_modeles(*ecrire(tmp_path))
    noms = [m.nom for m in config.modeles_pour_niveau(Niveau.STANDARD)]
    # fort, puis son repli local, puis le repli de local (secours), déjà en liste : une fois.
    assert noms == ["fort", "local", "secours"]


def test_mod04_roles_et_surcharges_par_agent(tmp_path: Path) -> None:
    config = charger_config_modeles(*ecrire(tmp_path))
    assert [m.nom for m in config.modeles_pour_role(Role.CURATEUR)] == ["local", "secours"]
    assert [m.nom for m in config.modeles_pour_role(Role.CURATEUR, "veilleur")] == ["secours"]
    assert config.modeles_pour_role(Role.VALIDATION, "veilleur")[0].nom == "fort"
    standard = config.modeles_pour_niveau(Niveau.STANDARD, "veilleur")
    assert [m.nom for m in standard] == ["secours"]


def test_mod04_un_role_manquant_est_signale(tmp_path: Path) -> None:
    roles = ROLES.replace("  resume_forum: secours\n", "")
    with pytest.raises(ErreurConfiguration, match=r"roles\.resume_forum"):
        charger_config_modeles(*ecrire(tmp_path, roles=roles))


def test_mod06_erreur_avec_fichier_ligne_et_correction(tmp_path: Path) -> None:
    modeles = MODELES.replace("fournisseur: google", "fournisseur: gogle")
    fm, fr = ecrire(tmp_path, modeles=modeles)
    with pytest.raises(ErreurConfiguration) as info:
        charger_config_modeles(fm, fr)
    message = str(info.value)
    assert f"{fm}:13" in message  # ligne de « fournisseur: gogle »
    assert "modeles.1.fournisseur" in message
    assert "compatible-openai" in message  # valeurs attendues


def test_mod06_reference_inconnue_dans_roles(tmp_path: Path) -> None:
    roles = ROLES.replace("expert: [fort]", "expert: [fort, inconnu]")
    fm, fr = ecrire(tmp_path, roles=roles)
    with pytest.raises(ErreurConfiguration) as info:
        charger_config_modeles(fm, fr)
    message = str(info.value)
    assert f"{fr}:4" in message and "niveaux.expert.1" in message and "inconnu" in message


@pytest.mark.parametrize(
    ("avant", "apres", "attendu"),
    [
        ("repli: secours", "repli: absent", "n'existe pas"),
        ("    tokenizer: api\n", "    tokenizer: api\n    repli: fort\n", "cycle de replis"),
        ("point_acces: http://gpu.local:11434/v1", "point_acces: null", "exige point_acces"),
        ("point_acces: http://gpu.local", "point_acces: gpu.local", "http://"),
        ("sortie_max: 8192", "sortie_max: 99999", "sortie_max"),
        ("nom: secours", "nom: local", "en double"),
        ("  - nom: fort", "  - nom: Fort Modèle", "nom"),
        ("secret: anthropic_cle", "secret: sk-ant-123", "secret"),
    ],
)
def test_mod06_incoherences_refusees(tmp_path: Path, avant: str, apres: str, attendu: str) -> None:
    assert avant in MODELES
    with pytest.raises(ErreurConfiguration, match=attendu):
        charger_config_modeles(*ecrire(tmp_path, modeles=MODELES.replace(avant, apres, 1)))


def test_fichier_absent_explique_quoi_faire(tmp_path: Path) -> None:
    with pytest.raises(ErreurConfiguration, match="introuvable"):
        charger_config_modeles(tmp_path / "absent.yaml", tmp_path / "roles.yaml")


def test_bud02_cout_avec_cache() -> None:
    prix = Prix(entree=4, sortie=20, cache_lu=0.2, cache_ecrit=5)
    assert prix.cout(1_000_000, 0) == pytest.approx(4)
    assert prix.cout(0, 0, tokens_cache_lu=1_000_000) == pytest.approx(0.2)
    assert prix.cout(1000, 500, 2000, 100) == pytest.approx((4000 + 10000 + 400 + 500) / 1e6)


def test_bud02_cache_sans_prix_compte_au_prix_d_entree() -> None:
    assert Prix(entree=3, sortie=15).cout(0, 0, 1_000_000, 1_000_000) == pytest.approx(6)


@pytest.mark.parametrize(
    ("fichier", "schema"),
    [("modeles.schema.json", schema_registre), ("roles.schema.json", schema_roles)],
)
def test_cfg01_schemas_publies_a_jour(fichier: str, schema: object) -> None:
    publie = json.loads((CONFIG / "schemas" / fichier).read_text("utf-8"))
    assert callable(schema)
    attendu = schema()
    assert publie == attendu, (
        f"Regénérer : uv run estran modeles schema {fichier.split('.')[0]} "
        f"> config/schemas/{fichier}"
    )

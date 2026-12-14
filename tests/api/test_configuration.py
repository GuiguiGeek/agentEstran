"""EF-GUI-03 : configuration modifiable par formulaires, validation en direct, aide (ADR 0049)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api import configuration as module_config
from estran.core.yaml_ecriture import ecrire_yaml_commente, relever_commentaires
from estran.persistance import DossierDonnees, initialiser

RACINE = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}


@pytest.fixture
def dossier_config(tmp_path: Path) -> Path:
    cible = tmp_path / "config"
    shutil.copytree(RACINE / "config", cible)
    return cible


@pytest.fixture
def client(tmp_path: Path, dossier_config: Path) -> TestClient:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    contexte = ContexteApi(dossier, dossier_config / "interface.yaml")
    return TestClient(creer_application(contexte), base_url=BASE)


@pytest.mark.parametrize(
    "fichier", sorted((RACINE / "config").glob("*.yaml")), ids=lambda p: p.name
)
def test_reecriture_sans_changement_garde_le_fichier(fichier: Path) -> None:
    texte = fichier.read_text(encoding="utf-8")
    donnees = yaml.safe_load(texte) or {}
    sortie = ecrire_yaml_commente(donnees, texte)
    assert yaml.safe_load(sortie) == donnees
    # Seules les listes en ligne coupées sur plusieurs lignes sont recousues.
    differences = set(sortie.splitlines()) ^ set(texte.splitlines())
    assert len(differences) <= 3, differences


def test_modification_garde_les_commentaires_des_autres_cles() -> None:
    texte = (
        "# En-tête\n\nversion_format: 1\n\n# Seuil d'alerte\nseuil: 0.8      # entre 0 et 1\n"
        "carte:\n  # coût d'une carte\n  cout: 2.0\nliste:\n  - nom: a   # premier\n    n: 1\n"
        "texte: |\n  # pas un commentaire\n  ligne\n"
    )
    donnees = yaml.safe_load(texte)
    donnees["seuil"] = 0.5
    donnees["carte"]["tokens"] = 1000
    donnees["liste"].append({"nom": "b", "n": 2})
    sortie = ecrire_yaml_commente(donnees, texte)
    assert yaml.safe_load(sortie) == donnees
    assert sortie.startswith("# En-tête\n\nversion_format: 1\n\n# Seuil d'alerte\n")
    assert "seuil: 0.5      # entre 0 et 1" in sortie
    assert "  # coût d'une carte\n  cout: 2.0\n  tokens: 1000\n" in sortie
    assert "  - nom: a   # premier\n" in sortie and "  - nom: b\n    n: 2\n" in sortie
    assert "texte: |\n  # pas un commentaire\n  ligne\n" in sortie
    aide = relever_commentaires(texte)
    assert aide.aide(("seuil",)) == "Seuil d'alerte entre 0 et 1"
    assert aide.aide(("carte", "cout")) == "coût d'une carte"


def test_ef_gui_03_tous_les_fichiers_de_l_exigence_ont_un_formulaire() -> None:
    # agents, registre de modèles, rôles, budgets, règles d'approbation, outils, sources,
    # canaux (estran.yaml), alertes.
    attendus = {"agents", "modeles", "roles", "budgets", "politique", "outils", "sources",
                "estran", "alertes"}  # fmt: skip
    assert attendus <= set(module_config.FICHIERS)


def test_ef_gui_03_schema_valeur_et_aide_contextuelle(client: TestClient) -> None:
    liste = client.get("/api/configuration").json()["fichiers"]
    assert {f["nom"] for f in liste} == set(module_config.FICHIERS)
    budgets = client.get("/api/configuration/budgets").json()
    assert budgets["schema"]["properties"]["seuil_alerte"]
    assert budgets["valeur"]["seuil_alerte"] == 0.8
    assert "carte" in budgets["aides"]["carte"].lower()
    assert budgets["erreurs"] == []
    # Aide tirée des commentaires « #: » du modèle quand le fichier n'en dit rien.
    proactif = client.get("/api/configuration/proactif").json()["schema"]["properties"]
    assert sum(1 for p in proactif.values() if p.get("description")) >= 5
    assert client.get("/api/configuration/inconnu").status_code == 404


def test_ef_gui_03_validation_en_direct_rattachee_au_champ(client: TestClient) -> None:
    valeur = client.get("/api/configuration/budgets").json()["valeur"]
    valeur["seuil_alerte"] = "beaucoup"
    valeur["cle_inconnue"] = 1
    erreurs = client.post(
        "/api/configuration/budgets/valider", json={"valeur": valeur}, headers=ECRITURE
    ).json()["erreurs"]
    par_chemin = {tuple(e["chemin"]): e["message"] for e in erreurs}
    assert par_chemin[("seuil_alerte",)] == "type incorrect ; attendu : un nombre"
    assert "clé inconnue" in par_chemin[("cle_inconnue",)]


def test_ef_gui_03_enregistrer_garde_commentaires_et_version_precedente(
    client: TestClient, dossier_config: Path
) -> None:
    valeur = client.get("/api/configuration/budgets").json()["valeur"]
    valeur["seuil_alerte"] = 0.9
    refus = client.put("/api/configuration/budgets", json={"valeur": {"seuil_alerte": 7}},
                       headers=ECRITURE)  # fmt: skip
    assert refus.status_code == 422 and refus.json()["erreurs"]
    reponse = client.put("/api/configuration/budgets", json={"valeur": valeur}, headers=ECRITURE)
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["redemarrage_requis"] is False
    texte = (dossier_config / "budgets.yaml").read_text(encoding="utf-8")
    assert "seuil_alerte: 0.9" in texte
    assert "# Plafond d'une carte" in texte
    precedents = list((dossier_config / ".precedent").glob("budgets-*.yaml"))
    assert len(precedents) == 1 and "seuil_alerte: 0.8" in precedents[0].read_text("utf-8")
    assert client.put("/api/configuration/budgets", json={"valeur": valeur}).status_code == 403


def test_ef_gui_03_estran_yaml_demande_un_redemarrage(client: TestClient) -> None:
    valeur = client.get("/api/configuration/estran").json()["valeur"]
    reponse = client.put("/api/configuration/estran", json={"valeur": valeur}, headers=ECRITURE)
    assert reponse.json()["redemarrage_requis"] is True


def test_routage_coherent_avec_les_roles(client: TestClient) -> None:
    valeur = client.get("/api/configuration/routage").json()["valeur"]
    valeur["niveau_par_defaut"] = "inexistant"
    erreurs = client.post(
        "/api/configuration/routage/valider", json={"valeur": valeur}, headers=ECRITURE
    ).json()["erreurs"]
    assert any("inexistant" in e["message"] for e in erreurs)


def test_fichier_absent_cree_avec_le_lien_vers_son_schema(
    client: TestClient, dossier_config: Path
) -> None:
    (dossier_config / "sources.yaml").unlink(missing_ok=True)
    assert client.get("/api/configuration/sources").json()["valeur"] == {}
    reponse = client.put("/api/configuration/sources", json={"valeur": {"sources": []}},
                         headers=ECRITURE)  # fmt: skip
    assert reponse.status_code == 200
    texte = (dossier_config / "sources.yaml").read_text(encoding="utf-8")
    assert texte.startswith("# yaml-language-server: $schema=./schemas/sources.schema.json\n")


def test_yaml_ecriture_filtre_yaml_language_dans_aide() -> None:
    texte = (
        "# yaml-language-server: $schema=./schemas/budgets.schema.json\n"
        "seuil_alerte: 0.8\n"
    )
    aide = relever_commentaires(texte)
    assert aide.aide(("seuil_alerte",)) == ""

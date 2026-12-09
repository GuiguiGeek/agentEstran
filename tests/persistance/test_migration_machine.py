"""Migration entre machines (EF-MIG-01 à 05, ADR 0042)."""

from __future__ import annotations

import json
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from estran.cli import main
from estran.modules.coffre import CoffreCompose, CoffreFichier, definir_coffre
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import (
    DepotGit,
    PointsSauvegarde,
    VerrouInstance,
    VerrouOccupe,
)
from estran.persistance.sauvegarde.chiffrement import Chiffreur
from estran.persistance.sauvegarde.distant import Distant, Synchronisation
from estran.persistance.sauvegarde.migration_machine import (
    ErreurMigration,
    MigrationMachine,
    est_chemin_absolu,
    exporter_archive,
    racine_et_proposition,
    reassocier,
    reassocier_texte_yaml,
    recuperer,
)
from estran.persistance.sauvegarde.verrou import IdentiteMachine

sys.path.insert(0, str(Path(__file__).parent))
from test_sauvegarde import AUTRE, MACHINE, peupler, session

from estran.persistance.schema.agent import Carte, Projet

CONFIG_WINDOWS = """\
version_format: 1
canaux:
  telegram:
    actif: true
    secret_jeton: telegram_jeton
"""

OUTILS_WINDOWS = """\
# Dossiers autorisés (commentaire conservé)
dossiers:
  - chemin: 'C:\\Users\\Guillaume\\Documents\\notes'   # notes personnelles
    nom: notes
  - chemin: "D:\\\\Partage\\\\photos"
    nom: photos
"""


@pytest.fixture
def ancienne(tmp_path: Path) -> PointsSauvegarde:
    """Une installation « Windows » : chemins Windows, un secret, un projet avec dossiers."""
    donnees = DossierDonnees(tmp_path / "ancienne" / "donnees")
    initialiser(donnees, ["alpha"])
    config = tmp_path / "ancienne" / "config"
    config.mkdir()
    (config / "estran.yaml").write_text(CONFIG_WINDOWS, encoding="utf-8")
    (config / "outils.yaml").write_text(OUTILS_WINDOWS, encoding="utf-8")
    peupler(donnees)
    with session(donnees) as s:
        s.add(Projet(nom="Site", dossiers_autorises=["C:\\Users\\Guillaume\\projets\\site"]))
        s.commit()
    machine = IdentiteMachine(MACHINE.id, "pc-windows", "windows")
    return PointsSauvegarde(
        donnees, donnees.racine / "etat-estran", dossier_config=config, machine=machine
    )


@pytest.fixture
def neuve(tmp_path: Path) -> tuple[PointsSauvegarde, CoffreCompose]:
    donnees = DossierDonnees(tmp_path / "pi" / "donnees")
    donnees.creer()
    config = tmp_path / "pi" / "config"
    config.mkdir(parents=True)
    coffre = CoffreCompose([CoffreFichier(donnees.racine / "coffre.json")])
    points = PointsSauvegarde(
        donnees, donnees.racine / "etat-estran", dossier_config=config, machine=AUTRE
    )
    return points, coffre


# --- chemins -----------------------------------------------------------------------------------


def test_chemins_absolus() -> None:
    assert est_chemin_absolu("C:\\Users\\moi")
    assert est_chemin_absolu("/home/pi/notes")
    assert est_chemin_absolu("\\\\nas\\partage\\x")
    assert not est_chemin_absolu("https://exemple.org/a")
    assert not est_chemin_absolu("notes")
    assert not est_chemin_absolu("~/notes")


def test_ef_mig_02_proposition_sous_le_dossier_personnel(tmp_path: Path) -> None:
    assert racine_et_proposition("C:\\Users\\G\\Documents\\x", tmp_path) == (
        "C:\\Users\\G",
        str(tmp_path),
    )
    assert racine_et_proposition("/Users/g/x", tmp_path) == ("/Users/g", str(tmp_path))
    assert racine_et_proposition("/home/pi/notes", tmp_path) == ("/home/pi", str(tmp_path))
    assert racine_et_proposition("D:\\Partage\\photos", tmp_path) == ("D:\\Partage", None)


def test_ef_mig_02_reassocier_windows_vers_pi_et_retour() -> None:
    vers_pi = {"C:\\Users\\G": "/home/pi"}
    assert reassocier("C:\\Users\\G\\Documents\\notes", vers_pi) == "/home/pi/Documents/notes"
    assert reassocier("c:\\users\\g", vers_pi) == "/home/pi"
    assert reassocier("C:\\Users\\Gaston\\x", vers_pi) == "C:\\Users\\Gaston\\x"
    vers_windows = {"/home/pi": "C:\\Users\\G"}
    assert reassocier("/home/pi/notes/a.md", vers_windows) == "C:\\Users\\G\\notes\\a.md"


def test_reassocier_un_yaml_garde_commentaires_et_guillemets() -> None:
    texte = reassocier_texte_yaml(
        OUTILS_WINDOWS, {"C:\\Users\\Guillaume": "/home/pi", "D:\\Partage": "/mnt/nas"}
    )
    assert "# Dossiers autorisés (commentaire conservé)" in texte
    assert "chemin: '/home/pi/Documents/notes'   # notes personnelles" in texte
    assert 'chemin: "/mnt/nas/photos"' in texte


# --- analyse et import -------------------------------------------------------------------------


def _vers_la_neuve(
    ancienne: PointsSauvegarde, neuve: PointsSauvegarde, tmp_path: Path, chiffreur: Chiffreur | None
) -> None:
    Synchronisation(
        ancienne.chemin_depot, Distant(str(tmp_path / "nas")), chiffreur=chiffreur
    ).pousser()
    recuperer(str(tmp_path / "nas"), neuve.chemin_depot, chiffreur=chiffreur)


def test_ef_mig_01_analyse_puis_import_complet(
    ancienne: PointsSauvegarde,
    neuve: tuple[PointsSauvegarde, CoffreCompose],
    tmp_path: Path,
) -> None:
    ancienne.creer("avant-demenagement")
    points, coffre = neuve
    chiffreur = Chiffreur.generer()
    _vers_la_neuve(ancienne, points, tmp_path, chiffreur)

    migration = MigrationMachine(points, coffre)
    analyse = migration.analyser(accueil=tmp_path / "accueil")
    assert analyse.point.endswith("avant-demenagement")
    assert analyse.machine_origine["nom"] == "pc-windows"
    assert analyse.agents == ("alpha",)
    assert analyse.format_compatible
    assert analyse.secrets_manquants == ["telegram_jeton"]
    anciens = {c.ancien: c for c in analyse.chemins}
    assert anciens["C:\\Users\\Guillaume"].proposition == str(tmp_path / "accueil")
    assert any("projet « Site »" in o for o in anciens["C:\\Users\\Guillaume"].occurrences)
    assert "D:\\Partage" in anciens and anciens["D:\\Partage"].proposition is None
    assert json.dumps(analyse.en_dict())  # sérialisable pour l'assistant

    rapport = migration.importer(
        reassociations={"C:\\Users\\Guillaume": "/home/pi", "D:\\Partage": "/mnt/nas"},
        secrets={"telegram_jeton": "123:abc"},
    )
    # EF-MIG-04 : contrôle d'intégrité par réexport, affiché par l'assistant.
    assert rapport.restauration.controles
    assert coffre.lire("telegram_jeton") == "123:abc"
    outils = (points.dossier_config / "outils.yaml").read_text(encoding="utf-8")  # type: ignore[operator]
    assert "/home/pi/Documents/notes" in outils and "/mnt/nas/photos" in outils
    assert rapport.fichiers_config_modifies == ("outils.yaml",)
    assert rapport.projets_modifies == 1
    with closing(sqlite3.connect(points.dossier.agent_db("alpha"))) as c:
        (dossiers,) = c.execute("SELECT dossiers_autorises FROM projet WHERE nom='Site'").fetchone()
    assert json.loads(dossiers) == ["/home/pi/projets/site"]
    with session(points.dossier) as s:
        assert [c.titre for c in s.query(Carte)] == ["Écrire la 1.7"]
    # Le point final enregistre l'état migré.
    assert rapport.point_final is not None
    assert "secret" not in "".join(rapport.remarques)


def test_ef_mig_05_verrous_d_une_autre_machine(
    ancienne: PointsSauvegarde,
    neuve: tuple[PointsSauvegarde, CoffreCompose],
    tmp_path: Path,
) -> None:
    VerrouInstance(ancienne.chemin_depot, "alpha", ancienne.machine).acquerir()
    ancienne.creer("agent-actif")
    points, coffre = neuve
    _vers_la_neuve(ancienne, points, tmp_path, None)
    migration = MigrationMachine(points, coffre)
    analyse = migration.analyser()
    assert [v.agent for v in analyse.verrous_actifs] == ["alpha"]
    with pytest.raises(ErreurMigration, match="encore actif"):
        migration.importer()

    # L'ancienne machine s'est arrêtée sans libérer son verrou : bail expiré.
    import shutil

    verrou = ancienne.chemin_depot / "agents" / "alpha" / "instance.lock"
    donnees = json.loads(verrou.read_text(encoding="utf-8"))
    donnees["echeance"] = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    verrou.write_text(json.dumps(donnees), encoding="utf-8")
    ancienne.creer("bail-expire")
    shutil.rmtree(points.chemin_depot)
    _vers_la_neuve(ancienne, points, tmp_path, None)
    with pytest.raises(ErreurMigration, match="Confirmez"):
        migration.importer()
    rapport = migration.importer(reprendre_verrous_perimes=True)
    assert rapport.verrous_repris == ("alpha",)
    assert VerrouInstance(points.chemin_depot, "alpha", AUTRE).a_moi()
    with pytest.raises(VerrouOccupe):
        VerrouInstance(points.chemin_depot, "alpha", ancienne.machine).acquerir()


def test_ef_mig_03_format_plus_recent_refuse(
    ancienne: PointsSauvegarde,
    neuve: tuple[PointsSauvegarde, CoffreCompose],
    tmp_path: Path,
) -> None:
    """Un point écrit par une version plus récente d'Estran n'est pas importé à moitié."""
    ancienne.creer("point")
    manifeste = ancienne.chemin_depot / "manifest.yaml"
    manifeste.write_text(
        manifeste.read_text(encoding="utf-8").replace("format: 1", "format: 99"), encoding="utf-8"
    )
    depot = DepotGit.ouvrir(ancienne.chemin_depot)
    try:
        commit = depot.committer(["manifest.yaml"], "Point d'une version future")
        depot.etiqueter("sauvegarde/29990101T000000Z-futur", "futur", commit)
    finally:
        depot.fermer()
    points, coffre = neuve
    _vers_la_neuve(ancienne, points, tmp_path, None)
    migration = MigrationMachine(points, coffre)
    analyse = migration.analyser()
    assert analyse.point.endswith("futur") and not analyse.format_compatible
    with pytest.raises(ErreurMigration, match="plus récente"):
        migration.importer()
    # Le point précédent, au format courant, reste importable.
    ancien_point = next(p for p in analyse.points_disponibles if p.endswith("-point"))
    assert migration.analyser(ancien_point).format_compatible


def test_ins_08_archive_d_export_puis_import(
    ancienne: PointsSauvegarde,
    neuve: tuple[PointsSauvegarde, CoffreCompose],
    tmp_path: Path,
) -> None:
    archive = exporter_archive(ancienne, tmp_path)
    assert archive.suffix == ".zip" and archive.parent == tmp_path
    with zipfile.ZipFile(archive) as zf:
        noms = zf.namelist()
    assert "etat-estran/manifest.yaml" in noms
    assert any(n.startswith("etat-estran/.git/lfs/objects/") for n in noms)
    assert not any("coffre" in n for n in noms)

    points, coffre = neuve
    bilan = recuperer(str(archive), points.chemin_depot)
    assert bilan.objets_lfs == 2
    rapport = MigrationMachine(points, coffre).importer(secrets={"telegram_jeton": "x"})
    assert rapport.analyse.point.endswith("export")


def test_cli_migration_de_bout_en_bout(
    ancienne: PointsSauvegarde,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("COFFRE_ESTRAN", "fichier")
    ancienne.creer("cli")
    racine_a = str(ancienne.dossier.racine)
    fichier_a = str(ancienne.dossier_config / "estran.yaml")  # type: ignore[operator]
    nas = str(tmp_path / "nas")
    assert main(["depot", "relier", nas, "--racine", racine_a, "--fichier", fichier_a]) == 0
    sortie = capsys.readouterr().out
    phrase = sortie.strip().splitlines()[-1].strip()
    assert main(["depot", "synchroniser", "--racine", racine_a, "--fichier", fichier_a]) == 0

    config_b = tmp_path / "b" / "config"
    config_b.mkdir(parents=True)
    (config_b / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    communs = [
        "--racine",
        str(tmp_path / "b" / "donnees"),
        "--fichier",
        str(config_b / "estran.yaml"),
    ]
    monkeypatch.setenv("PHRASE_RECUPERATION_ESTRAN", phrase)
    assert main(["migration", "cloner", nas, *communs]) == 0
    assert main(["migration", "analyser", "--json", *communs]) == 0
    sortie = capsys.readouterr().out
    analyse = json.loads(sortie[sortie.index("{") :])
    assert analyse["agents"] == ["alpha"] and analyse["secrets"][0]["nom"] == "telegram_jeton"
    code = main(["migration", "importer", "--oui", "--propositions", "--sans-index", *communs])
    assert code == 0
    assert "intégrité vérifiée" in capsys.readouterr().out
    assert (config_b / "outils.yaml").is_file()
    definir_coffre(None)

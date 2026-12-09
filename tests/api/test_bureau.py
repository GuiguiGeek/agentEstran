"""Services de l'application de bureau (EF-GUI-01, ET-PLT-02, EF-INS-07, EF-INS-08 ; ADR 0044).

- jeton ``bureau.jeton`` : seule clé des routes ``/api/bureau/*``, jamais une session ;
- résumé pour l'icône de la barre système (agents, approbations, alertes) ;
- point de sauvegarde avant mise à jour et arrêt propre ;
- ``estran bureau preparer`` et ``exporter`` ; point d'entrée du cœur gelé.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from estran.api import ContexteApi, creer_application
from estran.api.authentification import definir_mot_de_passe, gardien_pour
from estran.api.bureau import NOM_JETON, ecrire_jeton, jeton_valide
from estran.api.serveur import ServeurApi
from estran.cli import main
from estran.cli_bureau import config_par_defaut, exporter, preparer
from estran.core.config import ConfigApi
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import IdentiteMachine, PointsSauvegarde

BASE = "http://127.0.0.1:8765"
ECRITURE = {"X-Estran": "1"}
MACHINE = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")
DEPOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def contexte(tmp_path: Path, dossier: DossierDonnees) -> Iterator[ContexteApi]:
    config = tmp_path / "config"
    config.mkdir()
    (config / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    definir_mot_de_passe(dossier.racine, "marée-basse-2026!")
    arrets: list[bool] = []
    ctx = ContexteApi(
        dossier,
        tmp_path / "interface.yaml",
        points=lambda: PointsSauvegarde(
            dossier, tmp_path / "etat", dossier_config=config, machine=MACHINE
        ),
        acces=gardien_pour(ConfigApi(), dossier.racine),
        arreter=lambda: arrets.append(True),
    )
    ctx.arrets = arrets  # type: ignore[attr-defined]
    yield ctx
    ctx.fermer()


@pytest.fixture
def client(contexte: ContexteApi) -> TestClient:
    return TestClient(creer_application(contexte), base_url=BASE)


def jeton(contexte: ContexteApi) -> dict[str, str]:
    return {"X-Estran-Bureau": contexte.jeton_bureau}


def test_ef_gui_01_le_jeton_ouvre_le_resume_et_rien_d_autre(
    client: TestClient, contexte: ContexteApi
) -> None:
    assert client.get("/api/bureau/resume").status_code == 401
    assert client.get("/api/bureau/resume", headers={"X-Estran-Bureau": "faux"}).status_code == 401
    resume = client.get("/api/bureau/resume", headers=jeton(contexte))
    assert resume.status_code == 200, resume.text
    corps = resume.json()
    assert [a["nom"] for a in corps["agents"]] == ["principal"]
    assert corps["approbations_en_attente"] == 0
    assert corps["alertes_ouvertes"] == 0
    # Le jeton n'ouvre pas le reste de l'API, protégé par la session.
    assert client.get("/api/etat", headers=jeton(contexte)).status_code == 401


def test_ef_gui_01_le_resume_compte_approbations_et_alertes(
    client: TestClient, contexte: ContexteApi, dossier: DossierDonnees
) -> None:
    with sqlite3.connect(dossier.commun_db) as cnx:
        colonnes = [c[1] for c in cnx.execute("PRAGMA table_info(demande_approbation)")]
        valeurs = {c: "x" for c in colonnes}
        valeurs.update(parametres="{}", categories="[]", reponse=None, version_schema=1)
        valeurs.update(cout_estime=None, expiration=None, repondu_le=None, outil=None)
        valeurs.update(auteur=None, canal=None)
        for i, reponse in enumerate((None, None, "approuve")):
            valeurs.update(id=f"D{i}", reponse=reponse)
            marques = ", ".join("?" for _ in colonnes)
            cnx.execute(
                f"INSERT INTO demande_approbation ({', '.join(colonnes)}) VALUES ({marques})",
                [valeurs[c] for c in colonnes],
            )
    corps = client.get("/api/bureau/resume", headers=jeton(contexte)).json()
    assert corps["approbations_en_attente"] == 2


def test_ef_ins_07_point_de_sauvegarde_avant_mise_a_jour(
    client: TestClient, contexte: ContexteApi
) -> None:
    demande = {"version_actuelle": "0.1.0", "version_cible": "0.2.0"}
    sans_en_tete = client.post("/api/bureau/sauvegarde", json=demande, headers=jeton(contexte))
    assert sans_en_tete.status_code == 403
    reponse = client.post(
        "/api/bureau/sauvegarde", json=demande, headers={**ECRITURE, **jeton(contexte)}
    )
    assert reponse.status_code == 201, reponse.text
    assert reponse.json()["etiquette"].startswith("sauvegarde/")
    assert "0-1-0-vers-0-2-0" in reponse.json()["etiquette"]
    points = contexte.points().lister()  # type: ignore[misc]
    assert [p.type for p in points] == ["mise_a_jour"]


def test_arret_propre_demande_par_le_bureau(client: TestClient, contexte: ContexteApi) -> None:
    assert client.post("/api/bureau/arreter", headers=ECRITURE).status_code == 401
    assert client.post("/api/bureau/arreter", headers={**ECRITURE, **jeton(contexte)}).is_success
    assert contexte.arrets == [True]  # type: ignore[attr-defined]


def test_sans_superviseur_ni_points_les_routes_le_disent(dossier: DossierDonnees) -> None:
    ctx = ContexteApi(dossier, dossier.racine / "interface.yaml")
    client = TestClient(creer_application(ctx), base_url=BASE)
    entetes = {**ECRITURE, "X-Estran-Bureau": ctx.jeton_bureau}
    assert client.post("/api/bureau/arreter", headers=entetes).status_code == 503
    demande = {"version_actuelle": "1", "version_cible": "2"}
    assert client.post("/api/bureau/sauvegarde", json=demande, headers=entetes).status_code == 503
    ctx.fermer()


def test_jeton_ecrit_en_600_puis_retire(tmp_path: Path) -> None:
    ecrire_jeton(tmp_path, "abc")
    chemin = tmp_path / NOM_JETON
    assert chemin.read_text() == "abc"
    if os.name != "nt":
        assert chemin.stat().st_mode & 0o777 == 0o600
    ecrire_jeton(tmp_path, None)
    assert not chemin.exists()
    assert not jeton_valide(None, "abc")
    assert not jeton_valide("abc", None)
    assert jeton_valide("abc", "abc")


def test_le_serveur_publie_le_jeton_avec_l_adresse(tmp_path: Path, contexte: ContexteApi) -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    serveur = ServeurApi(
        creer_application(contexte),
        sock,
        fichier_adresse=tmp_path / "interface.json",
        jeton_bureau=contexte.jeton_bureau,
    )
    serveur._publier({"url": serveur.url, "pid": 1})
    assert (tmp_path / NOM_JETON).read_text() == contexte.jeton_bureau
    assert json.loads((tmp_path / "interface.json").read_text())["pid"] == 1
    serveur._publier(None)
    assert not (tmp_path / NOM_JETON).exists()
    sock.close()


def test_preparer_copie_la_config_sans_jamais_ecraser(tmp_path: Path) -> None:
    dossier = tmp_path / "Estran"
    (dossier / "config").mkdir(parents=True)
    (dossier / "config" / "budgets.yaml").write_text("# réglé à la main\n", encoding="utf-8")
    (dossier / "config" / "estran.yaml").write_text(
        f"version_format: 1\ndossier_donnees: {(tmp_path / 'ailleurs').as_posix()}\n",
        encoding="utf-8",
    )
    chemins = preparer(dossier, config_par_defaut())
    assert "budgets.yaml" not in chemins["copies"]
    assert "estran.yaml" not in chemins["copies"]
    assert "modeles.yaml" in chemins["copies"]
    assert (dossier / "config" / "budgets.yaml").read_text() == "# réglé à la main\n"
    assert chemins["racine"] == str(tmp_path / "ailleurs")
    assert chemins["jeton"].endswith(NOM_JETON)
    assert preparer(dossier, config_par_defaut())["copies"] == []


def test_preparer_en_ligne_de_commande(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bureau", "preparer", "--dossier", str(tmp_path)]) == 0
    sortie = json.loads(capsys.readouterr().out)
    assert Path(sortie["config"]) == tmp_path / "config"
    assert (tmp_path / "config" / "estran.yaml").is_file()


def test_ef_ins_08_exporter_avant_desinstallation(tmp_path: Path, dossier: DossierDonnees) -> None:
    (dossier.racine / "interface.json").write_text("{}", encoding="utf-8")
    ecrire_jeton(dossier.racine, "secret-du-processus")
    config = tmp_path / "config" / "estran.yaml"
    config.parent.mkdir()
    config.write_text(
        f"version_format: 1\ndossier_donnees: {dossier.racine.as_posix()}\n", encoding="utf-8"
    )
    archive = exporter(config, None, tmp_path / "export")
    assert archive.is_file()
    assert archive.parent == tmp_path / "export"
    noms = zipfile.ZipFile(archive).namelist() if archive.suffix == ".zip" else []
    assert noms, "archive vide"
    assert not any(n.endswith(NOM_JETON) or n.endswith("interface.json") for n in noms)


def test_exporter_sans_donnees_echoue_clairement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["bureau", "exporter", "--dossier", str(tmp_path / "x"), "--racine", str(tmp_path / "vide")]
    )
    assert code == 1
    assert "Aucune donnée" in capsys.readouterr().err


def _point_entree() -> object:
    chemin = DEPOT / "desktop" / "coeur" / "estran_coeur.py"
    spec = importlib.util.spec_from_file_location("estran_coeur", chemin)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_et_plt_01_le_coeur_gele_imite_l_interpreteur(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _point_entree()
    principal = module.principal  # type: ignore[attr-defined]
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    assert principal(["-I", "-c", "import sys; print('relais', sys.argv[1:])", "a"]) == 0
    assert "relais ['a']" in capsys.readouterr().out
    script = tmp_path / "s.py"
    script.write_text("import sys\nprint('script', sys.argv[1:])\n", encoding="utf-8")
    assert principal(["-I", str(script), "b"]) == 0
    assert "script ['b']" in capsys.readouterr().out
    with pytest.raises(SystemExit) as fin:
        principal(["-m", "estran", "--version"])
    assert fin.value.code == 0
    assert "estran" in capsys.readouterr().out

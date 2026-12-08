"""EF-PLT-03 : Estran démarre automatiquement avec la machine sur chaque plateforme.

Les plans (fichiers et commandes) sont calculés pour les quatre systèmes quel que soit le
système qui exécute les tests ; l'exécution des commandes est simulée par un faux exécuteur.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path

import pytest

from estran.cli import main
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme.demarrage import (
    ETIQUETTE_MACOS,
    PlanDemarrage,
    appliquer,
    planifier_installation,
    planifier_retrait,
    unite_systemd,
)

COMMANDE = ["/opt/estran/bin/python", "-m", "estran", "superviseur"]
NS_TACHE = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


class FauxExecuteur:
    """Enregistre les commandes ; échoue pour celles qui contiennent un mot de ``echecs``."""

    def __init__(self, echecs: Sequence[str] = ()) -> None:
        self.appels: list[tuple[str, ...]] = []
        self.echecs = set(echecs)

    def __call__(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.appels.append(tuple(arguments))
        code = 1 if self.echecs.intersection(arguments) else 0
        return subprocess.CompletedProcess(list(arguments), code, "", "refusé" if code else "")


def _env(tmp_path: Path, systeme: str) -> dict[str, str]:
    accueil = tmp_path / "accueil"
    if systeme == "windows":
        return {
            "USERPROFILE": str(accueil),
            "LOCALAPPDATA": str(accueil / "AppData" / "Local"),
            "USERNAME": "ana",
            "USERDOMAIN": "POSTE",
        }
    return {"HOME": str(accueil), "USER": "ana", "ESTRAN_UID": "501"}


def _plan(tmp_path: Path, systeme: str, mode: str = "utilisateur") -> PlanDemarrage:
    plateforme = PlateformeLocale(systeme=systeme, env=_env(tmp_path, systeme))
    return planifier_installation(
        systeme,
        COMMANDE,
        env=_env(tmp_path, systeme),
        dossier_donnees=plateforme.dossier_donnees(),
        mode=mode,  # type: ignore[arg-type]
    )


# --- Linux et Raspberry Pi : systemd ---------------------------------------------------------


@pytest.mark.parametrize("systeme", ["linux", "raspberrypi"])
def test_ef_plt_03_service_systemd_utilisateur(tmp_path: Path, systeme: str) -> None:
    plan = _plan(tmp_path, systeme)
    (unite,) = plan.fichiers
    assert unite.chemin == tmp_path / "accueil/.config/systemd/user/estran.service"
    texte = unite.texte()
    assert "ExecStart=/opt/estran/bin/python -m estran superviseur" in texte
    assert "Restart=on-failure" in texte
    assert "WantedBy=default.target" in texte
    assert "User=" not in texte
    commandes = [c.arguments for c in plan.commandes]
    assert ("systemctl", "--user", "enable", "estran.service") in commandes
    # La persistance de session permet de démarrer avec la machine, sans connexion.
    linger = next(c for c in plan.commandes if c.arguments[0] == "loginctl")
    assert linger.arguments == ("loginctl", "enable-linger", "ana") and linger.optionnelle


def test_xdg_config_home_respecte(tmp_path: Path) -> None:
    env = _env(tmp_path, "linux") | {"XDG_CONFIG_HOME": str(tmp_path / "conf")}
    plan = planifier_installation("linux", COMMANDE, env=env, dossier_donnees=tmp_path)
    assert plan.fichiers[0].chemin == tmp_path / "conf/systemd/user/estran.service"


@pytest.mark.parametrize("systeme", ["linux", "raspberrypi"])
def test_ef_plt_03_service_systemd_systeme(tmp_path: Path, systeme: str) -> None:
    env = _env(tmp_path, systeme) | {"SUDO_USER": "pi"}
    plan = planifier_installation(
        systeme, COMMANDE, env=env, dossier_donnees=tmp_path, mode="systeme"
    )
    (unite,) = plan.fichiers
    assert unite.chemin == Path("/etc/systemd/system/estran.service")
    texte = unite.texte()
    assert "User=pi" in texte
    assert "StateDirectory=estran" in texte
    assert "WorkingDirectory=/var/lib/estran" in texte
    assert "Environment=ESTRAN_DOSSIER_DONNEES=/var/lib/estran" in texte
    assert "WantedBy=multi-user.target" in texte
    assert all("--user" not in c.arguments for c in plan.commandes)


@pytest.mark.parametrize(
    ("argument", "attendu"),
    [("simple", "simple"), ("a b", '"a b"'), ("50%", "50%%"), ("$HOME", "$$HOME"),
     ('di"t', '"di\\"t"'), ("C:\\x", '"C:\\\\x"'), ("", '""')],
)  # fmt: skip
def test_echappement_execstart(argument: str, attendu: str) -> None:
    unite = unite_systemd(["/bin/x", argument], "/tmp", "utilisateur", "ana")
    assert f"ExecStart=/bin/x {attendu}\n" in unite


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd absent")
@pytest.mark.parametrize("mode", ["utilisateur", "systeme"])
def test_unite_acceptee_par_systemd(tmp_path: Path, mode: str) -> None:
    fichier = tmp_path / "estran.service"
    commande = [shutil.which("true") or "/bin/true", "a b", "50%", '"x"']
    unite = unite_systemd(commande, tmp_path, mode, "root")  # type: ignore[arg-type]
    fichier.write_text(unite, encoding="utf-8")
    resultat = subprocess.run(
        ["systemd-analyze", "verify", str(fichier)], capture_output=True, text=True, check=False
    )
    assert resultat.returncode == 0, resultat.stderr


# --- macOS : LaunchAgent ---------------------------------------------------------------------


def test_ef_plt_03_launchagent_macos(tmp_path: Path) -> None:
    plan = _plan(tmp_path, "macos")
    (plist,) = plan.fichiers
    assert plist.chemin == tmp_path / f"accueil/Library/LaunchAgents/{ETIQUETTE_MACOS}.plist"
    donnees = plistlib.loads(plist.contenu)
    assert donnees["Label"] == ETIQUETTE_MACOS
    assert donnees["ProgramArguments"] == COMMANDE
    assert donnees["RunAtLoad"] is True
    assert donnees["KeepAlive"] == {"SuccessfulExit": False}
    assert Path(donnees["WorkingDirectory"]).parts[-2:] == ("Application Support", "Estran")
    commandes = [c.arguments for c in plan.commandes]
    assert ("launchctl", "bootstrap", "gui/501", str(plist.chemin)) in commandes


# --- Windows : tâche planifiée ---------------------------------------------------------------


def test_ef_plt_03_tache_planifiee_windows(tmp_path: Path) -> None:
    commande = ["C:\\Program Files\\Estran\\pythonw.exe", "-m", "estran", "superviseur"]
    env = _env(tmp_path, "windows")
    plan = planifier_installation("windows", commande, env=env, dossier_donnees=tmp_path)
    (tache,) = plan.fichiers
    assert tache.contenu.startswith(b"\xff\xfe")  # UTF-16 avec BOM, exigé par schtasks
    racine = ET.fromstring(tache.texte().replace('encoding="UTF-16"', ""))
    assert racine.findtext("t:Triggers/t:LogonTrigger/t:UserId", namespaces=NS_TACHE) == (
        "POSTE\\ana"
    )
    exec_ = racine.find("t:Actions/t:Exec", NS_TACHE)
    assert exec_ is not None
    assert exec_.findtext("t:Command", namespaces=NS_TACHE) == commande[0]
    assert exec_.findtext("t:Arguments", namespaces=NS_TACHE) == "-m estran superviseur"
    assert racine.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=NS_TACHE) == "PT0S"
    assert racine.find("t:Settings/t:RestartOnFailure", NS_TACHE) is not None
    creation = plan.commandes[0].arguments
    assert creation[:4] == ("schtasks", "/Create", "/TN", "Estran")
    assert plan.repli is not None and plan.repli.commandes[0].arguments[:2] == ("reg", "add")


def test_windows_repli_sur_la_cle_run(tmp_path: Path) -> None:
    plan = _plan(tmp_path, "windows")
    executeur = FauxExecuteur(echecs=["/Create"])
    journal = appliquer(plan, executeur)
    assert any(a[:2] == ("reg", "add") for a in executeur.appels)
    assert any(ligne.startswith("repli") for ligne in journal)


# --- Exécution des plans ---------------------------------------------------------------------


@pytest.mark.parametrize("systeme", ["linux", "raspberrypi", "macos", "windows"])
def test_installation_puis_retrait(tmp_path: Path, systeme: str) -> None:
    executeur = FauxExecuteur()
    plateforme = PlateformeLocale(systeme=systeme, env=_env(tmp_path, systeme), executer=executeur)
    plateforme.installer_demarrage_auto(COMMANDE)
    fichier = plateforme.plan_installation_demarrage(COMMANDE).fichiers[0].chemin
    assert fichier.exists()
    assert plateforme.demarrage_auto_installe()

    plateforme.desinstaller_demarrage_auto()
    assert not fichier.exists()
    assert executeur.appels  # chaque étape passe par les outils du système


def test_reinstallation_idempotente(tmp_path: Path) -> None:
    plateforme = PlateformeLocale(
        systeme="linux", env=_env(tmp_path, "linux"), executer=FauxExecuteur()
    )
    plateforme.installer_demarrage_auto(COMMANDE)
    plateforme.installer_demarrage_auto([*COMMANDE, "--verbeux"])
    texte = plateforme.plan_installation_demarrage(COMMANDE).fichiers[0].chemin.read_text("utf-8")
    assert "--verbeux" in texte


def test_commande_facultative_en_echec_ignoree(tmp_path: Path) -> None:
    journal = appliquer(_plan(tmp_path, "linux"), FauxExecuteur(echecs=["loginctl"]))
    assert any(ligne.startswith("ignoré") and "loginctl" in ligne for ligne in journal)


def test_commande_obligatoire_en_echec(tmp_path: Path) -> None:
    with pytest.raises(ErreurPermanente, match="activer au démarrage"):
        appliquer(_plan(tmp_path, "linux"), FauxExecuteur(echecs=["enable"]))


def test_non_installe(tmp_path: Path) -> None:
    plateforme = PlateformeLocale(
        systeme="linux", env=_env(tmp_path, "linux"), executer=FauxExecuteur(echecs=["--user"])
    )
    assert plateforme.demarrage_auto_installe() is False


def test_retrait_sans_installation(tmp_path: Path) -> None:
    plan = planifier_retrait("macos", env=_env(tmp_path, "macos"), dossier_donnees=tmp_path)
    appliquer(plan, FauxExecuteur(echecs=["bootout"]))  # aucune erreur


@pytest.mark.parametrize("systeme", ["windows", "macos"])
def test_mode_systeme_refuse_hors_linux(tmp_path: Path, systeme: str) -> None:
    with pytest.raises(ErreurConfiguration, match="systeme"):
        planifier_installation(
            systeme, COMMANDE, env=_env(tmp_path, systeme), dossier_donnees=tmp_path, mode="systeme"
        )


def test_commande_vide_refusee(tmp_path: Path) -> None:
    with pytest.raises(ErreurConfiguration):
        planifier_installation("linux", [], env=_env(tmp_path, "linux"), dossier_donnees=tmp_path)


# --- Ligne de commande -----------------------------------------------------------------------


def test_cli_simulation(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["demarrage", "installer", "--simuler", "--", "/bin/estran", "superviseur"]) == 0
    sortie = capsys.readouterr().out
    assert "Simulation" in sortie and "superviseur" in sortie


def test_cli_simulation_retrait(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["demarrage", "desinstaller", "--simuler"]) == 0
    assert "Simulation" in capsys.readouterr().out


# --- Essai réel, réservé à la CI multiplateforme ---------------------------------------------


@pytest.mark.skipif(
    os.environ.get("ESTRAN_TEST_DEMARRAGE_REEL") != "1",
    reason="modifie le démarrage de la machine : ESTRAN_TEST_DEMARRAGE_REEL=1 pour l'activer",
)
def test_ef_plt_03_installation_reelle(tmp_path: Path) -> None:
    plateforme = PlateformeLocale()
    commande = [sys.executable, "-c", "import time; time.sleep(600)"]
    plateforme.installer_demarrage_auto(commande)
    try:
        assert plateforme.demarrage_auto_installe()
    finally:
        plateforme.desinstaller_demarrage_auto()
    assert not plateforme.demarrage_auto_installe()

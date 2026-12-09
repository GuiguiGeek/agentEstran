"""Bout en bout avec de vrais processus : ``estran superviseur`` et ses agents.

Lancement, détection d'un crash et relance, refus d'un second superviseur, arrêt propre.
Tourne sous Linux, macOS et Windows (workflow Multiplateforme).
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from estran.modules.superviseur import VerrouOccupe, VerrouSuperviseur, lire_etat
from estran.persistance import DossierDonnees, initialiser

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CONFIG = RACINE_DEPOT / "config"


def commande(racine: Path, *extra: str) -> list[str]:
    return [
        sys.executable, "-m", "estran", "superviseur", "--racine", str(racine),
        "--fichier", str(CONFIG / "estran.yaml"), "--modeles", str(CONFIG / "modeles.yaml"),
        "--roles", str(CONFIG / "roles.yaml"), *extra,
    ]  # fmt: skip


def environnement() -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONUTF8": "1",
        "ESTRAN_TELEMETRIE__ACTIF": "true",
        "ESTRAN_SUPERVISEUR__REDEMARRAGE_INITIAL_S": "0.2",
        "ESTRAN_SUPERVISEUR__INTERVALLE_BATTEMENT_S": "0.5",
        "ESTRAN_SUPERVISEUR__BATTEMENT_MAX_S": "5",
        "ESTRAN_API__PORT": "0",  # port libre : plusieurs tests peuvent tourner en même temps
    }


def attendre(condition: Callable[[], Any], delai: float = 60) -> Any:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        valeur = condition()
        if valeur:
            return valeur
        time.sleep(0.1)
    raise AssertionError("condition jamais atteinte")


def etat(racine: Path) -> dict[str, Any]:
    try:
        contenu = json.loads((racine / "superviseur.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return contenu if isinstance(contenu, dict) else {}


def agent(racine: Path) -> dict[str, Any]:
    return dict(etat(racine).get("agents", {}).get("alpha", {}))


@pytest.fixture
def superviseur(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[bytes], Path]]:
    racine = tmp_path / "donnees"
    initialiser(DossierDonnees(racine), ["alpha"])
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    processus = subprocess.Popen(
        commande(racine),
        cwd=RACINE_DEPOT,
        env=environnement(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **options,
    )
    yield processus, racine
    if processus.poll() is None:
        processus.kill()
        processus.wait(10)
    pid = agent(racine).get("pid")
    if pid:  # agent resté orphelin après un échec du test
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def arreter_proprement(processus: subprocess.Popen[bytes]) -> int:
    if sys.platform == "win32":
        processus.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        processus.send_signal(signal.SIGTERM)
    return processus.wait(60)


def test_superviseur_relance_un_agent_tue_puis_s_arrete_proprement(
    superviseur: tuple[subprocess.Popen[bytes], Path],
) -> None:
    processus, racine = superviseur
    attendre(lambda: agent(racine).get("etat") == "inactif")
    premier = agent(racine)["pid"]

    # Crash brutal de l'agent : détecté, puis relancé avec un nouveau processus.
    os.kill(premier, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
    attendre(lambda: agent(racine).get("redemarrages") == 1)
    attendre(lambda: agent(racine).get("etat") == "inactif" and agent(racine)["pid"] != premier)

    # Un second superviseur sur les mêmes données refuse de démarrer, sans erreur.
    doublon = subprocess.run(
        commande(racine), cwd=RACINE_DEPOT, env=environnement(), capture_output=True, timeout=60
    )
    assert doublon.returncode == 0
    assert "tourne déjà" in doublon.stderr.decode("utf-8")
    en_marche, publie = lire_etat(DossierDonnees(racine))
    assert en_marche and publie is not None

    assert arreter_proprement(processus) == 0
    final = etat(racine)
    assert final["arret"] is True
    assert final["agents"]["alpha"]["etat"] == "arrete"
    assert lire_etat(DossierDonnees(racine))[0] is False


# Garde le cookie de session entre les requêtes (authentification, ADR 0038).
_NAVIGATEUR = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())


def _http(url: str, corps: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    requete = urllib.request.Request(
        url,
        data=None if corps is None else json.dumps(corps).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Estran": "1"},
        method="GET" if corps is None else "POST",
    )
    try:
        with _NAVIGATEUR.open(requete, timeout=10) as reponse:
            return reponse.status, json.loads(reponse.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_interface_servie_par_le_superviseur_et_commandes_aux_agents(
    superviseur: tuple[subprocess.Popen[bytes], Path],
) -> None:
    """Étape 1.8 : le superviseur sert l'API et transmet suspension et reprise."""
    processus, racine = superviseur
    attendre(lambda: agent(racine).get("etat") == "inactif")
    adresse = racine / "interface.json"
    url = attendre(lambda: adresse.is_file() and json.loads(adresse.read_text("utf-8"))["url"])
    assert url.startswith("http://127.0.0.1:")

    # Authentification active par défaut : rien sans session, mot de passe créé au premier
    # lancement (EF-TDB-07).
    assert _http(url + "api/etat")[0] == 401
    assert _http(url + "api/session")[1]["configure"] is False
    statut, _ = _http(url + "api/session/configurer", {"mot_de_passe": "estran-bout-en-bout"})
    assert statut == 200
    assert (racine / "acces.json").is_file()

    statut, donnees = _http(url + "api/etat")
    assert statut == 200
    assert donnees["superviseur"]["en_marche"] is True
    assert donnees["commandes_disponibles"] is True

    statut, _ = _http(url + "api/agents/alpha/commandes", {"action": "suspendre"})
    assert statut == 202
    attendre(lambda: _http(url + "api/etat")[1]["agents"][0]["etat"] == "suspendu")
    _http(url + "api/agents/alpha/commandes", {"action": "reprendre"})
    attendre(lambda: _http(url + "api/etat")[1]["agents"][0]["etat"] == "inactif")

    assert arreter_proprement(processus) == 0
    assert not adresse.exists()


def test_verrou_un_seul_superviseur(tmp_path: Path) -> None:
    chemin = tmp_path / "superviseur.lock"
    with VerrouSuperviseur(chemin):
        if sys.platform != "win32":
            # Sous Linux et macOS, flock vaut pour chaque ouverture du fichier.
            with pytest.raises(VerrouOccupe):
                VerrouSuperviseur(chemin).acquerir()
        resultat = subprocess.run(
            [sys.executable, "-c", (
                "import sys; from pathlib import Path;"
                "from estran.modules.superviseur import VerrouSuperviseur, VerrouOccupe\n"
                "try:\n    VerrouSuperviseur(Path(sys.argv[1])).acquerir()\n"
                "except VerrouOccupe:\n    sys.exit(3)"
            ), str(chemin)],
            timeout=60,
        )  # fmt: skip
        assert resultat.returncode == 3
    # Libéré : un nouveau détenteur l'obtient.
    with VerrouSuperviseur(chemin):
        pass


def test_etat_d_un_superviseur_arrete(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from estran.cli import main

    assert main(["superviseur", "--racine", str(tmp_path / "vide"), "--etat"]) == 3
    assert "arrêté" in capsys.readouterr().out


def test_configuration_du_superviseur_incoherente_refusee() -> None:
    from pydantic import ValidationError

    from estran.core.config import ConfigSuperviseur

    with pytest.raises(ValidationError, match="deux fois"):
        ConfigSuperviseur(intervalle_battement_s=5, battement_max_s=8)
    with pytest.raises(ValidationError):
        ConfigSuperviseur(delai_arret_s=120)  # au-delà du délai d'arrêt du service

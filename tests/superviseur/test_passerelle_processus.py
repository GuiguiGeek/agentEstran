"""Processus de la passerelle et légèreté des agents (ADR 0052)."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from estran.core.config import ConfigSuperviseur
from estran.modules.modeles.passerelle import (
    NOM_FICHIER,
    VARIABLE_ADRESSE,
    VARIABLE_JETON,
    encoder,
    lire_adresse,
)
from estran.modules.superviseur.passerelle import GardienPasserelle


async def _ping(fichier: Path, jeton: str, delai_s: float = 60) -> dict[str, object]:
    limite = asyncio.get_running_loop().time() + delai_s
    while True:
        adresse = lire_adresse(fichier)
        if adresse is not None:
            try:
                lecteur, ecrivain = await asyncio.open_connection(*adresse)
            except OSError:
                pass
            else:
                ecrivain.write(encoder({"jeton": jeton, "op": "ping"}))
                await ecrivain.drain()
                reponse = json.loads(await lecteur.readline())
                ecrivain.close()
                return dict(reponse)
        assert asyncio.get_running_loop().time() < limite, "passerelle jamais prête"
        await asyncio.sleep(0.2)


def test_gardien_lance_relance_et_arrete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for nom in (VARIABLE_ADRESSE, VARIABLE_JETON):
        monkeypatch.delenv(nom, raising=False)
    gardien = GardienPasserelle(tmp_path, ConfigSuperviseur(redemarrage_initial_s=0.2))

    async def scenario() -> None:
        gardien.preparer()
        jeton = os.environ[VARIABLE_JETON]
        assert os.environ[VARIABLE_ADRESSE] == str((tmp_path / NOM_FICHIER).resolve())
        arret = asyncio.Event()
        tache = asyncio.create_task(gardien.executer(arret))
        premier = await _ping(tmp_path / NOM_FICHIER, jeton)
        assert premier["type"] == "pong"
        # Panne : la passerelle tuée est relancée, les agents retrouvent la nouvelle adresse.
        os.kill(int(str(premier["pid"])), 9)
        while gardien.redemarrages == 0:
            await asyncio.sleep(0.1)
        second = await _ping(tmp_path / NOM_FICHIER, jeton)
        assert second["pid"] != premier["pid"]
        arret.set()
        await asyncio.wait_for(tache, 20)

    asyncio.run(scenario())
    assert not (tmp_path / NOM_FICHIER).exists()
    assert VARIABLE_JETON not in os.environ and gardien.pid is None


def test_passerelle_refuse_de_demarrer_sans_jeton(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != VARIABLE_JETON}
    sortie = subprocess.run(
        [sys.executable, "-m", "estran.modules.modeles.passerelle", "--racine", str(tmp_path)],
        env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    assert sortie.returncode == 2 and VARIABLE_JETON in sortie.stderr


def test_processus_d_agent_sans_modules_lourds() -> None:
    """Un agent n'importe ni LiteLLM, ni l'API web, ni Alembic, ni dulwich (ADR 0052)."""
    code = (
        "import sys\n"
        "import estran.cli_processus, estran.core.config, estran.modules.coffre\n"
        "import estran.modules.plateforme, estran.persistance\n"
        "import estran.modules.superviseur.agent, estran.modules.superviseur.sous_agent\n"
        "lourds = ('litellm', 'openai', 'fastapi', 'uvicorn', 'alembic', 'dulwich')\n"
        "print([m for m in lourds if m in sys.modules])\n"
    )
    sortie = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=True
    )
    assert sortie.stdout.strip() == "[]"


def test_main_redirige_agent_vers_l_entree_legere() -> None:
    sortie = subprocess.run(
        [sys.executable, "-m", "estran", "agent", "--help"],
        capture_output=True, text=True, timeout=60, check=True,
    )  # fmt: skip
    assert "--racine" in sortie.stdout and "--proactif" in sortie.stdout

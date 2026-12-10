"""Verrous d'instance au lancement des agents (ET-SAV-05, EF-MIG-05) et envoi automatique du
dépôt d'état (EF-VER-07), tels que le superviseur les mène (ADR 0041, 0042)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.config import ConfigDepotEtat, FrequenceSynchro
from estran.modules.coffre import CoffreCompose, CoffreFichier
from estran.modules.rag.sources import Source, charger, inscrire, reconstruire
from estran.modules.superviseur.synchro import SynchronisationAutomatique
from estran.modules.superviseur.verrous_instance import (
    LanceurVerrouille,
    VerrouAilleurs,
    VerrousInstance,
)
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import PointsSauvegarde, VerrouInstance
from estran.persistance.sauvegarde.reglages_distant import ReglagesDistant
from estran.persistance.sauvegarde.verrou import IdentiteMachine

ICI = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")
AILLEURS = IdentiteMachine("01MACHINEAILLEURS000000000", "ailleurs", "windows")


class LanceurFactice:
    def __init__(self) -> None:
        self.lances: list[str] = []

    async def lancer(self, agent: str) -> Any:
        self.lances.append(agent)
        return object()


def test_ef_mig_05_un_agent_ne_demarre_pas_s_il_tourne_ailleurs(tmp_path: Path) -> None:
    depot = tmp_path / "etat"
    VerrouInstance(depot, "beta", AILLEURS).acquerir()
    verrous = VerrousInstance(depot, ICI)
    lanceur = LanceurFactice()
    verrouille = LanceurVerrouille(lanceur, verrous)

    asyncio.run(verrouille.lancer("alpha"))
    assert lanceur.lances == ["alpha"]
    assert VerrouInstance(depot, "alpha", ICI).a_moi()
    with pytest.raises(VerrouAilleurs, match="ailleurs"):
        asyncio.run(verrouille.lancer("beta"))
    assert lanceur.lances == ["alpha"]

    # Verrou périmé d'une autre machine : jamais repris sans confirmation.
    chemin = depot / "agents" / "beta" / "instance.lock"
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    donnees["echeance"] = (datetime.now(UTC) - timedelta(minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    chemin.write_text(json.dumps(donnees), encoding="utf-8")
    with pytest.raises(VerrouAilleurs, match="estran migration reprendre beta"):
        asyncio.run(verrouille.lancer("beta"))

    avant = VerrouInstance(depot, "alpha", ICI).lire()
    verrous.renouveler()
    apres = VerrouInstance(depot, "alpha", ICI).lire()
    assert avant is not None and apres is not None and apres.echeance >= avant.echeance
    verrous.liberer_tous()
    assert VerrouInstance(depot, "alpha", ICI).lire() is None


def test_ef_ver_07_envoi_automatique_selon_la_frequence(tmp_path: Path) -> None:
    donnees = DossierDonnees(tmp_path / "donnees")
    initialiser(donnees, ["alpha"])
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    depot = donnees.racine / "etat-estran"
    points = PointsSauvegarde(donnees, depot, dossier_config=config_dir, machine=ICI)
    coffre = CoffreCompose([CoffreFichier(donnees.racine / "coffre.json")])
    config = ConfigDepotEtat(chiffrement=False)
    synchro = SynchronisationAutomatique(donnees.racine, depot, config, coffre)

    assert synchro.traiter() is None  # aucun distant relié
    ReglagesDistant(
        str(tmp_path / "nas"), FrequenceSynchro.APRES_POINT, False, "j", "c"
    ).enregistrer(donnees.racine)
    assert synchro.traiter() is None  # aucun point encore
    points.creer("un")
    bilan = synchro.traiter()
    assert bilan is not None and bilan.references == 2
    assert synchro.traiter() is None  # rien de neuf
    points.creer("deux", complet=True)
    assert synchro.traiter() is not None

    ReglagesDistant(str(tmp_path / "nas"), FrequenceSynchro.MANUELLE, False, "j", "c").enregistrer(
        donnees.racine
    )
    points.creer("trois", complet=True)
    assert synchro.traiter() is None

    # Clé absente alors que le chiffrement est demandé : échec signalé, jamais bloquant.
    ReglagesDistant(
        str(tmp_path / "nas"), FrequenceSynchro.APRES_POINT, True, "j", "c"
    ).enregistrer(donnees.racine)
    assert synchro.traiter() is None and synchro.echecs == 1


def test_sources_rag_inscrites_pour_la_reconstruction(tmp_path: Path) -> None:
    """EF-MOD-09 : l'index RAG voyage sous forme de sources déclarées, puis se reconstruit."""
    inscrire(tmp_path, Source(agent="alpha", nom="notes", type="dossier", cible="/home/pi/notes"))
    inscrire(tmp_path, Source(agent="alpha", nom="notes", type="dossier", cible="/mnt/notes"))
    inscrire(tmp_path, Source(agent="alpha", nom="site", type="web", cible=["https://a.org"]))
    sources = charger(tmp_path).sources
    assert [(s.nom, s.cible) for s in sources] == [
        ("notes", "/mnt/notes"),
        ("site", ["https://a.org"]),
    ]
    assert (tmp_path / "sources.yaml").read_text(encoding="utf-8").startswith("# Sources RAG")
    # Sans modèle d'embedding, la reconstruction dit quoi faire au lieu d'échouer.
    bilan = asyncio.run(reconstruire(tmp_path / "donnees", tmp_path, ["alpha"]))
    assert bilan.erreurs and "estran rag modele telecharger" in bilan.erreurs[0]

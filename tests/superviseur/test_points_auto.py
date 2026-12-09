"""Points de sauvegarde automatiques du superviseur (EF-SAV-02, EF-MOD-08, ET-CFG-03).

Écart trouvé par la recette du lot 1 (étape 1.10) : aucun point n'était créé en marche.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from estran.core.config import ConfigSauvegardes
from estran.interfaces.types import Evenement, StatutEvenement
from estran.modules.superviseur.points_auto import Demande, PointsAutomatiques
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import IdentiteMachine, PointsSauvegarde

MACHINE = IdentiteMachine("01MACHINEICI0000000000000A", "ici", "linux")


class Horloge:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def evenement(
    nom: str, statut: StatutEvenement = StatutEvenement.OK, **attributs: Any
) -> Evenement:
    instant = datetime.now(UTC)
    return Evenement(module=nom.split(".")[0], nom=nom, debut=instant, fin=instant,
                     attributs=attributs, statut=statut)  # fmt: skip


@pytest.fixture
def points(tmp_path: Path) -> PointsSauvegarde:
    donnees = DossierDonnees(tmp_path / "donnees")
    initialiser(donnees, ["alpha"])
    config = tmp_path / "config"
    config.mkdir()
    (config / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    return PointsSauvegarde(donnees, tmp_path / "etat-estran", dossier_config=config,
                            machine=MACHINE)  # fmt: skip


def auto(points: PointsSauvegarde, **config: Any) -> tuple[PointsAutomatiques, Horloge]:
    horloge = Horloge()
    return PointsAutomatiques(lambda: points, ConfigSauvegardes(**config), horloge=horloge), horloge


def test_ef_sav_02_point_a_la_fin_de_chaque_carte(points: PointsSauvegarde) -> None:
    pa, _ = auto(points)
    pa.recevoir(evenement("boucle.recu", statut_boucle="terminee", agent="alpha", carte="C1"))
    resultat = asyncio.run(pa.traiter())
    assert resultat is not None
    (info,) = points.lister()
    assert (info.type, info.declencheur, info.agent, info.carte) == (
        "auto", "fin_de_carte", "alpha", "C1",
    )  # fmt: skip


def test_une_boucle_suspendue_ne_fait_pas_de_point(points: PointsSauvegarde) -> None:
    pa, _ = auto(points)
    pa.recevoir(evenement("boucle.recu", statut_boucle="suspendue", agent="alpha", carte="C1"))
    pa.recevoir(evenement("boucle.tour"))
    assert asyncio.run(pa.traiter()) is None
    assert points.lister() == []


def test_et_cfg_03_configuration_rechargee_historisee(points: PointsSauvegarde) -> None:
    pa, _ = auto(points)
    pa.recevoir(evenement("superviseur.config", StatutEvenement.ERREUR, erreur="ligne 3"))
    assert asyncio.run(pa.traiter()) is None  # configuration refusée : rien à historiser
    pa.recevoir(evenement("superviseur.config"))
    assert asyncio.run(pa.traiter()) is not None
    assert [p.declencheur for p in points.lister()] == ["configuration"]


def test_ef_sav_02_point_periodique_quand_l_intervalle_est_ecoule(
    points: PointsSauvegarde,
) -> None:
    pa, horloge = auto(points, intervalle_minutes=60)
    assert asyncio.run(pa.traiter()) is None
    horloge.t += 59 * 60
    assert asyncio.run(pa.traiter()) is None
    horloge.t += 61
    assert asyncio.run(pa.traiter()) is not None
    # Un point de fin de carte remet le compteur à zéro.
    pa.demander(Demande("fin de carte", "fin_de_carte", "alpha", "C2"))
    horloge.t += 30 * 60
    asyncio.run(pa.traiter())
    horloge.t += 40 * 60
    assert asyncio.run(pa.traiter()) is None
    assert sorted(p.declencheur for p in points.lister()) == ["fin_de_carte", "periodique"]


def test_demandes_regroupees(points: PointsSauvegarde) -> None:
    pa, _ = auto(points)
    for i in range(5):
        pa.recevoir(evenement("boucle.recu", statut_boucle="terminee", agent="alpha",
                              carte=f"C{i}"))  # fmt: skip
    asyncio.run(pa.traiter())
    assert [p.carte for p in points.lister()] == ["C4"]


def test_desactives(points: PointsSauvegarde) -> None:
    pa, horloge = auto(points, automatiques=False)
    pa.recevoir(evenement("boucle.recu", statut_boucle="terminee", agent="alpha", carte="C1"))
    horloge.t += 10 * 86400
    assert asyncio.run(pa.traiter()) is None
    assert points.lister() == []


def test_un_echec_ne_casse_pas_le_superviseur(tmp_path: Path) -> None:
    def en_panne() -> PointsSauvegarde:
        raise OSError("disque plein")

    pa = PointsAutomatiques(en_panne, ConfigSauvegardes())
    pa.demander(Demande("fin de carte", "fin_de_carte"))
    assert asyncio.run(pa.traiter()) is None
    assert pa.echecs == 1


def test_executer_traite_les_demandes_jusqu_a_l_arret(points: PointsSauvegarde) -> None:
    pa = PointsAutomatiques(lambda: points, ConfigSauvegardes())

    async def scenario() -> None:
        arret = asyncio.Event()
        tache = asyncio.create_task(pa.executer(arret))
        await asyncio.sleep(0.05)
        pa.recevoir(evenement("boucle.recu", statut_boucle="echouee", agent="alpha", carte="C9"))
        for _ in range(200):
            if pa.crees:
                break
            await asyncio.sleep(0.05)
        arret.set()
        await asyncio.wait_for(tache, timeout=10)

    asyncio.run(scenario())
    assert [p.carte for p in points.lister()] == ["C9"]

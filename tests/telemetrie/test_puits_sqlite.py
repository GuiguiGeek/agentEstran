"""ET-OBS-02 et 03 : file bornée non bloquante, écriture par lots, agrégats et rétention."""

import asyncio
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core import evenements as ev
from estran.core.chargeur import verifier_compatibilite
from estran.core.config import ConfigTelemetrie
from estran.core.evenements import (
    BusEvenements,
    attributs_appel_modele,
    contexte,
    span,
)
from estran.interfaces import CONTRATS, PuitsEvenements
from estran.interfaces.types import Evenement, StatutEvenement
from estran.modules.telemetrie import PuitsMemoire, PuitsSQLite
from estran.modules.telemetrie.sqlite import NOM_ECARTES

INSTANT = datetime(2026, 12, 8, 20, 30, 15, tzinfo=UTC)


def _evenement(nom: str = "boucle.tour", **champs: Any) -> Evenement:
    valeurs: dict[str, Any] = {
        "module": nom.split(".")[0],
        "nom": nom,
        "debut": INSTANT,
        "fin": INSTANT + timedelta(milliseconds=40),
        "id_parent": "0" * 16,
    }
    valeurs.update(champs)
    return Evenement(**valeurs)


def _requete(chemin: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(chemin)) as c:
        return c.execute(sql).fetchall()


@pytest.fixture
def chemin(tmp_path: Path) -> Path:
    return tmp_path / "telemetrie.db"


@pytest.fixture
def puits(chemin: Path) -> Iterator[PuitsSQLite]:
    p = PuitsSQLite(chemin, demarrer=False, horloge=lambda: INSTANT)
    yield p
    p.fermer()


@pytest.mark.parametrize("classe", [PuitsSQLite, PuitsMemoire])
def test_conformite_au_contrat(classe: type[Any]) -> None:
    verifier_compatibilite(CONTRATS["PuitsEvenements"], classe)


def test_conformite_protocole(puits: PuitsSQLite) -> None:
    assert isinstance(puits, PuitsEvenements)
    assert isinstance(PuitsMemoire(), PuitsEvenements)


def test_ecriture_par_lots_avec_colonnes_de_contexte(chemin: Path) -> None:
    puits = PuitsSQLite(chemin, ConfigTelemetrie(taille_lot=2), demarrer=False)
    for i in range(5):
        puits.recevoir(_evenement(attributs={"agent": "principal", "carte": f"c{i}", "x": i}))
    assert _requete(chemin, "SELECT count(*) FROM span") == [(0,)]
    assert puits.vider_maintenant() == 5
    puits.fermer()
    lignes = _requete(chemin, "SELECT agent, carte, statut, duree_ms, attributs FROM span")
    assert len(lignes) == 5
    agent, carte, statut, duree, attributs = lignes[0]
    assert (agent, statut, duree) == ("principal", "ok", 40.0)
    assert json.loads(attributs)["carte"] == carte
    assert puits.statistiques.ecrits == 5


def test_agregats_par_minute_et_par_jour_cumules_entre_lots(
    puits: PuitsSQLite, chemin: Path
) -> None:
    appel = attributs_appel_modele(
        modele="m", tokens_entree=100, tokens_sortie=20, tokens_cache=50, cout=0.5
    )
    puits.recevoir(_evenement("modeles.appel", attributs={"agent": "a", **appel}))
    puits.vider_maintenant()
    puits.recevoir(
        _evenement(
            "modeles.appel",
            fin=INSTANT + timedelta(milliseconds=100),
            attributs={"agent": "a", **appel},
        )
    )
    apres = INSTANT + timedelta(minutes=1)
    puits.recevoir(_evenement("modeles.appel", debut=apres, fin=apres + timedelta(milliseconds=40)))
    puits.vider_maintenant()

    lignes = _requete(
        chemin,
        "SELECT periode, debut, agent, nombre, duree_totale_ms, duree_max_ms, tokens_entree,"
        " tokens_sortie, tokens_cache, cout FROM metrique ORDER BY periode, debut, agent",
    )
    assert lignes == [
        ("jour", "2026-12-08T00:00:00.000000Z", "", 1, 40.0, 40.0, 0, 0, 0, 0.0),
        ("jour", "2026-12-08T00:00:00.000000Z", "a", 2, 140.0, 100.0, 200, 40, 100, 1.0),
        ("minute", "2026-12-08T20:30:00.000000Z", "a", 2, 140.0, 100.0, 200, 40, 100, 1.0),
        ("minute", "2026-12-08T20:31:00.000000Z", "", 1, 40.0, 40.0, 0, 0, 0, 0.0),
    ]


def test_ef_mon_03_file_pleine_jamais_bloquante(chemin: Path) -> None:
    config = ConfigTelemetrie(taille_file=100, seuil_echantillonnage=1.0)
    puits = PuitsSQLite(chemin, config, demarrer=False, horloge=lambda: INSTANT)
    debut = time.perf_counter()
    racine = _evenement(id_parent=None)  # une racine n'est jamais échantillonnée
    for _ in range(10_000):
        puits.recevoir(racine)
    duree = time.perf_counter() - debut
    stats = puits.statistiques
    assert stats.en_file == 100
    assert stats.ecartes_file_pleine == 9_900
    # 10 000 dépôts bien sous la seconde, même sur un petit Raspberry Pi.
    assert duree < 2.0
    puits.fermer()
    ecartes = _requete(
        chemin, f"SELECT periode, nombre FROM metrique WHERE nom = '{NOM_ECARTES}' ORDER BY 1"
    )
    assert ecartes == [("jour", 9_900), ("minute", 9_900)]


def test_echantillonnage_au_dela_du_seuil_garde_erreurs_et_racines(chemin: Path) -> None:
    config = ConfigTelemetrie(taille_file=100, seuil_echantillonnage=0.5, taux_echantillonnage=5)
    puits = PuitsSQLite(chemin, config, demarrer=False)
    for _ in range(50):
        puits.recevoir(_evenement())
    for _ in range(25):
        puits.recevoir(_evenement())  # ordinaires : 1 sur 5 gardé
    for _ in range(5):
        puits.recevoir(_evenement(statut=StatutEvenement.ERREUR))
    for _ in range(5):
        puits.recevoir(_evenement(id_parent=None))
    stats = puits.statistiques
    assert stats.ecartes_echantillonnage == 20
    assert stats.en_file == 50 + 5 + 10
    puits.fermer()


def test_purge_selon_la_retention(puits: PuitsSQLite, chemin: Path) -> None:
    for jours in (0, 31, 400):
        puits.recevoir(_evenement(debut=INSTANT - timedelta(days=jours), fin=None))
    puits.vider_maintenant()
    resultat = puits.purger()
    assert (resultat.spans, resultat.metriques_minute, resultat.metriques_jour) == (2, 2, 1)
    assert _requete(chemin, "SELECT count(*) FROM span") == [(1,)]
    assert _requete(chemin, "SELECT periode, count(*) FROM metrique GROUP BY 1 ORDER BY 1") == [
        ("jour", 2),
        ("minute", 1),
    ]


def test_ef_mon_04_retention_parametrable(chemin: Path) -> None:
    """EF-MON-04 : 30 jours détaillés et 1 an agrégé par défaut, paramétrables."""
    defaut = ConfigTelemetrie()
    assert (defaut.retention_spans_jours, defaut.retention_jours_jours) == (30, 365)
    config = ConfigTelemetrie(retention_spans_jours=3, retention_minutes_jours=3,
                              retention_jours_jours=10)  # fmt: skip
    puits = PuitsSQLite(chemin, config, demarrer=False, horloge=lambda: INSTANT)
    for jours in (0, 5, 20):
        puits.recevoir(_evenement(debut=INSTANT - timedelta(days=jours), fin=None))
    puits.vider_maintenant()
    resultat = puits.purger()
    assert (resultat.spans, resultat.metriques_jour) == (2, 1)
    assert _requete(chemin, "SELECT count(*) FROM span") == [(1,)]
    puits.fermer()


def test_un_span_reemis_n_est_pas_double(puits: PuitsSQLite, chemin: Path) -> None:
    e = _evenement()
    puits.recevoir(e)
    puits.recevoir(e)
    puits.vider_maintenant()
    assert _requete(chemin, "SELECT count(*) FROM span") == [(1,)]


def test_echec_d_ecriture_compte_sans_lever(puits: PuitsSQLite, chemin: Path) -> None:
    with closing(sqlite3.connect(chemin)) as c:
        c.execute("DROP TABLE span")
        c.commit()
    puits.recevoir(_evenement())
    puits.vider_maintenant()
    assert puits.statistiques.lots_en_echec == 1


def test_bout_en_bout_fil_d_ecriture_et_vider(chemin: Path) -> None:
    puits = PuitsSQLite(chemin, ConfigTelemetrie(intervalle_vidage_s=0.05))
    bus = BusEvenements()
    bus.brancher(puits)
    ancien = ev.definir_bus(bus)
    try:
        with (
            contexte(agent="principal", projet="p"),
            span("boucle.executer"),
            span("boucle.tour", tour=1),
        ):
            pass
        # Le fil d'écriture vide de lui-même…
        limite = time.monotonic() + 5
        while puits.statistiques.ecrits < 2 and time.monotonic() < limite:
            time.sleep(0.02)
        assert puits.statistiques.ecrits == 2
        # … et ``vider`` force l'écriture de ce qui reste.
        with span("boucle.executer"):
            pass
        asyncio.run(bus.vider())
        assert puits.statistiques.ecrits == 3
    finally:
        ev.definir_bus(ancien)
        puits.fermer()
    lignes = _requete(chemin, "SELECT nom, agent, projet, tour FROM span ORDER BY debut, nom")
    assert ("boucle.tour", "principal", "p", "1") in lignes

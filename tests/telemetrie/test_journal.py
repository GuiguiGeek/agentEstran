"""Journaux de débogage (ADR 0054) : niveaux, contexte, base, fichiers, surcharges à chaud."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.config import ConfigJournal, ErreurConfiguration, charger_config
from estran.core.evenements import BusEvenements, bus, contexte, definir_bus, span
from estran.core.masquage import Masqueur
from estran.modules.telemetrie.journal import (
    TRACE,
    Journalisation,
    configurer_journalisation,
    ecrire_surcharge,
    lire_surcharges,
    niveau_numerique,
    niveaux_effectifs,
    nom_fichier_processus,
    retirer_surcharge,
)
from estran.persistance import DossierDonnees, initialiser

SECRET = "sk-ant-api03-ceci-est-un-faux-secret-pour-les-tests"


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [])
    return d


@pytest.fixture
def journalisation(dossier: DossierDonnees) -> Iterator[Journalisation]:
    ancien = definir_bus(BusEvenements(Masqueur([SECRET])))
    racine = logging.getLogger()
    niveau_avant = racine.level
    j = configurer_journalisation(
        dossier.racine, ConfigJournal(niveau="DEBUG"), "agent:essai", agent="essai",
        console=False, surveiller=False,
    )  # fmt: skip
    yield j
    j.fermer()
    racine.setLevel(niveau_avant)
    definir_bus(ancien)


def _lignes(chemin: Path, sql: str = "SELECT * FROM journal ORDER BY id") -> list[dict[str, Any]]:
    with closing(sqlite3.connect(chemin)) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql).fetchall()]


def test_niveaux_et_alias() -> None:
    assert niveau_numerique("warn") == logging.WARNING
    assert niveau_numerique("TRACE") == TRACE == 5
    assert niveau_numerique("fatal") == logging.CRITICAL
    assert niveau_numerique(20) == 20
    with pytest.raises(ValueError, match="Niveau inconnu"):
        niveau_numerique("BAVARD")
    config = ConfigJournal.model_validate({"niveau": "warn", "niveaux": {"estran.api": "debug"}})
    assert config.niveau.value == "WARNING"
    assert config.niveaux["estran.api"].value == "DEBUG"


def test_section_journal_dans_estran_yaml(tmp_path: Path) -> None:
    fichier = tmp_path / "estran.yaml"
    fichier.write_text("journal:\n  niveau: WARN\n  niveaux: {estran.boucle: TRACE}\n")
    config = charger_config(fichier, env={})
    assert config.journal.niveau.value == "WARNING"
    fichier.write_text("journal:\n  niveau: BAVARD\n")
    with pytest.raises(ErreurConfiguration):
        charger_config(fichier, env={})


def test_nom_de_fichier_par_processus() -> None:
    assert nom_fichier_processus("agent:principal") == "agent-principal.log"
    assert nom_fichier_processus("../../x") == "x.log"


def test_entree_en_base_avec_contexte_et_trace(
    dossier: DossierDonnees, journalisation: Journalisation
) -> None:
    journal = logging.getLogger("estran.boucle")
    with contexte(agent="essai", projet="p1", carte="c1"), span("boucle.tour") as s:
        journal.warning("Outil en échec : %s", "lire_fichier", extra={"outil": "lire_fichier"})
    assert journalisation.base is not None
    journalisation.base.vider()
    (ligne,) = _lignes(dossier.telemetrie_db)
    assert ligne["nom_niveau"] == "WARNING"
    assert ligne["composant"] == "estran.boucle"
    assert ligne["processus"] == "agent:essai"
    assert (ligne["agent"], ligne["projet"], ligne["carte"]) == ("essai", "p1", "c1")
    assert (ligne["id_trace"], ligne["id_span"]) == (s.id_trace, s.id_span)
    assert ligne["message"] == "Outil en échec : lire_fichier"
    assert json.loads(ligne["attributs"]) == {"outil": "lire_fichier"}
    assert ligne["source"].startswith("test_journal.py:")


def test_exception_et_secret_masques(
    dossier: DossierDonnees, journalisation: Journalisation
) -> None:
    try:
        raise RuntimeError(f"clé refusée {SECRET}")
    except RuntimeError:
        logging.getLogger("estran.modeles").exception("Appel impossible avec %s", SECRET)
    assert journalisation.base is not None
    journalisation.base.vider()
    (ligne,) = _lignes(dossier.telemetrie_db)
    assert ligne["nom_niveau"] == "ERROR"
    assert SECRET not in ligne["message"] and SECRET not in ligne["exception"]
    assert "RuntimeError" in ligne["exception"]
    assert "Traceback" in ligne["exception"]


def test_fichier_texte_par_processus(
    dossier: DossierDonnees, journalisation: Journalisation
) -> None:
    logging.getLogger("estran.superviseur").info("Bonjour du fichier")
    assert journalisation.fichier == dossier.racine / "journaux" / "agent-essai.log"
    for g in journalisation.gestionnaires:
        g.flush()
    texte = journalisation.fichier.read_text(encoding="utf-8")
    assert "INFO [agent:essai] estran.superviseur : Bonjour du fichier" in texte


def test_niveau_global_et_bibliotheques(journalisation: Journalisation) -> None:
    assert logging.getLogger().level == logging.DEBUG
    # Bibliothèques bavardes : WARNING par défaut, même en DEBUG global.
    assert logging.getLogger("litellm").level == logging.WARNING
    global_, par_composant = niveaux_effectifs(ConfigJournal(niveaux={"litellm": "INFO"}), [])
    assert global_ == logging.INFO and par_composant["litellm"] == logging.INFO


def test_surcharges_a_chaud(dossier: DossierDonnees, journalisation: Journalisation) -> None:
    racine = dossier.racine
    ecrire_surcharge(racine, "estran.api", "trace", 30)
    ecrire_surcharge(racine, "*", "ERROR", None)
    surcharges = {s.composant: s for s in lire_surcharges(racine)}
    assert surcharges["estran.api"].niveau == "TRACE"
    assert surcharges["estran.api"].expire_le is not None
    assert surcharges[""].expire_le is None
    journalisation.appliquer_niveaux()
    assert logging.getLogger("estran.api").level == TRACE
    assert logging.getLogger().level == logging.ERROR
    assert retirer_surcharge(racine, "estran.api") == 1
    journalisation.appliquer_niveaux()
    assert logging.getLogger("estran.api").level == logging.NOTSET
    assert retirer_surcharge(racine) == 1
    journalisation.appliquer_niveaux()
    assert logging.getLogger().level == logging.DEBUG


def test_surcharge_expiree_ignoree(dossier: DossierDonnees) -> None:
    chemin = dossier.racine / "journaux" / "niveaux.json"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    passe = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    chemin.write_text(
        json.dumps(
            {
                "surcharges": [
                    {"composant": "estran", "niveau": "DEBUG", "expire_le": passe},
                    {"composant": "x", "niveau": "INCONNU"},
                ]
            }
        )
    )
    assert lire_surcharges(dossier.racine) == []
    chemin.write_text("{illisible")
    assert lire_surcharges(dossier.racine) == []


def test_sans_base_migree_le_gestionnaire_se_coupe(tmp_path: Path) -> None:
    j = configurer_journalisation(
        tmp_path, ConfigJournal(), "interface", console=False, fichier=False, surveiller=False
    )
    try:
        logging.getLogger("estran.api").warning("rien ne bloque")
        assert j.base is not None
        j.base.vider(delai=0.5)
    finally:
        j.fermer()
    assert not (tmp_path / "telemetrie.db").exists()


def test_exception_non_rattrapee_dans_un_fil(
    dossier: DossierDonnees, journalisation: Journalisation
) -> None:
    import threading

    def planter() -> None:
        raise ValueError("fil en panne")

    fil = threading.Thread(target=planter, name="fil-essai")
    fil.start()
    fil.join()
    assert journalisation.base is not None
    journalisation.base.vider()
    lignes = _lignes(dossier.telemetrie_db)
    assert any(
        ligne["nom_niveau"] == "CRITICAL" and "fil-essai" in ligne["message"] for ligne in lignes
    )


def test_masqueur_du_bus_courant_utilise() -> None:
    assert isinstance(bus().masqueur, Masqueur)

"""Registres du contrôle sur commun.db : approbations, journal chaîné et consommation."""

import asyncio
import sqlite3
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.interfaces import RegistreApprobations, RegistreConsommation
from estran.interfaces.erreurs import ConflitConcurrent
from estran.interfaces.types import (
    Consommation,
    DemandeApprobation,
    NatureDemande,
    ReponseApprobation,
)
from estran.modules.controle import RegistreApprobationsSQLite, RegistreConsommationSQLite
from estran.persistance import DossierDonnees, initialiser

T0 = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    return d


@pytest.fixture
def approbations(dossier: DossierDonnees) -> Iterator[RegistreApprobationsSQLite]:
    r = RegistreApprobationsSQLite(dossier.commun_db, horloge=lambda: T0)
    yield r
    r.fermer()


@pytest.fixture
def consommation(dossier: DossierDonnees) -> Iterator[RegistreConsommationSQLite]:
    r = RegistreConsommationSQLite(dossier.commun_db, horloge=lambda: T0)
    yield r
    r.fermer()


def demande(cle: str = "cle-1", **champs: Any) -> DemandeApprobation:
    champs.setdefault("expiration", T0 + timedelta(hours=1))
    return DemandeApprobation(
        agent="principal", projet="Estran", carte="C" * 26, titre_carte="Rapport",
        boucle="B" * 26, cle=cle, outil="publier", parametres={"page": "x"}, **champs,
    )  # fmt: skip


def test_contrats_respectes(
    approbations: RegistreApprobationsSQLite, consommation: RegistreConsommationSQLite
) -> None:
    assert isinstance(approbations, RegistreApprobations)
    assert isinstance(consommation, RegistreConsommation)


def test_hum_04_demande_creee_une_seule_fois_puis_tranchee(
    approbations: RegistreApprobationsSQLite,
) -> None:
    d = run(approbations.creer(demande()))
    assert d.id and d.en_attente and d.nature is NatureDemande.ACTION
    assert run(approbations.creer(demande())).id == d.id  # reprise après crash
    assert [x.id for x in run(approbations.en_attente("principal"))] == [d.id]

    r = run(approbations.repondre(d.id, ReponseApprobation.REFUSEE, auteur="42",
                                  canal="telegram", commentaire="pas maintenant"))  # fmt: skip
    assert r.reponse is ReponseApprobation.REFUSEE and r.commentaire == "pas maintenant"
    with pytest.raises(ConflitConcurrent):  # deux réponses croisées : la première gagne
        run(approbations.repondre(d.id, ReponseApprobation.APPROUVEE, auteur="42", canal="x"))
    assert run(approbations.en_attente()) == []
    # Une nouvelle demande pour la même clé, après la réponse, est une nouvelle demande.
    assert run(approbations.creer(demande())).id != d.id
    derniere = run(approbations.derniere("B" * 26, "cle-1"))
    assert derniere is not None and derniere.en_attente


def test_hum_05_expiration(approbations: RegistreApprobationsSQLite) -> None:
    courte = run(approbations.creer(demande("a", expiration=T0 + timedelta(minutes=5))))
    run(approbations.creer(demande("b", expiration=T0 + timedelta(hours=5))))
    assert run(approbations.expirer(T0)) == []
    expirees = run(approbations.expirer(T0 + timedelta(minutes=6)))
    assert [e.id for e in expirees] == [courte.id]
    assert expirees[0].reponse is ReponseApprobation.EXPIREE
    assert len(run(approbations.en_attente())) == 1


def test_sec_09_journal_chaine_detecte_une_alteration(
    dossier: DossierDonnees, approbations: RegistreApprobationsSQLite
) -> None:
    d = run(approbations.creer(demande()))
    run(approbations.repondre(d.id, ReponseApprobation.APPROUVEE, auteur="42", canal="cli"))
    run(approbations.creer(demande("autre")))
    assert run(approbations.verifier_journal()) == []

    with sqlite3.connect(dossier.commun_db) as base:
        base.execute(
            "UPDATE journal_controle SET contenu = json_set(contenu, '$.reponse', 'refusee') "
            "WHERE rang = 2"
        )
    anomalies = run(approbations.verifier_journal())
    assert anomalies == ["Ligne 2 : contenu modifié."]

    with sqlite3.connect(dossier.commun_db) as base:
        base.execute("DELETE FROM journal_controle WHERE rang = 2")
    anomalies = run(approbations.verifier_journal())
    assert "Ligne 2 manquante (suivante : 3)." in anomalies
    assert "Ligne 3 : chaînage rompu." in anomalies


def test_bud_01_totaux_par_filtre_et_periode(consommation: RegistreConsommationSQLite) -> None:
    def c(**champs: Any) -> Consommation:
        base = {
            "agent": "principal",
            "projet": "Estran",
            "carte": "c1",
            "modele": "m",
            "tokens_entree": 100,
            "tokens_sortie": 10,
            "cout": 0.5,
            "date": T0,
        }
        return Consommation(**(base | champs))  # fmt: skip

    run(consommation.enregistrer(c()))
    run(consommation.enregistrer(c(carte="c2", cout=1.5, date=T0 - timedelta(days=2))))
    run(consommation.enregistrer(c(agent="veilleur", projet="Web", carte="c3", cout=0.25)))
    assert run(consommation.totaux()) == (2.25, 330)
    assert run(consommation.totaux(depuis=T0 - timedelta(days=1))) == (0.75, 220)
    assert run(consommation.totaux(agent="principal")) == (2.0, 220)
    assert run(consommation.totaux(projet="Web")) == (0.25, 110)
    assert run(consommation.totaux(carte="c2")) == (1.5, 110)
    assert run(consommation.cout_moyen_carte("principal")) == pytest.approx(1.0)
    assert run(consommation.cout_moyen_carte("inconnu")) is None


def test_bud_03_alerte_marquee_une_seule_fois(consommation: RegistreConsommationSQLite) -> None:
    assert run(consommation.marquer_alerte("global:*:jour:cout:2026-12-08:seuil")) is True
    assert run(consommation.marquer_alerte("global:*:jour:cout:2026-12-08:seuil")) is False

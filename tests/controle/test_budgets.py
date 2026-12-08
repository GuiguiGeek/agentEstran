"""Budgets : plafonds de période et de carte, alertes, comptabilité des appels."""

import asyncio
from collections.abc import Coroutine, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.budgets import (
    PREFIXE_MOTIF_BUDGET,
    ConfigBudgets,
    GardienBudgets,
    GenerateurBudgete,
    Periode,
    charger_budgets,
    debut_periode,
)
from estran.core.evenements import contexte
from estran.core.registre_modeles import Role
from estran.interfaces.types import Carte, Consommation, MessageModele, Niveau, ReponseModele
from estran.modules.controle import RegistreConsommationSQLite
from estran.persistance import DossierDonnees, initialiser

RACINE = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def registre(tmp_path: Path) -> Iterator[RegistreConsommationSQLite]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [])
    r = RegistreConsommationSQLite(d.commun_db, horloge=lambda: T0)
    yield r
    r.fermer()


class Alertes:
    def __init__(self) -> None:
        self.textes: list[str] = []

    async def __call__(self, texte: str) -> None:
        self.textes.append(texte)


def gardien(registre: RegistreConsommationSQLite, alertes: Alertes | None = None,
            **config: Any) -> GardienBudgets:  # fmt: skip
    return GardienBudgets(
        ConfigBudgets.model_validate(config), registre, notifier=alertes, horloge=lambda: T0
    )


def conso(cout: float, **champs: Any) -> Consommation:
    base = {
        "agent": "principal",
        "projet": "Estran",
        "carte": "c1",
        "modele": "m",
        "tokens_entree": 100,
        "tokens_sortie": 0,
        "cout": cout,
        "date": T0,
    }
    return Consommation(**(base | champs))  # fmt: skip


def test_fichier_livre_valide() -> None:
    livre = charger_budgets(RACINE / "config" / "budgets.yaml")
    assert livre.global_.jour is not None and livre.global_.jour.cout == 5.0
    assert charger_budgets(RACINE / "absent.yaml") == ConfigBudgets()


def test_debut_de_periode_locale() -> None:
    jour = debut_periode(Periode.JOUR, T0)
    mois = debut_periode(Periode.MOIS, T0)
    assert jour is not None and mois is not None
    assert jour <= T0 and (T0 - jour).total_seconds() < 86400
    assert mois.astimezone().day == 1 and mois <= jour
    assert debut_periode(Periode.TOTAL, T0) is None


def test_bud_03_alerte_a_80_puis_arret_a_100_une_fois_par_periode(
    registre: RegistreConsommationSQLite,
) -> None:
    alertes = Alertes()
    g = gardien(registre, alertes, **{"global": {"jour": {"cout": 1.0}}})
    run(g.comptabiliser(conso(0.5)))
    assert alertes.textes == [] and run(g.motif_blocage("principal", None)) is None
    run(g.comptabiliser(conso(0.35)))
    assert len(alertes.textes) == 1 and "Alerte budget" in alertes.textes[0]
    run(g.comptabiliser(conso(0.05)))
    assert len(alertes.textes) == 1  # une seule alerte au seuil
    run(g.comptabiliser(conso(0.2)))
    assert len(alertes.textes) == 2 and "Plafond atteint" in alertes.textes[1]
    motif = run(g.motif_blocage("principal", "autre"))
    assert motif is not None and motif.startswith(PREFIXE_MOTIF_BUDGET)
    assert "toute l'installation" in motif


def test_bud_01_plafonds_par_agent_et_par_projet(registre: RegistreConsommationSQLite) -> None:
    g = gardien(
        registre,
        agents={"veilleur": {"mois": {"tokens": 100}}},
        projets={"Estran": {"total": {"cout": 0.5}}},
    )
    run(g.comptabiliser(conso(0.6, agent="veilleur", projet="Web")))
    run(g.comptabiliser(conso(0.6)))
    assert run(g.motif_blocage("principal", "Web")) is None
    assert "agent veilleur" in (run(g.motif_blocage("veilleur", None)) or "")
    assert "projet Estran" in (run(g.motif_blocage("principal", "Estran")) or "")
    etats = run(g.etats(tous=True))
    assert {(e.portee, e.periode.value, e.mesure) for e in etats} == {
        ("agent", "mois", "tokens"), ("projet", "total", "cout"),
    }  # fmt: skip


def test_bud_01_plafond_de_carte(registre: RegistreConsommationSQLite) -> None:
    g = gardien(registre, carte={"cout": 1.0, "tokens": 1000})
    carte = Carte(projet="Estran", titre="t")
    assert g.motif_carte(carte, 0.5, 10) is None
    assert "Budget atteint" in (g.motif_carte(carte, 1.0, 10) or "")
    assert "tokens" in (g.motif_carte(carte, 0.1, 1000) or "")
    # Le budget propre de la carte remplace le plafond par défaut.
    assert g.motif_carte(carte.model_copy(update={"budget": 3.0}), 2.0, 10) is None


def test_bud_04_confirmation_selon_le_cout_moyen(registre: RegistreConsommationSQLite) -> None:
    g = gardien(registre, confirmation_au_dela=1.0)
    assert run(g.confirmation_requise("principal")) is None  # sans historique
    run(g.comptabiliser(conso(0.5, carte="a")))
    assert run(g.confirmation_requise("principal")) is None
    run(g.comptabiliser(conso(3.0, carte="b")))
    assert run(g.confirmation_requise("principal")) == pytest.approx(1.75)
    assert run(gardien(registre).confirmation_requise("principal")) is None


class FauxAppel:
    async def generer_pour_niveau(self, niveau: Niveau, messages: Sequence[MessageModele],
                                  *_: Any, **__: Any) -> ResultatAppel:  # fmt: skip
        return ResultatAppel(
            reponse=ReponseModele(contenu="x", tokens_entree=10, tokens_sortie=5, cout=0.25),
            modele="claude-standard",
        )

    async def generer_pour_role(self, role: Role, messages: Sequence[MessageModele],
                                *_: Any, **__: Any) -> ResultatAppel:  # fmt: skip
        return ResultatAppel(reponse=ReponseModele(contenu="y", cout=0.5), modele="validation")


def test_bud_02_chaque_appel_est_comptabilise_avec_son_contexte(
    registre: RegistreConsommationSQLite,
) -> None:
    g = gardien(registre)
    generateur = GenerateurBudgete(FauxAppel(), g, "principal")

    async def scenario() -> None:
        with contexte(agent="principal", projet="Estran", carte="c9", boucle="b1"):
            await generateur.generer_pour_niveau(Niveau.STANDARD, [])
            await generateur.generer_pour_role(Role.VALIDATION, [])
        await generateur.generer_pour_role(Role.CONTROLE, [])

    run(scenario())
    assert run(registre.totaux(carte="c9")) == (0.75, 15)
    assert run(registre.totaux(projet="Estran")) == (0.75, 15)
    assert run(registre.totaux(agent="principal")) == (1.25, 15)

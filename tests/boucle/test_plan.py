"""Plan coché et mémo hors historique (ADR 0087, issue #137)."""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.api import vues
from estran.core.boucle import BoucleAgentique
from estran.core.plan import (
    ETAPES_MAX,
    LONGUEUR_MEMO_MAX,
    OUTIL_PLAN,
    OutilPlan,
    bloc_plan,
    normaliser,
)
from estran.interfaces.types import EtatCarte as E
from estran.interfaces.types import MessageModele, StatutBoucle

sys.path.insert(0, str(Path(__file__).parent))
from test_boucle import (
    AGENT,
    Banc,
    Crash,
    FauxModele,
    FauxOutil,
    Horloge,
    appel,
    finale,
    outils,
    run,
)

from estran.persistance import DossierDonnees, initialiser


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


class CompactionTotale:
    """Ne garde que le message système : rien de l'historique ne survit."""

    async def reduire(
        self, messages: Sequence[MessageModele], contexte: dict[str, Any]
    ) -> list[MessageModele]:
        return [messages[0], MessageModele(role="user", contenu="<compaction>résumé</compaction>")]


ETAPES = [
    {"titre": "Lire le README", "statut": "fait"},
    {"titre": "Écrire le rapport", "statut": "en_cours"},
]


def _boucle(banc: Banc, modele: FauxModele, *autres: Any, **options: Any) -> BoucleAgentique:
    return banc.boucle(modele, outils=[OutilPlan(), *autres], **options)


# --- Normalisation ------------------------------------------------------------------------


def test_normaliser_remplace_et_garde_le_champ_omis() -> None:
    plan, memo, remarques = normaliser({"etapes": ETAPES, "memo": "Rapport dans docs/r.md"})
    assert plan == ETAPES and memo == "Rapport dans docs/r.md" and remarques == []
    # Seul le mémo change : le plan reste.
    plan2, memo2, _ = normaliser({"memo": "Piège : encodage"}, plan, memo)
    assert plan2 == ETAPES and memo2 == "Piège : encodage"
    # Seul le plan change : le mémo reste.
    plan3, memo3, _ = normaliser({"etapes": ["Tout refaire"]}, plan2, memo2)
    assert plan3 == [{"titre": "Tout refaire", "statut": "a_faire"}] and memo3 == memo2


def test_normaliser_borne_plan_et_memo() -> None:
    etapes = [{"titre": f"Étape {i}", "statut": "a_faire"} for i in range(ETAPES_MAX + 5)]
    plan, memo, remarques = normaliser({"etapes": etapes, "memo": "x" * 5000})
    assert len(plan) == ETAPES_MAX
    assert len(memo) == LONGUEUR_MEMO_MAX
    assert len(remarques) == 2


@pytest.mark.parametrize(
    "parametres",
    [{}, {"etapes": "pas une liste"}, {"etapes": [{"titre": "a", "statut": "fini"}]}],
)
def test_normaliser_refuse_l_illisible(parametres: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        normaliser(parametres)


def test_bloc_plan_vide_ou_lisible() -> None:
    assert bloc_plan([], "") is None
    bloc = bloc_plan(ETAPES, "Chemin : docs/r.md")
    assert bloc is not None
    assert "1. [x] Lire le README" in bloc and "2. [~] Écrire le rapport" in bloc
    assert "Mémo :\nChemin : docs/r.md" in bloc


# --- Boucle -------------------------------------------------------------------------------


def test_plan_reinjecte_en_fin_de_contexte_hors_historique(banc: Banc) -> None:
    lire = FauxOutil("lire")
    modele = FauxModele([
        outils(appel(OUTIL_PLAN, etapes=ETAPES, memo="Rapport dans docs/r.md")),
        outils(appel("lire", chemin="README")),
        finale("Rapport écrit."),
    ])  # fmt: skip
    banc.carte()

    resultat = run(_boucle(banc, modele, lire).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert all("<plan_de_travail>" not in str(m.contenu) for m in modele.recus[0])
    for recus in modele.recus[1:]:
        dernier = recus[-1]
        assert dernier.role == "user" and "<plan_de_travail>" in str(dernier.contenu)
        assert "Rapport dans docs/r.md" in str(dernier.contenu)
        # Une seule fois : le bloc n'entre pas dans l'historique.
        assert sum("<plan_de_travail>" in str(m.contenu) for m in recus) == 1


def test_plan_survit_a_la_compaction(banc: Banc) -> None:
    lire = FauxOutil("lire")
    modele = FauxModele([
        outils(appel(OUTIL_PLAN, etapes=ETAPES, memo="Piège : encodage latin-1")),
        outils(appel("lire", chemin="a")),
        finale(),
    ])  # fmt: skip
    banc.carte()

    run(_boucle(banc, modele, lire, compaction=CompactionTotale()).executer_une_carte())

    dernier = modele.recus[-1]
    assert len(dernier) == 3  # système, résumé de compaction, plan
    assert "Piège : encodage latin-1" in str(dernier[-1].contenu)


def test_plan_survit_a_un_redemarrage(banc: Banc) -> None:
    modele = FauxModele([outils(appel(OUTIL_PLAN, etapes=ETAPES, memo="Mémo")), Crash()])
    id_carte = banc.carte()
    with pytest.raises(Crash):
        run(_boucle(banc, modele).executer_une_carte())
    assert banc.lire(id_carte).etat is E.EN_COURS
    banc.crash()

    reprise = FauxModele([finale()])
    resultat = run(_boucle(banc, reprise).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert "2. [~] Écrire le rapport" in str(reprise.recus[0][-1].contenu)


def test_plan_illisible_rend_une_erreur_et_garde_l_ancien(banc: Banc) -> None:
    modele = FauxModele([
        outils(appel(OUTIL_PLAN, 1, etapes=ETAPES)),
        outils(appel(OUTIL_PLAN, 2, etapes=[{"titre": "x", "statut": "termine"}])),
        finale(),
    ])  # fmt: skip
    banc.carte()

    run(_boucle(banc, modele).executer_une_carte())

    erreur = modele.recus[2][-2]
    assert erreur.role == "tool" and str(erreur.contenu).startswith("Erreur")
    assert "Lire le README" in str(modele.recus[2][-1].contenu)


# --- Vue de suivi -------------------------------------------------------------------------


def test_suivi_carte_montre_le_plan_de_la_derniere_boucle(banc: Banc) -> None:
    modele = FauxModele([
        outils(appel(OUTIL_PLAN, 1, etapes=ETAPES, memo="Premier mémo")),
        outils(appel(OUTIL_PLAN, 2, memo="Mémo à jour")),
        finale(),
    ])  # fmt: skip
    id_carte = banc.carte()

    run(_boucle(banc, modele).executer_une_carte())

    suivi = vues.suivi_carte(banc.dossier, AGENT, id_carte)
    assert suivi["plan"] == {"etapes": ETAPES, "memo": "Mémo à jour"}
    assert vues.phrase_action(OUTIL_PLAN, {}) == "Met à jour son plan"


def test_suivi_carte_sans_plan(banc: Banc) -> None:
    id_carte = banc.carte()
    run(_boucle(banc, FauxModele([finale()])).executer_une_carte())
    assert vues.suivi_carte(banc.dossier, AGENT, id_carte)["plan"] is None


def test_plan_carte_repart_de_zero_a_chaque_boucle() -> None:
    actions = [
        {"boucle": "b1", "outil": OUTIL_PLAN, "statut": "faite",
         "parametres": {"etapes": ETAPES, "memo": "ancien"}},
        {"boucle": "b2", "outil": "lire", "statut": "faite", "parametres": {}},
    ]  # fmt: skip
    assert vues.plan_carte(actions) is None
    actions.append(
        {"boucle": "b2", "outil": OUTIL_PLAN, "statut": "echouee", "parametres": {"memo": "x"}}
    )
    assert vues.plan_carte(actions) is None

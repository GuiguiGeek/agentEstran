"""Une tâche simple aboutit : le livrable est dans la réponse et le reçu (ADR 0057).

Cas trouvé au premier essai réel avec un modèle local (Qwen3 servi par llama.cpp) : le
modèle mettait le haïku demandé dans ``notifier_proprietaire`` et concluait par une annonce
de fin. Le validateur refusait, la carte montait au niveau expert, et là le contrôleur
indépendant jugeait la notification « non conforme » parce qu'elle ne contenait pas le
livrable : la carte restait en attente d'approbation.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.boucle import CONSIGNES_PAR_DEFAUT, RELANCE_LIVRABLE
from estran.core.config import ConfigBoucle
from estran.core.politique import (
    CONSIGNES_CONTROLE,
    ConfigPolitique,
    ControleurIndependant,
    PolitiqueConfigurable,
)
from estran.core.registre_modeles import Role
from estran.interfaces.types import (
    DecisionApprobation,
    EtatCarte,
    MessageModele,
    ReponseModele,
    StatutBoucle,
)
from estran.modules.modeles.fournisseur_litellm import _sans_raisonnement, appels_dans_texte
from estran.modules.outils import RessourcesOutils
from estran.modules.outils.internes import NotifierProprietaire

sys.path.insert(0, str(Path(__file__).parent))
from test_boucle import (
    AGENT,
    Banc,
    FauxModele,
    FauxOutil,
    FauxValidateur,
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


class FauxControle:
    """Modèle du rôle « controle » : rend toujours le même avis."""

    def __init__(self, reponse: str) -> None:
        self.reponse = reponse
        self.recus: list[list[MessageModele]] = []

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.recus.append(list(messages))
        return ResultatAppel(reponse=ReponseModele(contenu=self.reponse), modele="controle")


HAIKU = "Mer qui se retire (5)\nle sable garde les pas (7)\nl'estran respire (5)"


def notifier() -> FauxOutil:
    return FauxOutil("notifier_proprietaire", risque="lecture", resultat="Notification envoyée.")


def test_annonce_de_fin_apres_notification_est_relancee_une_fois(banc: Banc) -> None:
    modele = FauxModele([
        outils(appel("notifier_proprietaire", texte=HAIKU)),
        finale("Tâche terminée, notification envoyée."),
        finale(HAIKU),
    ])  # fmt: skip
    validateur = FauxValidateur()
    id_carte = banc.carte("test 01", description="Écris un haïku sur l'estran.")

    resultat = run(banc.boucle(modele, outils=[notifier()], validateur=validateur)
                   .executer_une_carte())  # fmt: skip

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert banc.lire(id_carte).etat is EtatCarte.TERMINE
    # La relance est le dernier message reçu par le modèle avant sa vraie réponse finale.
    assert modele.recus[2][-1].contenu == RELANCE_LIVRABLE
    # Le validateur juge le livrable, pas l'annonce, et le reçu le garde.
    assert validateur.recus == [(id_carte, HAIKU)]
    assert resultat.recu is not None and resultat.recu.resultat == HAIKU
    assert run(banc.journal().lire_recu(resultat.boucle)).resultat == HAIKU  # type: ignore[union-attr]


def test_reponse_finale_vide_relancee_puis_bornee(banc: Banc) -> None:
    modele = FauxModele([finale(""), finale("  ")])
    validateur = FauxValidateur(verdicts=[False])
    banc.carte(niveau="standard")

    resultat = run(banc.boucle(modele, validateur=validateur).executer_une_carte())

    # Une seule relance : la seconde réponse vide part à la validation, qui la refuse.
    assert resultat is not None and resultat.statut is StatutBoucle.ECHOUEE
    assert len(modele.recus) == 2
    assert modele.scenario == []


def test_reponse_longue_apres_notification_n_est_pas_relancee(banc: Banc) -> None:
    long = "Voici le haïku demandé, avec son comptage.\n" + HAIKU * 10
    modele = FauxModele([outils(appel("notifier_proprietaire", texte="bloqué ?")), finale(long)])
    banc.carte()
    resultat = run(banc.boucle(modele, outils=[notifier()]).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert len(modele.recus) == 2


def test_relance_desactivable(banc: Banc) -> None:
    modele = FauxModele([finale("")])
    banc.carte()
    config = ConfigBoucle(bail_s=60, relances_livrable_max=0)
    resultat = run(banc.boucle(modele, config=config).executer_une_carte())
    assert resultat is not None and len(modele.recus) == 1


def test_consignes_disent_ou_va_le_livrable() -> None:
    assert "réponse finale" in CONSIGNES_PAR_DEFAUT
    assert "notifier_proprietaire" in CONSIGNES_PAR_DEFAUT
    assert "jamais un livrable" in CONSIGNES_PAR_DEFAUT


# --- Contrôleur indépendant ----------------------------------------------------------------


def test_notification_au_proprietaire_sans_controleur(tmp_path: Path) -> None:
    fiche = NotifierProprietaire(
        RessourcesOutils(
            agent="principal",
            dossier_agent=tmp_path,
            config=lambda: None,  # type: ignore[arg-type]
            systeme="linux",
        )
    ).decrire()
    assert fiche["controle"] is False
    assert "fin de la tâche" in fiche["description"]

    faux = FauxControle('{"avis": "non_conforme", "motif": "ne contient pas le haïku"}')
    p = PolitiqueConfigurable(ConfigPolitique(), ControleurIndependant(faux))
    action: dict[str, Any] = {
        "outil": "notifier_proprietaire", "categories": fiche["categories"],
        "parametres": {"texte": "Tâche terminée."}, "controle": fiche["controle"],
    }  # fmt: skip
    e = run(p.evaluer(action, {"agent": "principal", "titre": "test 01"}))
    assert e.decision is DecisionApprobation.AUTORISE
    assert faux.recus == []


@pytest.mark.parametrize(("reglage", "consulte"), [(None, True), (False, False)])
def test_controle_reglable_par_outil(reglage: bool | None, consulte: bool) -> None:
    faux = FauxControle('{"avis": "conforme"}')
    donnees: dict[str, Any] = {}
    if reglage is not None:
        donnees["outils"] = {"ecrire": {"controle": reglage}}
    p = PolitiqueConfigurable(ConfigPolitique.model_validate(donnees), ControleurIndependant(faux))
    run(p.evaluer({"outil": "ecrire", "categories": ["ecriture"], "parametres": {}},
                  {"agent": "principal"}))  # fmt: skip
    assert bool(faux.recus) is consulte


def test_controleur_juge_une_etape_pas_la_tache_entiere() -> None:
    assert "n'est souvent qu'une étape" in CONSIGNES_CONTROLE


# --- Petits modèles locaux -------------------------------------------------------------------


def test_appels_ecrits_dans_le_texte_sont_reconnus() -> None:
    texte = (
        "Je préviens le propriétaire.\n<tool_call>\n"
        '{"name": "notifier_proprietaire", "arguments": {"texte": "Bloqué"}}\n</tool_call>'
    )
    reste, appels = appels_dans_texte(texte)
    assert reste == "Je préviens le propriétaire."
    assert [(a["nom"], a["arguments"]) for a in appels] == [
        ("notifier_proprietaire", {"texte": "Bloqué"})
    ]
    assert appels[0]["id"]
    # JSON illisible : le texte reste tel quel, sans appel inventé.
    assert appels_dans_texte("<tool_call>{pas du json}</tool_call>") == (
        "<tool_call>{pas du json}</tool_call>", [],
    )  # fmt: skip
    assert appels_dans_texte(HAIKU) == (HAIKU, [])


def test_raisonnement_retire_du_texte() -> None:
    assert _sans_raisonnement("<think>compter…</think>\n" + HAIKU) == HAIKU
    assert _sans_raisonnement("compter…</think>" + HAIKU) == HAIKU
    assert _sans_raisonnement(HAIKU) == HAIKU

"""Réponse coupée par la limite de sortie : suite demandée, pas de tout recommencer (ADR 0076).

Cas trouvé sous Windows (Qwen servi par llama-server) : un fichier HTML demandé « en une
fois » dépassait 8192 tokens. Chaque réponse était coupée au milieu de l'appel
``ecrire_fichier`` ; l'appel incomplet était exécuté, renvoyé tel quel au modèle, et la carte
recommençait trois fois avant d'échouer.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from estran.core.boucle import (
    CONTENU_APPEL_COUPE,
    RELANCE_APPEL_TRONQUE,
    RELANCE_TEXTE_TRONQUE,
    appels_complets,
    noter_ecriture,
    refus_morceau_remplacer,
)
from estran.core.config import ConfigBoucle
from estran.interfaces.types import ReponseModele, StatutBoucle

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


def coupee(texte: str = "", *appels: dict[str, Any]) -> ReponseModele:
    return ReponseModele(contenu=texte, appels_outils=list(appels), tokens_entree=4000,
                         tokens_sortie=8192, tronquee=True)  # fmt: skip


def appel_coupe(nom: str = "ecrire_fichier", i: int = 0) -> dict[str, Any]:
    return {"id": f"appel-{nom}-{i}", "nom": nom,
            "arguments": '{"chemin": "tableau.html", "contenu": "<!DOCTYPE html><he'}  # fmt: skip


def test_texte_coupe_poursuivi_et_recolle(banc: Banc) -> None:
    modele = FauxModele(
        [coupee("<html><body>"), coupee("<p>Bonjour"), finale("</p></body></html>")]
    )
    validateur = FauxValidateur()
    id_carte = banc.carte(description="Écris la page.")

    resultat = run(banc.boucle(modele, validateur=validateur).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    attendu = "<html><body><p>Bonjour</p></body></html>"
    assert validateur.recus == [(id_carte, attendu)]
    assert resultat.recu is not None and resultat.recu.resultat == attendu
    # Le modèle voit sa réponse coupée puis la demande de suite.
    assert modele.recus[1][-2].contenu == "<html><body>"
    assert modele.recus[1][-1].contenu == RELANCE_TEXTE_TRONQUE


def test_appel_coupe_ni_execute_ni_renvoye(banc: Banc) -> None:
    ecrire = FauxOutil("ecrire_fichier", risque="lecture", resultat="Fichier écrit.")
    modele = FauxModele([
        coupee("", appel_coupe()),
        outils(appel("ecrire_fichier", 1, chemin="tableau.html", contenu="<html>")),
        outils(appel("ecrire_fichier", 2, chemin="tableau.html", contenu="</html>",
                     mode="ajouter")),
        finale("Fichier tableau.html écrit en deux parties."),
    ])  # fmt: skip
    banc.carte(description="Écris tableau.html.")

    resultat = run(banc.boucle(modele, outils=[ecrire]).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert [e["parametres"]["contenu"] for e in ecrire.executions] == ["<html>", "</html>"]
    historique = modele.recus[1]
    assistant = historique[-2]
    assert assistant.role == "assistant" and assistant.appels_outils == []
    assert assistant.contenu == CONTENU_APPEL_COUPE
    assert historique[-1].contenu == RELANCE_APPEL_TRONQUE.format(outils="« ecrire_fichier »")
    # Le livrable n'est pas le préambule de l'appel coupé.
    assert resultat.recu is not None
    assert resultat.recu.resultat == "Fichier tableau.html écrit en deux parties."


def test_appels_complets_avant_l_appel_coupe_sont_executes(banc: Banc) -> None:
    lire = FauxOutil("lire_fichier", resultat="contenu")
    ecrire = FauxOutil("ecrire_fichier", risque="lecture")
    modele = FauxModele([
        coupee("", appel("lire_fichier", chemin="a.txt"), appel_coupe()),
        finale("Fait."),
    ])  # fmt: skip
    banc.carte()

    run(banc.boucle(modele, outils=[lire, ecrire]).executer_une_carte())

    assert len(lire.executions) == 1 and ecrire.executions == []
    historique = modele.recus[1]
    assert [a["nom"] for a in historique[-3].appels_outils] == ["lire_fichier"]
    assert historique[-2].role == "tool"
    assert historique[-1].contenu == RELANCE_APPEL_TRONQUE.format(outils="« ecrire_fichier »")


def test_suites_bornees(banc: Banc) -> None:
    modele = FauxModele([coupee("a"), coupee("b"), coupee("c")])
    validateur = FauxValidateur()
    id_carte = banc.carte()

    config = ConfigBoucle(bail_s=60, continuations_max=2)
    run(banc.boucle(modele, validateur=validateur, config=config).executer_une_carte())

    # Deux suites, puis la troisième réponse coupée part telle quelle à la validation.
    assert len(modele.recus) == 3
    assert validateur.recus == [(id_carte, "abc")]


def test_dernier_appel_d_une_reponse_coupee_tenu_pour_coupe() -> None:
    """Un serveur peut refermer le JSON d'un appel incomplet : il reste suspect."""
    complet = appel("ecrire_fichier", chemin="a.html", contenu="<html")
    gardes, coupes = appels_complets(coupee("", complet))
    assert gardes == [] and coupes == [complet]
    gardes, coupes = appels_complets(outils(complet))
    assert gardes == [complet] and coupes == []
    assert appels_complets(coupee("texte")) == ([], [])


def test_morceau_en_mode_remplacer_refuse_sans_approbation(banc: Banc) -> None:
    """Cas réel : le dernier morceau envoyé sans « ajouter » aurait effacé le début."""
    ecrire = FauxOutil("ecrire_fichier", risque="lecture", resultat="Fichier écrit.")
    debut, suite = "<html>" + "x" * 3000, "y" * 3000
    modele = FauxModele([
        outils(appel("ecrire_fichier", 1, chemin="./tableau.html", contenu=debut)),
        outils(appel("ecrire_fichier", 2, chemin="tableau.html", contenu=suite, mode="ajouter")),
        outils(appel("ecrire_fichier", 3, chemin="tableau.html", contenu="</html>")),
        outils(appel("ecrire_fichier", 4, chemin="tableau.html", contenu="</html>",
                     mode="ajouter")),
        finale("Fichier tableau.html écrit."),
    ])  # fmt: skip
    banc.carte()

    resultat = run(banc.boucle(modele, outils=[ecrire]).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert [e["parametres"].get("mode") for e in ecrire.executions] == [None, "ajouter", "ajouter"]
    refus = modele.recus[3][-1]
    assert refus.role == "tool" and str(refus.contenu).startswith("Erreur : Écriture refusée")
    assert "6006 caractères" in str(refus.contenu) and "« ajouter »" in str(refus.contenu)


def test_reecriture_complete_toujours_permise() -> None:
    ecritures: dict[str, int] = {}
    noter_ecriture("ecrire_fichier", {"chemin": "a.html", "contenu": "x" * 1000}, ecritures)
    noter_ecriture("ecrire_fichier", {"chemin": "a.html", "contenu": "y" * 500,
                                      "mode": "ajouter"}, ecritures)  # fmt: skip
    assert ecritures == {"a.html": 1500}
    complet = {"chemin": "a.html", "contenu": "z" * 1400}
    assert refus_morceau_remplacer("ecrire_fichier", complet, ecritures) is None
    morceau = {"chemin": "a.html", "contenu": "z" * 100}
    assert refus_morceau_remplacer("ecrire_fichier", morceau, ecritures) is not None
    assert refus_morceau_remplacer("ecrire_fichier", {**morceau, "chemin": "b.html"},
                                   ecritures) is None  # fmt: skip
    assert refus_morceau_remplacer("lire_fichier", morceau, ecritures) is None
    noter_ecriture("ecrire_fichier", complet, ecritures)
    assert ecritures == {"a.html": 1400}

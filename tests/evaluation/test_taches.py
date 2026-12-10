"""Jeu de tâches de référence de l'agent complet (EF-QUA-06, ADR 0051)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from estran.modules.evaluation.taches import (
    JeuTaches,
    RapportTaches,
    ResultatTache,
    Tolerances,
    Verification,
    charger_jeu_taches,
    comparer,
    empreinte,
    evaluer_taches,
)

RACINE = Path(__file__).resolve().parents[2]
JEU = RACINE / "evals/taches/taches-estran.yaml"
CONFIG = RACINE / "config"


def tache(**champs: Any) -> dict[str, Any]:
    return {
        "nom": "port", "titre": "Corriger le port", "niveau": "leger",
        "description": "Dans config.yaml, remplace 8000 par 8765.",
        "fichiers": {"config.yaml": "port: 8000\n"},
        "verifications": [{"fichier": "config.yaml", "contient": ["8765"], "absent": ["8000"]},
                          {"reponse": True, "contient": ["8765"]}],
        "simulation": [
            {"outils": [{"nom": "lire_fichier", "arguments": {"chemin": "config.yaml"}}]},
            {"outils": [{"nom": "ecrire_fichier",
                         "arguments": {"chemin": "config.yaml", "contenu": "port: 8765\n"}}]},
            {"texte": "Le port vaut 8765."},
        ],
    } | champs  # fmt: skip


def test_ef_qua_06_le_jeu_de_reference_reussit_en_simulation() -> None:
    """Tout le jeu, agent complet, à chaque changement (CI) : modèles simulés, sans coût."""
    jeu = charger_jeu_taches(JEU)
    assert len(jeu.taches) >= 8
    rapport = asyncio.run(evaluer_taches(jeu, CONFIG))
    echecs = {t.nom: (t.etat, t.erreur, t.verifications) for t in rapport.taches if not t.reussie}
    assert not echecs
    assert rapport.mode == "simule"
    # Les niveaux du routeur sont tous couverts ; le coût suit les prix du registre.
    assert {t.niveau for t in rapport.taches} >= {"leger", "standard", "expert"}
    assert all(t.tokens_entree > 0 and t.tours >= 1 for t in rapport.taches)
    assert rapport.cout > 0
    expert = next(t for t in rapport.taches if t.niveau == "expert")
    assert expert.validations_humaines == 1


def test_une_verification_ratee_baisse_la_qualite() -> None:
    simulation = tache()["simulation"]
    simulation[1]["outils"][0]["arguments"]["contenu"] = "port: 8000\n"
    jeu = JeuTaches.model_validate({"taches": [tache(simulation=simulation)]})
    rapport = asyncio.run(evaluer_taches(jeu, CONFIG))
    (t,) = rapport.taches
    assert t.etat == "termine"
    assert not t.reussie
    assert t.qualite == 0.5
    assert t.verifications[0]["detail"] == "manque '8765'; contient '8000'"


def test_la_tache_sans_niveau_passe_par_le_routeur() -> None:
    jeu = JeuTaches.model_validate({"taches": [tache(niveau=None)]})
    (t,) = asyncio.run(evaluer_taches(jeu, CONFIG)).taches
    assert t.reussie
    assert t.niveau is not None


def test_un_fichier_hors_du_dossier_de_travail_ne_compte_pas() -> None:
    verifs = [{"fichier": "../../../commun.db", "contient": []}]
    jeu = JeuTaches.model_validate({"taches": [tache(verifications=verifs)]})
    (t,) = asyncio.run(evaluer_taches(jeu, CONFIG)).taches
    assert t.verifications[0] == {
        "description": "fichier ../../../commun.db : présent", "ok": False,
        "detail": "fichier absent",
    }  # fmt: skip


def test_le_jeu_refuse_les_verifications_ambigues_et_les_doublons() -> None:
    with pytest.raises(ValidationError):
        Verification.model_validate({"fichier": "a", "reponse": True})
    with pytest.raises(ValidationError):
        Verification.model_validate({"contient": ["x"]})
    with pytest.raises(ValidationError, match="même nom"):
        JeuTaches.model_validate({"taches": [tache(), tache()]})


def test_l_empreinte_suit_la_configuration_des_modeles(tmp_path: Path) -> None:
    for nom in ("modeles.yaml", "roles.yaml"):
        (tmp_path / nom).write_bytes((CONFIG / nom).read_bytes())
    avant = empreinte(tmp_path)
    assert set(avant["config"]) == {"modeles.yaml", "roles.yaml"}
    assert {"execution", "validation", "classement", "controle"} <= set(avant["consignes"])
    (tmp_path / "roles.yaml").write_text(
        (CONFIG / "roles.yaml").read_text(encoding="utf-8") + "\n# autre\n", encoding="utf-8"
    )
    apres = empreinte(tmp_path)
    assert apres["config"]["roles.yaml"] != avant["config"]["roles.yaml"]
    assert apres["consignes"] == avant["consignes"]


def resultat(nom: str, qualite: float = 1.0, cout: float = 0.01, duree: float = 2.0) -> Any:
    return ResultatTache(nom=nom, reussie=qualite == 1.0, qualite=qualite, etat="termine",
                         cout=cout, duree_s=duree)  # fmt: skip


def test_comparer_signale_les_regressions_au_dela_des_tolerances() -> None:
    ref = RapportTaches(
        "reel",
        {"config": {"roles.yaml": "a"}, "code": "x"},
        "",
        [resultat("a"), resultat("b"), resultat("c"), resultat("d")],
    )
    nouveau = RapportTaches("reel", {"config": {"roles.yaml": "b"}, "code": "x"}, "", [
        resultat("a", qualite=0.5),          # qualité en baisse
        resultat("b", cout=0.0124),          # +24 % : admis
        resultat("c", cout=0.02, duree=3.5), # coût doublé ; +75 % de latence, 1,5 s
        resultat("e"),                       # nouvelle : pas comparée
    ])  # fmt: skip
    changements, ecarts = comparer(ref, nouveau, Tolerances())
    assert changements == ["config.roles.yaml"]
    regressions = {(e.tache, e.mesure) for e in ecarts if e.regression}
    assert regressions == {("a", "qualite"), ("c", "cout"), ("c", "latence_s"), ("d", "qualite")}
    # Latence : +50 % mais moins d'une seconde d'écart, pas une régression.
    _, ecarts = comparer(
        RapportTaches("reel", {}, "", [resultat("a", duree=1.0)]),
        RapportTaches("reel", {}, "", [resultat("a", duree=1.9)]),
        Tolerances(),
    )
    assert not any(e.regression for e in ecarts)


def test_le_rapport_fait_l_aller_retour_en_json() -> None:
    rapport = RapportTaches("simule", {"code": "x"}, "2026-12-10", [resultat("a")])
    copie = RapportTaches.depuis_dict(json.loads(json.dumps(rapport.vers_dict())))
    assert copie == rapport
    assert rapport.vers_dict()["totaux"]["reussite"] == 1.0


def test_commande_taches_evaluer(tmp_path: Path) -> None:
    sortie = tmp_path / "rapport.json"
    commande = [
        sys.executable,
        "-m",
        "estran",
        "taches",
        "evaluer",
        str(JEU),
        "--config",
        str(CONFIG),
        "--tache",
        "corriger-port",
        "--sortie",
        str(sortie),
    ]
    fini = subprocess.run(commande, capture_output=True, text=True, timeout=120, check=False)
    assert fini.returncode == 0, fini.stderr
    assert "corriger-port\tréussie" in fini.stdout
    assert json.loads(sortie.read_text(encoding="utf-8"))["mode"] == "simule"
    fini = subprocess.run([*commande[:-2], "--reference", str(sortie)], capture_output=True,
                          text=True, timeout=120, check=False)  # fmt: skip
    assert fini.returncode == 0, fini.stdout + fini.stderr
    assert "Changé depuis la référence : rien" in fini.stdout
    inconnue = subprocess.run([*commande[:6], "--tache", "nulle"], capture_output=True,
                              text=True, timeout=60, check=False)  # fmt: skip
    assert inconnue.returncode == 1
    assert "Tâches inconnues : nulle" in inconnue.stderr

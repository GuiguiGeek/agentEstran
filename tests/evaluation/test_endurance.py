"""Outils d'endurance et de charge (EF-QUA-02, ADR 0051).

Le passage de 72 h et les mesures du Raspberry Pi se font sur le matériel du propriétaire ;
ici, on vérifie l'outil lui-même : modèle simulé, relevés, crash et reprise, verdicts.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

RACINE = Path(__file__).resolve().parents[2]


def module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "endurance", RACINE / "evals" / "endurance" / "endurance.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["endurance"] = mod
    spec.loader.exec_module(mod)
    return mod


E = module()


def systeme(texte: str) -> dict[str, str]:
    return {"role": "system", "content": texte}


def test_le_modele_simule_joue_chaque_role() -> None:
    assert json.loads(E.repondre([systeme("Tu valides le travail")])[0])["valide"] is True
    assert json.loads(E.repondre([systeme("Tu classes une tâche")])[0])["niveau"] == "leger"
    assert json.loads(E.repondre([systeme("Tu es le contrôleur")])[0])["avis"] == "conforme"
    assert E.repondre([systeme("Tu es le curateur d'Estran")]) == ("[]", [])
    carte = [systeme("Tu es Estran"), {"role": "user", "content": "Carte : Endurance n°7"}]
    texte, appels = E.repondre(carte)
    assert texte == ""
    noms = [a["function"]["name"] for a in appels]
    assert noms == ["ecrire_fichier", "creer_carte"]
    assert json.loads(appels[1]["function"]["arguments"]) == {"titre": "Suite de Endurance n°7"}
    # Après les résultats d'outils, l'exécutant conclut ; une sous-carte se conclut d'emblée.
    assert E.repondre([*carte, {"role": "tool", "content": "ok"}]) == ("Travail terminé.", [])
    suite = [systeme("Tu es Estran"), {"role": "user", "content": "Suite de Endurance n°7"}]
    assert E.repondre(suite)[1] == []


def test_durees_pentes_et_centiles() -> None:
    assert E.duree("90") == 90 and E.duree("5m") == 300 and E.duree("72h") == 259200
    assert E.duree("3j") == E.duree("3d") == 259200
    with pytest.raises(Exception, match="illisible"):
        E.duree("bientôt")
    # 10 Mo de plus par heure, avec du bruit.
    points = [(h * 3600.0, 500 + 10 * h + (1 if h % 2 else -1)) for h in range(10)]
    assert E.pente_par_heure(points) == pytest.approx(10, abs=0.5)
    assert E.pente_par_heure(points[:2]) is None
    assert E.centile([3.0, 1.0, 2.0], 0.5) == 2.0
    assert E.centile([float(i) for i in range(101)], 0.95) == 95.0
    assert E.centile([], 0.95) is None


def test_ef_qua_02_passage_court_d_endurance_avec_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vrai superviseur, 2 agents, modèle simulé, un agent tué en cours de route."""
    # Arrêt propre écourté : le tour en cours n'a pas besoin de 30 s ici.
    monkeypatch.setenv("ESTRAN_SUPERVISEUR__DELAI_ARRET_S", "3")
    rapport = tmp_path / "rapport.json"
    code = E.main([
        "endurance", "--duree", "20s", "--cadence", "4s", "--crash", "12s", "--intervalle",
        "2s", "--attente", "20s", "--latence-modele", "0.02", "--rapport", str(rapport),
    ])  # fmt: skip
    donnees = json.loads(rapport.read_text(encoding="utf-8"))
    assert code == 0, donnees["verdicts"]
    assert donnees["modeles"] == "simules"
    assert donnees["crashs"] and all(c["repris"] for c in donnees["crashs"])
    assert donnees["cartes"]["actions_en_double"] == 0
    assert donnees["synthese"]["cartes_terminees"] >= 1
    assert donnees["parametres"]["appels_modele"] > 0
    releve = donnees["releves"][-1]
    assert releve["ram_mo"] > 0 and releve["processus"] >= 3
    assert {"superviseur", "agent agent1", "agent agent2"} <= set(releve["par_processus"])
    assert set(donnees["verdicts"]) >= {
        "aucune_action_en_double", "crashs_repris", "aucune_carte_bloquee",
        "points_de_sauvegarde_crees",
        "ram_sous_1_go_pour_2_agents",
    }  # fmt: skip

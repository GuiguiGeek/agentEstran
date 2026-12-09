"""Mesure de la perte après compaction (étape 2.7, EF-QUA-06, ADR 0031)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from estran.cli import main
from estran.core.registre_modeles import Role
from estran.interfaces.types import MessageModele, Niveau
from estran.modules.evaluation import charger_scenarios, construire_contexte, evaluer_perte
from estran.modules.evaluation.compaction import CONSIGNES_REPONSE, contient

JEU = Path(__file__).resolve().parents[2] / "evals" / "compaction" / "scenarios-estran.yaml"


def test_jeu_de_reference_lisible_et_coherent() -> None:
    jeu = charger_scenarios(JEU)
    assert len(jeu.scenarios) >= 3
    for s in jeu.scenarios:
        messages = construire_contexte(s)
        assert messages[0].role == "system" and str(messages[1].contenu).startswith("<carte>")
        # Chaque appel d'outil a son résultat juste après, comme dans la boucle.
        for i, m in enumerate(messages):
            for appel in m.appels_outils:
                assert any(x.id_appel == appel["id"] for x in messages[i + 1 :])


def test_ef_cmp_08_sans_modele_tout_reste_retrouvable() -> None:
    rapport = asyncio.run(evaluer_perte(charger_scenarios(JEU)))
    assert rapport.reduction >= 0.4
    # Ce qui sort du contexte est archivé et référencé (EF-CMP-08) : rien n'est perdu.
    assert rapport.retention_rappel == 1.0
    assert rapport.perte is None and rapport.reussi
    for s in rapport.scenarios:
        assert s.tokens_apres <= s.seuil < s.tokens_avant
        assert all(q.present_avant for q in s.questions)


class Lecteur:
    """Faux modèle : répond par les lignes du contexte qui contiennent les mots de la question
    (il « lit » le contexte), et compacte en gardant tout, avec un résumé vide."""

    def __init__(self) -> None:
        self.roles: list[Role] = []

    async def generer_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele], **_: Any
    ) -> Any:
        assert messages[0].contenu == CONSIGNES_REPONSE
        texte = str(messages[1].contenu)
        contexte, question = texte.split("\n</contexte>\n\nQuestion : ")
        mots = [m for m in re.findall(r"\w{5,}", question.lower())]
        lignes = [x for x in contexte.splitlines() if any(m in x.lower() for m in mots)]
        return SimpleNamespace(reponse=SimpleNamespace(contenu="\n".join(lignes) or "inconnu"))

    async def generer_pour_role(self, role: Role, messages: Any, **_: Any) -> Any:
        self.roles.append(role)
        return SimpleNamespace(
            reponse=SimpleNamespace(contenu='{"resume": "", "elements": []}'), modele="faux"
        )


def test_perte_mesuree_avec_un_modele() -> None:
    jeu = charger_scenarios(JEU)
    lecteur = Lecteur()
    rapport = asyncio.run(evaluer_perte(jeu, compacteur_modele=lecteur, repondeur=lecteur))
    assert Role.COMPACTION in lecteur.roles
    assert rapport.exactitude_avant is not None and rapport.exactitude_apres is not None
    assert rapport.perte == pytest.approx(
        max(0.0, rapport.exactitude_avant - rapport.exactitude_apres)
    )
    # Une réponse juste après compaction suppose le fait encore présent dans le contexte.
    for s in rapport.scenarios:
        for q in s.questions:
            if q.juste_apres:
                assert q.present_apres
    donnees = rapport.vers_dict()
    assert {"reduction", "retention_contexte", "retention_rappel", "perte"} <= set(donnees)


def test_contient_tolere_casse_accents_et_espaces() -> None:
    assert contient("Le  PORT retenu est 8790.", ["8790"])
    assert contient("débordé de la VRAM", ["deborde"])
    assert not contient("inconnu", ["8790"])


def test_cli_sans_modele(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compaction", "evaluer", str(JEU), "--sans-modele"]) == 0
    sortie = capsys.readouterr().out
    assert "retrouvable par rappel 100%" in sortie and "Réussi." in sortie
    assert main(["compaction", "evaluer", str(JEU), "--sans-modele", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["retention_rappel"] == 1.0


def test_cli_seuil_non_atteint(tmp_path: Path) -> None:
    exigeant = tmp_path / "exigeant.yaml"
    exigeant.write_text(JEU.read_text(encoding="utf-8").replace(
        "retention_min: 0.3", "retention_min: 1.0"), encoding="utf-8")  # fmt: skip
    assert main(["compaction", "evaluer", str(exigeant), "--sans-modele"]) == 1
    (tmp_path / "vide.yaml").write_text("scenarios: []\n", encoding="utf-8")
    assert main(["compaction", "evaluer", str(tmp_path / "vide.yaml"), "--sans-modele"]) == 1

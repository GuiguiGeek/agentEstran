"""Répartiteur des demandes du propriétaire (ADR 0059)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.registre_modeles import AffectationRoles, Role
from estran.core.repartition import (
    Candidat,
    Repartiteur,
    consignes_repartition,
    lire_repartition,
    titre_par_defaut,
)
from estran.interfaces.erreurs import ErreurTemporaire
from estran.interfaces.types import MessageModele, ReponseModele

CANDIDATS = [
    Candidat(nom="principal", titre="Agent principal", description="Demandes courantes."),
    Candidat(
        nom="codeur",
        titre="Développeur",
        description="Écrit et corrige du code Python.",
        competences=["python", "tests"],
        projets=["estran"],
    ),
    Candidat(nom="veilleur", titre="Veille", description="Surveille les actualités et la presse."),
]


def _r(coro: Any) -> Any:
    return asyncio.run(coro)


class Faux:
    def __init__(self, reponse: str | Exception, cout: float = 0.01) -> None:
        self.reponse = reponse
        self.cout = cout
        self.appels: list[tuple[Role, list[MessageModele]]] = []

    async def generer_pour_role(
        self,
        role: Role,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        self.appels.append((role, list(messages)))
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return ResultatAppel(
            reponse=ReponseModele(
                contenu=self.reponse, cout=self.cout, tokens_entree=100, tokens_sortie=20
            ),
            modele="local-leger",
        )


def _json(**champs: Any) -> str:
    return "Voici : " + json.dumps(champs, ensure_ascii=False)


def test_modele_choisit_l_agent_et_prepare_la_carte() -> None:
    faux = Faux(
        _json(
            agent="codeur",
            confiance=0.9,
            motif="Demande de code.",
            projet="estran",
            titre="Corriger le test de la boucle",
            priorite=2,
            criteres=["Le test passe", " - La CI est verte"],
        )
    )
    texte = "Le test de la boucle échoue depuis hier, peux-tu le corriger ?"
    p = _r(Repartiteur(faux).proposer(texte, CANDIDATS, ["estran", "maison"]))
    assert (p.agent, p.decideur, p.confiance) == ("codeur", "modele", 0.9)
    assert p.carte.titre == "Corriger le test de la boucle"
    assert p.carte.description == texte  # la demande n'est jamais réécrite
    assert (p.carte.projet, p.carte.priorite) == ("estran", 2)
    assert p.carte.criteres == ["Le test passe", "La CI est verte"]
    assert (p.modele, p.cout, p.tokens_entree) == ("local-leger", 0.01, 100)
    role, messages = faux.appels[0]
    assert role is Role.REPARTITION
    assert "codeur" in messages[0].contenu and "<demande>" in messages[1].contenu


def test_mention_d_un_agent_prime_sur_le_modele() -> None:
    faux = Faux(_json(agent="veilleur", titre="Revue de presse", projet="veille"))
    p = _r(Repartiteur(faux).proposer("@principal fais une revue de presse", CANDIDATS))
    assert (p.agent, p.decideur) == ("principal", "mention")
    # Le modèle ne voit que l'agent retenu, il prépare seulement la carte.
    assert "veilleur" not in faux.appels[0][1][0].contenu
    assert p.carte.titre == titre_par_defaut("principal fais une revue de presse")


def test_agent_impose_et_agent_inconnu() -> None:
    p = _r(Repartiteur().proposer("Ranger les fichiers", CANDIDATS, agent="veilleur"))
    assert (p.agent, p.decideur) == ("veilleur", "impose")
    with pytest.raises(ValueError, match="inconnu"):
        _r(Repartiteur().proposer("Ranger", CANDIDATS, agent="fantome"))


def test_repli_par_mots_cles_si_modele_injoignable() -> None:
    faux = Faux(ErreurTemporaire("connexion refusée"))
    p = _r(Repartiteur(faux).proposer("Surveille les actualités sur Tauri", CANDIDATS))
    assert (p.agent, p.decideur) == ("veilleur", "mots_cles")
    assert "injoignable" in p.motif
    assert p.modele is None and p.cout == 0
    assert p.carte.projet == "general"


def test_reponse_illisible_puis_agent_par_defaut() -> None:
    p = _r(Repartiteur(Faux("je ne sais pas")).proposer("Bonjour", CANDIDATS))
    assert (p.agent, p.decideur) == ("principal", "defaut")
    assert "illisible" in p.motif
    assert p.modele == "local-leger"  # appel payé même si inutilisable


def test_agent_unique_et_projet_du_profil() -> None:
    p = _r(Repartiteur().proposer("Ajoute un test", CANDIDATS[1:2]))
    assert (p.agent, p.decideur, p.carte.projet) == ("codeur", "unique", "estran")


def test_demande_vide_ou_sans_agent() -> None:
    with pytest.raises(ValueError, match="vide"):
        _r(Repartiteur().proposer("   ", CANDIDATS))
    with pytest.raises(ValueError, match="Aucun agent"):
        _r(Repartiteur().proposer("x", []))


def test_lecture_robuste_de_la_reponse() -> None:
    noms = ["a", "b"]
    assert lire_repartition('{"agent": "c"}', noms) is None
    assert lire_repartition("pas de json", noms) is None
    lu = lire_repartition(
        '{"agent": "@b", "priorite": 9, "confiance": "x", "criteres": "un\\ndeux", '
        '"projet": "mon projet"}',
        noms,
    )
    assert lu is not None
    assert (lu["agent"], lu["priorite"], lu["confiance"]) == ("b", 5, 0.5)
    assert lu["criteres"] == ["un", "deux"] and lu["projet"] == "mon-projet"


def test_titre_par_defaut_coupe_proprement() -> None:
    assert titre_par_defaut("\n  Faire X\nsuite") == "Faire X"
    long = "mot " * 60
    titre = titre_par_defaut(long)
    assert len(titre) <= 120 and titre.endswith("…")


def test_consignes_decrivent_l_annuaire() -> None:
    texte = consignes_repartition(CANDIDATS, ["estran"])
    assert "Compétences : python, tests" in texte and "Projets existants : estran" in texte


def test_role_repartition_facultatif_repli_sur_classement() -> None:
    roles = AffectationRoles(
        classement="a", curateur="b", compaction="b", etiquetage="b", validation="c",
        resume_forum="b",
    )  # fmt: skip
    assert roles.pour(Role.REPARTITION) == "a"
    assert roles.pour(Role.CONTROLE) == "c"

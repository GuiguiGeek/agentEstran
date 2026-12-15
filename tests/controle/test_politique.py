"""Politique d'approbation configurable, permissions d'outils, contrôleur indépendant."""

import asyncio
from collections.abc import Coroutine, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.politique import (
    CONSIGNES_CONTROLE,
    ENGAGEMENTS,
    ConfigPolitique,
    ControleurIndependant,
    PolitiqueConfigurable,
    categories_outil,
    charger_politique,
    lire_avis,
)
from estran.core.registre_modeles import Role
from estran.interfaces import PolitiqueApprobation
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import (
    CategorieAction,
    DecisionApprobation,
    MessageModele,
    ReponseModele,
)

D = DecisionApprobation
RACINE = Path(__file__).resolve().parents[2]


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class FauxControle:
    def __init__(self, reponse: str | Exception) -> None:
        self.reponse = reponse
        self.recus: list[list[MessageModele]] = []
        self.roles: list[Role] = []

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.roles.append(role)
        self.recus.append(list(messages))
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return ResultatAppel(reponse=ReponseModele(contenu=self.reponse), modele="controle")


def config(**donnees: Any) -> ConfigPolitique:
    return ConfigPolitique.model_validate(donnees)


def evaluer(p: PolitiqueConfigurable, outil: str, categories: list[str], **ctx: Any) -> Any:
    ctx.setdefault("agent", "principal")
    return run(p.evaluer({"outil": outil, "categories": categories, "parametres": {}}, ctx))


def test_contrat_et_fichier_livre_valide() -> None:
    assert isinstance(PolitiqueConfigurable(), PolitiqueApprobation)
    livre = charger_politique(RACINE / "config" / "politique.yaml")
    assert livre.regle(CategorieAction.IDENTIFIANTS).value == "interdit"
    assert charger_politique(RACINE / "absent.yaml") == ConfigPolitique()


def test_cfg_erreur_avec_fichier_et_ligne(tmp_path: Path) -> None:
    f = tmp_path / "politique.yaml"
    f.write_text("regles:\n  lecture: peut-etre\n", encoding="utf-8")
    with pytest.raises(ErreurConfiguration, match=r"politique\.yaml:2"):
        charger_politique(f)


def test_hum_01_regles_par_defaut_par_categorie() -> None:
    p = PolitiqueConfigurable()
    assert evaluer(p, "lire", ["lecture"]).decision is D.AUTORISE
    assert evaluer(p, "envoyer", ["envoi_externe"]).decision is D.A_APPROUVER
    assert evaluer(p, "cle", ["identifiants"]).decision is D.INTERDIT
    # Plusieurs catégories : la plus stricte ; aucune catégorie : approbation.
    assert evaluer(p, "lire_et_envoyer", ["lecture", "envoi_externe"]).decision is D.A_APPROUVER
    assert evaluer(p, "mystere", []).decision is D.A_APPROUVER


def test_hum_02_la_regle_la_plus_restrictive_l_emporte() -> None:
    p = PolitiqueConfigurable(config(
        regles={"reseau": "autorise"},
        agents={"veilleur": {"regles": {"reseau": "approbation"}}},
        projets={"site": {"regles": {"reseau": "interdit"}}},
        outils={"ping": {"regle": "approbation"}},
        controleur={"actif": False},
    ))  # fmt: skip
    assert evaluer(p, "requete", ["reseau"]).decision is D.AUTORISE
    assert evaluer(p, "requete", ["reseau"], agent="veilleur").decision is D.A_APPROUVER
    e = evaluer(p, "requete", ["reseau"], agent="veilleur", projet="site")
    assert e.decision is D.INTERDIT and "projet site" in e.motif
    assert evaluer(p, "ping", ["reseau"]).decision is D.A_APPROUVER
    # Un agent ne peut pas assouplir une règle générale.
    p2 = PolitiqueConfigurable(config(agents={"a": {"regles": {"identifiants": "autorise"}}}))
    assert evaluer(p2, "cle", ["identifiants"], agent="a").decision is D.INTERDIT


def test_out_01_categories_declarees_ou_remplacees() -> None:
    assert categories_outil({"categories": ["lecture", "reseau"]}) == ["lecture", "reseau"]
    assert categories_outil({"risque": "lecture"}) == ["lecture"]
    assert categories_outil({"categories": "inconnue"}) == ["modification_fichiers"]
    p = PolitiqueConfigurable(config(outils={"lire_web": {"categories": ["lecture"]}}))
    assert evaluer(p, "lire_web", ["reseau"]).decision is D.AUTORISE


def test_out_02_outils_permis_par_agent_et_par_projet() -> None:
    p = PolitiqueConfigurable(config(
        outils_interdits=["shell"],
        agents={"veilleur": {"outils_autorises": ["web", "rag"]}},
        projets={"perso": {"outils_interdits": ["rag"]}},
    ))  # fmt: skip
    assert p.outil_permis("rag", "principal", None)
    assert not p.outil_permis("shell", "principal", None)
    assert p.outil_permis("web", "veilleur", None)
    assert not p.outil_permis("fichiers", "veilleur", None)
    assert not p.outil_permis("rag", "veilleur", "perso")
    e = evaluer(p, "shell", ["lecture"])
    assert e.decision is D.INTERDIT and "non autorisé" in e.motif


@pytest.mark.parametrize(
    ("avis", "attendue"),
    [('{"avis": "conforme", "motif": "ok"}', D.AUTORISE),
     ('{"avis": "douteux", "motif": "hors sujet ?"}', D.A_APPROUVER),
     ('{"avis": "non_conforme", "motif": "pas demandé"}', D.A_APPROUVER),
     ("je ne sais pas", D.A_APPROUVER),
     (ErreurTemporaire("hors ligne"), D.A_APPROUVER)],
)  # fmt: skip
def test_hum_03_controleur_independant(avis: str | Exception, attendue: D) -> None:
    faux = FauxControle(avis)
    p = PolitiqueConfigurable(ConfigPolitique(), ControleurIndependant(faux, "principal"))
    e = run(p.evaluer(
        {"outil": "ecrire", "categories": ["ecriture"], "parametres": {"chemin": "a.md"}},
        {"agent": "principal", "titre": "Écrire le rapport", "consigne": "Rapport mensuel"},
    ))  # fmt: skip
    assert e.decision is attendue
    assert faux.roles == [Role.CONTROLE]
    # Contexte distinct : consignes propres, demande d'origine, action et règles seulement.
    systeme, demande = faux.recus[0]
    assert "contrôleur" in str(systeme.contenu)
    assert "Rapport mensuel" in str(demande.contenu) and "a.md" in str(demande.contenu)
    assert "<regles>" in str(demande.contenu)


def test_hum_03_controleur_non_consulte_pour_la_lecture() -> None:
    faux = FauxControle('{"avis": "non_conforme"}')
    p = PolitiqueConfigurable(ConfigPolitique(), ControleurIndependant(faux))
    assert evaluer(p, "lire", ["lecture"]).decision is D.AUTORISE
    assert faux.recus == []


def test_lire_avis() -> None:
    assert lire_avis('Voici : {"avis": "conforme", "motif": "ok"}') == ("conforme", "ok")
    assert lire_avis('{"avis": "peut-etre"}')[0] == "douteux"


def test_adr_0089_consignes_nomment_les_cinq_engagements() -> None:
    assert list(ENGAGEMENTS) == ["echeance", "montant", "promesse", "avis_personne", "irreversible"]
    for cle, libelle in ENGAGEMENTS.items():
        assert cle in CONSIGNES_CONTROLE and libelle in CONSIGNES_CONTROLE
    assert '"engagements"' in CONSIGNES_CONTROLE
    assert "explicitement" in CONSIGNES_CONTROLE


def test_adr_0089_lire_avis_nomme_les_engagements() -> None:
    avis, motif = lire_avis(
        '{"avis": "douteux", "motif": "devis", "engagements": ["montant", "echeance", "x"]}'
    )
    assert avis == "douteux"
    assert motif == "devis (engage : date ou échéance promise, chiffre ou budget engagé)"
    assert lire_avis('{"avis": "douteux", "engagements": "irreversible"}')[1] == (
        "Engage : décision irréversible"
    )
    # Absents, vides ou mal formés : le motif reste tel quel.
    for brut in ("[]", "null", "3", '{"a": 1}'):
        texte = f'{{"avis": "conforme", "motif": "ok", "engagements": {brut}}}'
        assert lire_avis(texte) == ("conforme", "ok")


def test_adr_0089_engagement_soumis_au_proprietaire() -> None:
    faux = FauxControle(
        '{"avis": "douteux", "motif": "promet une livraison", "engagements": ["echeance"]}'
    )
    p = PolitiqueConfigurable(ConfigPolitique(), ControleurIndependant(faux))
    e = run(p.evaluer(
        {"outil": "ecrire", "categories": ["ecriture"],
         "parametres": {"chemin": "reponse.md", "contenu": "Livraison garantie vendredi."}},
        {"agent": "principal", "titre": "Répondre au client", "consigne": "Accuser réception"},
    ))  # fmt: skip
    assert e.decision is D.A_APPROUVER
    assert "date ou échéance promise" in e.motif
    systeme, _ = faux.recus[0]
    assert "irreversible" in str(systeme.contenu)


@pytest.mark.parametrize("nom", ["politique", "budgets", "routage"])
def test_cfg_01_schemas_publies_a_jour(nom: str) -> None:
    import json

    from pydantic import BaseModel

    from estran.core.budgets import ConfigBudgets
    from estran.core.routage import ConfigRoutage

    modeles: dict[str, type[BaseModel]] = {
        "politique": ConfigPolitique, "budgets": ConfigBudgets, "routage": ConfigRoutage,
    }  # fmt: skip
    modele = modeles[nom]
    publie = json.loads((RACINE / "config" / "schemas" / f"{nom}.schema.json").read_text("utf-8"))
    assert publie == modele.model_json_schema(by_alias=True), (
        f"Regénérer : uv run estran controle schema {nom} > config/schemas/{nom}.schema.json"
    )

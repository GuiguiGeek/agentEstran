"""Routeur de complexité : règles, forçage, classement par modèle, escalade (EF-ROUT)."""

import asyncio
from collections.abc import Coroutine, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel, filtrer_fenetre
from estran.core.registre_modeles import EntreeModele, Role
from estran.core.routage import (
    ConfigRoutage,
    RouteurRegles,
    charger_routage,
    lire_classement,
)
from estran.interfaces import Routeur
from estran.interfaces.erreurs import ErreurConfiguration, ErreurTemporaire
from estran.interfaces.types import Carte, MessageModele, Niveau, ReponseModele

RACINE = Path(__file__).resolve().parents[2]
N = Niveau


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class FauxClassement:
    def __init__(self, reponse: str | Exception, cout: float = 0.002) -> None:
        self.reponse = reponse
        self.cout = cout
        self.appels = 0

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        assert role is Role.CLASSEMENT
        self.appels += 1
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return ResultatAppel(reponse=ReponseModele(contenu=self.reponse, cout=self.cout),
                             modele="local-leger")  # fmt: skip


def carte(titre: str = "Tâche", **champs: Any) -> Carte:
    return Carte(projet=champs.pop("projet", "Estran"), titre=titre, **champs)


def config(**donnees: Any) -> ConfigRoutage:
    return ConfigRoutage.model_validate(donnees)


def test_contrat_et_fichier_livre() -> None:
    assert isinstance(RouteurRegles(), Routeur)
    livre = charger_routage(RACINE / "config" / "routage.yaml")
    assert livre.plafond_escalades == 2 and livre.regles
    assert charger_routage(RACINE / "absent.yaml") == ConfigRoutage()


def test_noms_de_regles_uniques(tmp_path: Path) -> None:
    f = tmp_path / "routage.yaml"
    f.write_text("regles:\n  - {nom: a, niveau: leger}\n  - {nom: a, niveau: expert}\n", "utf-8")
    with pytest.raises(ErreurConfiguration, match="double"):
        charger_routage(f)


def test_rout_02_premiere_regle_vraie_l_emporte() -> None:
    r = RouteurRegles(config(regles=[
        {"nom": "code", "niveau": "standard",
         "si": {"etiquettes": ["code"], "projets": ["Estran"]}},
        {"nom": "gros", "niveau": "expert", "si": {"taille_min_tokens": 50}},
        {"nom": "court", "niveau": "leger", "si": {"taille_max_tokens": 20,
                                                   "mots_cles": ["résume"]}},
        {"nom": "fille", "niveau": "leger", "si": {"sous_carte": True}},
        {"nom": "outil", "niveau": "expert", "si": {"outils": ["shell"], "criteres_min": 2}},
        {"nom": "agent", "niveau": "leger", "si": {"agents": ["veilleur"]}},
    ]), agent="principal")  # fmt: skip
    d = run(r.classer(carte("Corriger le bug #code")))
    assert d.niveau == N.STANDARD and d.decideur == "regle:code" and d.confiance == 1.0
    assert run(r.classer(carte("Corriger #code", projet="Autre"))).decideur == "defaut"
    assert run(r.classer(carte("x", description="mot " * 200))).decideur == "regle:gros"
    assert run(r.classer(carte("Résume ce mail"))).niveau == N.LEGER
    assert run(r.classer(carte("Sous-tâche", parent="P" * 26))).decideur == "regle:fille"
    outil = carte("Lancer via shell", criteres=["a", "b"])
    assert run(r.classer(outil)).decideur == "regle:outil"
    assert run(r.classer(carte("Lancer via shell", criteres=["a"]))).decideur == "defaut"
    veilleur = RouteurRegles(r.config, agent="veilleur")
    assert run(veilleur.classer(carte("Veille"))).decideur == "regle:agent"


def test_rout_08_forcage_par_carte_projet_agent() -> None:
    r = RouteurRegles(config(
        regles=[{"nom": "tout", "niveau": "leger"}],
        forcer={"projets": {"Perso": {"niveau": "expert"}},
                "agents": {"veilleur": {"modele": "gemini-leger"}}},
    ), agent="principal")  # fmt: skip
    d = run(r.classer(carte("Écrire #niveau:expert #modele:claude-expert")))
    assert (d.niveau, d.modele, d.decideur) == (N.EXPERT, "claude-expert", "force:carte")
    assert run(r.classer(carte("x", projet="Perso"))).decideur == "force:projet"
    assert run(r.classer(carte("x", niveau="standard"))).decideur == "carte"
    # Le niveau de la carte (escalade) prime sur un mot-clé, pas le modèle forcé.
    d = run(r.classer(carte("#niveau:leger #modele:m1", niveau="expert")))
    assert (d.niveau, d.modele) == (N.EXPERT, "m1")
    veilleur = RouteurRegles(r.config, agent="veilleur")
    d = run(veilleur.classer(carte("x")))
    assert d.modele == "gemini-leger" and d.decideur == "force:agent"
    assert run(r.classer(carte("#niveau:inconnu"))).decideur == "regle:tout"


@pytest.mark.parametrize(
    ("reponse", "niveau", "decideur"),
    [('{"niveau": "leger", "confiance": 0.9, "motif": "simple"}', N.LEGER, "modele:local-leger"),
     ('{"niveau": "leger", "confiance": 0.3, "motif": "?"}', N.STANDARD, "modele:local-leger"),
     ('{"niveau": "expert", "confiance": 0.1}', N.EXPERT, "modele:local-leger"),
     ("je ne sais pas", N.STANDARD, "defaut"),
     ('{"niveau": "geant", "confiance": 1}', N.STANDARD, "defaut"),
     (ErreurTemporaire("hors ligne"), N.STANDARD, "defaut")],
)  # fmt: skip
def test_rout_03_classement_par_modele(
    reponse: str | Exception, niveau: Niveau, decideur: str
) -> None:
    faux = FauxClassement(reponse)
    d = run(RouteurRegles(config(), faux, "principal").classer(carte("Tâche inédite")))
    assert (d.niveau, d.decideur) == (niveau, decideur)
    assert faux.appels == 1
    if decideur.startswith("modele"):
        assert d.cout == pytest.approx(0.002)
    if "0.3" in str(reponse):
        assert "sous le seuil" in d.motif


def test_rout_03_pas_de_modele_quand_une_regle_tranche_ou_desactive() -> None:
    faux = FauxClassement('{"niveau": "expert", "confiance": 1}')
    r = RouteurRegles(config(regles=[{"nom": "a", "niveau": "leger"}]), faux)
    assert run(r.classer(carte())).niveau == N.LEGER and faux.appels == 0
    r = RouteurRegles(config(classement_par_modele=False, niveau_par_defaut="leger"), faux)
    assert run(r.classer(carte())).niveau == N.LEGER and faux.appels == 0


def test_rout_05_escalader() -> None:
    r = RouteurRegles()
    d = run(r.escalader(carte(niveau="leger"), "refusé"))
    assert d is not None and d.niveau == N.STANDARD and d.motif == "refusé"
    assert run(r.escalader(carte(niveau="expert"), "x")) is None


def test_lire_classement() -> None:
    assert lire_classement('ok {"niveau": "EXPERT", "confiance": 2}') == (N.EXPERT, 1.0, "")
    assert lire_classement("rien") is None


def _entree(nom: str, fenetre: int) -> EntreeModele:
    return EntreeModele.model_validate({
        "nom": nom, "fournisseur": "anthropic", "identifiant": nom, "fenetre": fenetre,
        "sortie_max": 400, "prix": {"entree": 0, "sortie": 0}, "capacites": [],
        "tokenizer": "estimation",
    })  # fmt: skip


def test_rout_04_modele_dont_la_fenetre_couvre_le_contexte() -> None:
    petit, grand = _entree("petit", 1000), _entree("grand", 100_000)
    court = [MessageModele(role="user", contenu="bonjour")]
    long = [MessageModele(role="user", contenu="x" * 6000)]  # environ 2000 tokens
    assert [m.nom for m in filtrer_fenetre([petit, grand], court)] == ["petit", "grand"]
    assert [m.nom for m in filtrer_fenetre([petit, grand], long)] == ["grand"]
    assert [m.nom for m in filtrer_fenetre([petit], long)] == ["petit"]  # rien ne couvre


# --- Niveaux paramétrables (EF-ROUT-01) ------------------------------------------------------

QUATRE = ("eclair", "courant", "fort", "maximal")


def test_rout_01_niveaux_par_defaut() -> None:
    from estran.core.registre_modeles import ConfigRoles

    livre = ConfigRoles.model_validate(
        __import__("yaml").safe_load((RACINE / "config" / "roles.yaml").read_text("utf-8"))
    )
    assert livre.ordre_niveaux == ("leger", "standard", "expert")
    assert RouteurRegles().niveaux == ("leger", "standard", "expert")


def test_rout_01_nombre_et_noms_de_niveaux_parametrables() -> None:
    from estran.core.registre_modeles import ConfigRoles
    from estran.core.routage import consignes_classement, exiger_niveaux, verifier_niveaux

    roles = ConfigRoles.model_validate({
        "niveaux": {n: ["m"] for n in QUATRE},
        "roles": {r: "m" for r in ("classement", "curateur", "compaction", "etiquetage",
                                   "validation", "resume_forum")},
    })  # fmt: skip
    assert roles.ordre_niveaux == QUATRE
    with pytest.raises(ValueError, match="niveaux inconnus"):
        ConfigRoles.model_validate({**roles.model_dump(), "agents": {"a": {"niveaux": {
            "expert": ["m"]}}}})  # fmt: skip

    conf = config(
        niveau_par_defaut="courant",
        descriptions={"maximal": "preuves formelles"},
        regles=[{"nom": "court", "niveau": "eclair", "si": {"mots_cles": ["lis"]}}],
    )
    assert verifier_niveaux(conf, QUATRE) == []
    assert verifier_niveaux(config(), QUATRE) == [
        "niveau_par_defaut : niveau inconnu 'standard' (niveaux : eclair, courant, fort, maximal)"
    ]
    with pytest.raises(ErreurConfiguration, match="inconnu"):
        exiger_niveaux(config(regles=[{"nom": "x", "niveau": "geant"}]), ("leger", "standard"))

    # Chaque carte est classée dans un de ces niveaux avant exécution.
    faux = FauxClassement('{"niveau": "fort", "confiance": 0.9}')
    r = RouteurRegles(conf, faux, niveaux=lambda: QUATRE)
    assert run(r.classer(carte("Lis ce fichier"))).niveau == "eclair"
    assert run(r.classer(carte("Concevoir l'architecture"))).niveau == "fort"
    consignes = consignes_classement(QUATRE, conf.descriptions)
    assert '"eclair" | "courant" | "fort" | "maximal"' in consignes
    assert "« maximal » (preuves formelles)" in consignes
    faux.reponse = '{"niveau": "fort", "confiance": 0.2}'  # sous le seuil : on monte
    assert run(r.classer(carte("Douteux"))).niveau == "maximal"
    faux.reponse = '{"niveau": "expert", "confiance": 1}'  # pas un niveau configuré
    assert run(r.classer(carte("Autre"))).niveau == "courant"
    assert run(r.classer(carte("#niveau:maximal"))).niveau == "maximal"
    # Escalade dans l'ordre configuré, jusqu'au plus fort.
    assert run(r.escalader(carte(niveau="courant"), "raté")).niveau == "fort"  # type: ignore[union-attr]
    assert run(r.escalader(carte(niveau="maximal"), "raté")) is None

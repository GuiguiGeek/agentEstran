"""Réessais et repli des appels de modèles (ET-BCL-02, EF-ROUT-04, EF-MOD-07, ET-CTR-02)."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from donnees_modeles import MODELES, ROLES, ecrire

from estran.core.appel_modeles import AppelModeles, ErreurModelesIndisponibles, PolitiqueDelai
from estran.core.registre_modeles import ConfigModeles, EntreeModele, Role, charger_config_modeles
from estran.interfaces import (
    ErreurConfiguration,
    ErreurPermanente,
    ErreurQuota,
    ErreurTemporaire,
)
from estran.interfaces.types import MessageModele, Niveau, ReponseModele

MESSAGES = [MessageModele(role="user", contenu="Bonjour")]


class FauxFournisseur:
    """Rejoue un scénario : chaque élément est une exception à lever ou un texte à rendre."""

    def __init__(self, entree: EntreeModele, scenario: list[Exception | str | float]) -> None:
        self.entree = entree
        self.scenario = scenario
        self.appels = 0

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele:
        etape = self.scenario[min(self.appels, len(self.scenario) - 1)]
        self.appels += 1
        if isinstance(etape, Exception):
            raise etape
        if isinstance(etape, float):
            await asyncio.sleep(etape)
            return ReponseModele(contenu="trop tard")
        return ReponseModele(contenu=f"{self.entree.nom}:{etape}")

    def generer_en_flux(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        raise NotImplementedError

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
        return 1

    def capacites(self) -> set[str]:
        return set()

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return 0.0


@pytest.fixture
def config(tmp_path: Path) -> ConfigModeles:
    return charger_config_modeles(*ecrire(tmp_path))


def preparer(
    config: ConfigModeles, scenarios: dict[str, list[Exception | str | float]]
) -> tuple[AppelModeles, list[float], dict[str, FauxFournisseur]]:
    attentes: list[float] = []
    crees: dict[str, FauxFournisseur] = {}

    async def attendre(duree: float) -> None:
        attentes.append(duree)

    def fabrique(entree: EntreeModele) -> FauxFournisseur:
        crees[entree.nom] = FauxFournisseur(entree, scenarios.get(entree.nom, ["ok"]))
        return crees[entree.nom]

    appel = AppelModeles(config, fabrique, attendre=attendre, alea=lambda: 0.5)
    return appel, attentes, crees


def test_rout04_premier_modele_disponible(config: ConfigModeles) -> None:
    appel, attentes, _ = preparer(config, {})
    resultat = asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert resultat.modele == "fort"
    assert resultat.reponse.contenu == "fort:ok"
    assert attentes == []


def test_bcl02_trois_essais_avec_delai_exponentiel_puis_repli(config: ConfigModeles) -> None:
    panne = ErreurTemporaire("serveur surchargé")
    appel, attentes, crees = preparer(config, {"fort": [panne]})
    resultat = asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert crees["fort"].appels == 3  # 3 essais par défaut
    assert resultat.modele == "local"  # repli déclaré de « fort »
    # délai de base 1 s puis 2 s, avec aléa à 0,5 : 75 % de la base
    assert attentes == pytest.approx([0.75, 1.5])
    assert [t.essai for t in resultat.tentatives] == [1, 2, 3, 1]


def test_bcl02_reussite_apres_un_reessai(config: ConfigModeles) -> None:
    appel, attentes, _ = preparer(config, {"fort": [ErreurTemporaire("x"), "ok"]})
    resultat = asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert resultat.modele == "fort"
    assert len(attentes) == 1


@pytest.mark.parametrize("erreur", [ErreurQuota("quota"), ErreurConfiguration("clé absente")])
def test_quota_ou_configuration_repli_immediat(config: ConfigModeles, erreur: Exception) -> None:
    appel, attentes, crees = preparer(config, {"fort": [erreur]})
    resultat = asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert crees["fort"].appels == 1
    assert attentes == []
    assert resultat.modele == "local"


def test_erreur_permanente_remontee_sans_repli(config: ConfigModeles) -> None:
    appel, _, crees = preparer(config, {"fort": [ErreurPermanente("requête invalide")]})
    with pytest.raises(ErreurPermanente):
        asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert "local" not in crees


def test_tous_indisponibles_erreur_detaillee(config: ConfigModeles) -> None:
    panne = ErreurQuota("plus de crédit")
    appel, _, _ = preparer(config, {"fort": [panne], "local": [panne], "secours": [panne]})
    with pytest.raises(ErreurModelesIndisponibles) as info:
        asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    assert [t.modele for t in info.value.tentatives] == ["fort", "local", "secours"]
    assert isinstance(info.value, ErreurTemporaire)


def test_ctr02_delai_maximal_traite_comme_panne_temporaire(tmp_path: Path) -> None:
    court = MODELES.replace(
        "    repli: secours\n",
        "    repli: secours\n    parametres: { delai_s: 0.01, reessais: 1 }\n",
    )
    config = charger_config_modeles(*ecrire(tmp_path, modeles=court))
    appel, _, _ = preparer(config, {"local": [1.0]})
    resultat = asyncio.run(appel.generer_pour_role(Role.CLASSEMENT, MESSAGES))
    assert resultat.modele == "secours"
    assert resultat.tentatives[0].type_erreur == "ErreurTemporaire"


def test_mod07_nouvelle_config_appliquee_a_l_appel_suivant(
    config: ConfigModeles, tmp_path: Path
) -> None:
    appel, _, _ = preparer(config, {})
    assert asyncio.run(appel.generer_pour_role(Role.VALIDATION, MESSAGES)).modele == "fort"
    (tmp_path / "v2").mkdir()
    nouvelle = charger_config_modeles(
        *ecrire(tmp_path / "v2", roles=ROLES.replace("validation: fort", "validation: secours"))
    )
    appel.remplacer_config(nouvelle)
    assert asyncio.run(appel.generer_pour_role(Role.VALIDATION, MESSAGES)).modele == "secours"


def test_politique_delai_plafonnee() -> None:
    politique = PolitiqueDelai(initial_s=1, facteur=2, maximum_s=5)
    assert politique.delai(10, 0.999) <= 5
    assert politique.delai(1, 0.0) == pytest.approx(0.5)


def test_mon01_spans_de_l_appel_et_de_chaque_essai(config: ConfigModeles) -> None:
    from estran.core import evenements as ev
    from estran.interfaces.types import StatutEvenement
    from estran.modules.telemetrie import PuitsMemoire

    puits = PuitsMemoire()
    bus = ev.BusEvenements()
    bus.brancher(puits)
    ancien = ev.definir_bus(bus)
    try:
        appel, _, _ = preparer(config, {"fort": [ErreurQuota("quota")]})
        asyncio.run(appel.generer_pour_niveau(Niveau.STANDARD, MESSAGES))
    finally:
        ev.definir_bus(ancien)
    essai_fort, essai_local, racine = puits.evenements
    assert racine.nom == "modeles.appel" and racine.attributs["modele"] == "local"
    assert essai_fort.nom == essai_local.nom == "modeles.generer"
    assert essai_fort.id_parent == essai_local.id_parent == racine.id_span
    assert essai_fort.statut is StatutEvenement.ERREUR
    assert essai_fort.attributs["gen_ai.provider.name"] == "anthropic"
    assert essai_fort.attributs["gen_ai.request.model"] == "claude-opus-5-5"
    assert essai_local.statut is StatutEvenement.OK
    assert essai_local.attributs["gen_ai.usage.input_tokens"] == 0


def test_ef_cmp_01_taille_mesuree_avec_le_tokenizer_du_modele_actif(
    config: ConfigModeles,
) -> None:
    class Compteur(FauxFournisseur):
        async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
            return 1000 + len(self.entree.nom)  # propre à chaque modèle

    def fabrique(entree: EntreeModele) -> FauxFournisseur:
        return Compteur(entree, ["ok"])

    appel = AppelModeles(config, fabrique)
    tokens, fenetre = asyncio.run(appel.compter_pour_niveau(Niveau.STANDARD, MESSAGES))
    actif = config.modeles_pour_niveau(Niveau.STANDARD)[0]
    assert (tokens, fenetre) == (1000 + len(actif.nom), actif.fenetre)
    leger = config.modeles_pour_niveau(Niveau.LEGER)[0]
    assert asyncio.run(appel.compter_pour_niveau(Niveau.LEGER, MESSAGES))[0] == 1000 + len(
        leger.nom
    )

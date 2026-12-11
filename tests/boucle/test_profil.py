"""ADR 0075 : consignes et limites selon le profil du modèle (guide, standard, autonome)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_boucle import AGENT, Banc, FauxModele, FauxValidateur, Horloge, finale, run

from estran.core.boucle import (
    CONSIGNES_GUIDEES,
    CONSIGNES_PAR_DEFAUT,
    CONSIGNES_STANDARD,
    ProfilModele,
)
from estran.core.config import ConfigBoucle
from estran.core.planification import (
    ConfigPlanification,
    TypeDeclencheur,
    construire_carte,
)
from estran.core.registre_modeles import (
    DELAI_GUIDE_S,
    EntreeModele,
    ProfilConsignes,
    charger_config_modeles,
)
from estran.interfaces.types import StatutBoucle
from estran.modules.competences import CompetencesSQLite, semer_competences_livrees
from estran.modules.competences.livrees import textes_livres
from estran.modules.superviseur.agent import profil_modele
from estran.persistance import DossierDonnees, initialiser

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


def _profil(nom: str, consignes: str = "") -> object:
    vus: list[tuple[str, str | None]] = []

    def fournir(niveau: str, force: str | None) -> ProfilModele:
        vus.append((niveau, force))
        return ProfilModele(nom, consignes)

    fournir.vus = vus  # type: ignore[attr-defined]
    return fournir


def test_profil_guide_ajoute_la_methode_et_les_relances(banc: Banc) -> None:
    modele = FauxModele([finale(""), finale(""), finale(""), finale("Le rapport complet.")])
    banc.carte()
    fournir = _profil("guide", "Réponds en français.")
    config = ConfigBoucle(bail_s=60)
    resultat = run(banc.boucle(modele, config=config, profil_modele=fournir).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    systeme = str(modele.recus[0][0].contenu)
    assert systeme.startswith(CONSIGNES_PAR_DEFAUT)
    assert CONSIGNES_GUIDEES in systeme and systeme.endswith("Réponds en français.")
    assert fournir.vus == [("standard", None)]  # type: ignore[attr-defined]
    # Trois relances au lieu d'une : quatre appels au modèle.
    assert len(modele.recus) == 4


def test_profils_standard_et_autonome(banc: Banc) -> None:
    for nom, attendu in (("standard", CONSIGNES_STANDARD), ("autonome", None)):
        modele = FauxModele([finale("Fait.")])
        banc.carte()
        run(banc.boucle(modele, profil_modele=_profil(nom)).executer_une_carte())
        systeme = str(modele.recus[0][0].contenu)
        if attendu is None:
            assert systeme == CONSIGNES_PAR_DEFAUT
        else:
            assert systeme == f"{CONSIGNES_PAR_DEFAUT}\n\n{attendu}"


def test_profil_standard_garde_une_seule_relance(banc: Banc) -> None:
    modele = FauxModele([finale(""), finale("")])
    banc.carte()
    validateur = FauxValidateur(verdicts=[False])
    run(banc.boucle(modele, validateur=validateur, profil_modele=_profil("standard"))
        .executer_une_carte())  # fmt: skip
    assert len(modele.recus) == 2


def test_registre_profil_et_delai() -> None:
    commun = {
        "fenetre": 32768, "sortie_max": 4096, "prix": {"entree": 0, "sortie": 0},
        "tokenizer": "estimation",
    }  # fmt: skip
    local = EntreeModele.model_validate({
        "nom": "local", "fournisseur": "compatible-openai", "identifiant": "qwen",
        "point_acces": "http://127.0.0.1:8080/v1", **commun,
    })  # fmt: skip
    assert local.profil_effectif is ProfilConsignes.GUIDE
    assert local.parametres.delai_s == DELAI_GUIDE_S
    declare = EntreeModele.model_validate({
        "nom": "local2", "fournisseur": "compatible-openai", "identifiant": "qwen",
        "point_acces": "http://127.0.0.1:8080/v1", "parametres": {"delai_s": 300}, **commun,
    })  # fmt: skip
    assert declare.parametres.delai_s == 300
    distant = EntreeModele.model_validate({
        "nom": "claude", "fournisseur": "anthropic", "identifiant": "x", **commun,
    })  # fmt: skip
    assert distant.profil_effectif is ProfilConsignes.STANDARD
    assert distant.parametres.delai_s == 120
    autonome = distant.model_copy(update={"profil": ProfilConsignes.AUTONOME})
    assert autonome.profil_effectif is ProfilConsignes.AUTONOME


def test_profil_modele_depuis_la_configuration_livree() -> None:
    config = charger_config_modeles(RACINE / "config" / "modeles.yaml",
                                    RACINE / "config" / "roles.yaml")  # fmt: skip
    standard = profil_modele(config, AGENT, "standard")
    assert standard is not None and standard.profil == "standard"
    force = profil_modele(config, AGENT, "standard", "local-leger")
    assert force is not None and force.profil == "guide"
    assert profil_modele(config, AGENT, "standard", "inconnu") is None


def test_competences_livrees_semees_une_fois(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    magasin = CompetencesSQLite(dossier.commun_db)
    try:
        assert run(semer_competences_livrees(magasin)) == ["travailler-sur-un-depot"]
        assert run(semer_competences_livrees(magasin)) == []
        lue = run(magasin.lire("travailler-sur-un-depot"))
        assert lue is not None and lue.partagee and lue.origine == "estran"
        assert "git_publier" in lue.contenu
    finally:
        magasin.fermer()
    assert len(textes_livres()) == 1


def test_carte_d_issue_recoit_criteres_et_consigne() -> None:
    config = ConfigPlanification.model_validate({"declencheurs": {"i": {
        "type": "github", "agent": AGENT, "depot": "moi/projet", "auteurs": ["moi"],
        "secret": "s", "carte": {"projet": "p", "titre": "#{donnees.numero}"},
    }}})  # fmt: skip
    d = config.declencheurs["i"]
    assert d.type is TypeDeclencheur.GITHUB
    carte = construire_carte(
        "i", d, id_carte="C", source="github",
        donnees={"numero": 4, "url": "https://github.com/moi/projet/issues/4"},
        instant=datetime(2026, 12, 11, tzinfo=UTC),
    )  # fmt: skip
    assert "travailler-sur-un-depot" in carte.description
    assert "issue #4 (https://github.com/moi/projet/issues/4)" in carte.description
    assert any("Closes #4" in c for c in carte.criteres) and len(carte.criteres) == 4
    avec = d.model_copy(update={"carte": d.carte.model_copy(update={"criteres": ["Mon critère"]})})
    carte = construire_carte("i", avec, id_carte="C", source="github", donnees={"numero": 4},
                             instant=datetime(2026, 12, 11, tzinfo=UTC))  # fmt: skip
    assert carte.criteres == ["Mon critère"]

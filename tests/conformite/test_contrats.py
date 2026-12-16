"""ET-CTR-01 : chaque interface est un protocole typé avec une version sémantique."""

import re
from typing import ClassVar, Protocol

import pytest

import estran.interfaces as interfaces
from estran.core.chargeur import verifier_compatibilite
from estran.interfaces import CONTRATS, ErreurConfiguration, Plateforme, version_compatible
from estran.modules.plateforme import PlateformeLocale

ATTENDUS = {
    "FournisseurModele", "Routeur", "Validateur", "Compacteur", "Curateur", "Memoire",
    "Bible", "Kanban", "Decoupeur", "Embedder", "IndexVectoriel", "IndexTexte",
    "Etiqueteur", "Fusion", "Connecteur", "Outil", "BacASable", "Canal",
    "PolitiqueApprobation", "BusMessages", "PuitsEvenements", "Coffre", "Plateforme",
    # Ajouté à l'étape 1.5 (ADR 0008) : boucles, points de reprise et journal d'actions.
    "JournalBoucle",
    # Ajoutés au lot 4 (ADR 0019) : approbations et consommation des budgets.
    "RegistreApprobations", "RegistreConsommation",
    # Ajouté à l'étape 4.6 (ADR 0025) : file d'entrée et état des déclencheurs.
    "RegistrePlanification",
    # Ajouté au lot 2 (ADR 0016) : file de validation, deltas différés, trace du curateur.
    "JournalCuration",
    # Ajouté à l'étape 2.6 (ADR 0030) : magasin des compétences.
    "Competences",
    # Ajouté à l'étape 4.7 (ADR 0033) : sessions de recherche proactive.
    "SessionsProactives",
    # Ajouté au lot 5 (ADR 0035) : alertes du superviseur.
    "RegistreAlertes",
    # Ajouté pour l'issue #139 (ADR 0093) : épopées du kanban.
    "Epopees",
}  # fmt: skip


def test_tous_les_contrats_de_la_spec_sont_declares() -> None:
    assert set(CONTRATS) == ATTENDUS


@pytest.mark.parametrize("nom", sorted(ATTENDUS))
def test_contrat_versionne_et_protocole(nom: str) -> None:
    classe = getattr(interfaces, nom)
    assert issubclass(classe, Protocol)  # type: ignore[arg-type]
    assert re.fullmatch(r"\d+\.\d+\.\d+", classe.__contrat__.version)


@pytest.mark.parametrize(
    ("attendue", "fournie", "ok"),
    [("0.1.0", "0.1.0", True), ("0.1.0", "0.2.3", True), ("0.2.0", "0.1.0", False),
     ("1.0.0", "2.0.0", False)],
)  # fmt: skip
def test_version_compatible(attendue: str, fournie: str, ok: bool) -> None:
    assert version_compatible(attendue, fournie) is ok


def test_plateforme_locale_respecte_son_contrat() -> None:
    assert isinstance(PlateformeLocale(), Plateforme)
    verifier_compatibilite(CONTRATS["Plateforme"], PlateformeLocale)


def test_version_incompatible_refusee() -> None:
    class Ancienne:
        __contrats_implementes__: ClassVar[dict[str, str]] = {"Plateforme": "9.0.0"}

    with pytest.raises(ErreurConfiguration):
        verifier_compatibilite(CONTRATS["Plateforme"], Ancienne)

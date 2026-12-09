"""Compétences : format, magasin partagé, catalogue, outil, curateur, compaction (ADR 0030)."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.cli import main
from estran.core.compaction import CompacteurModele, tronquer
from estran.core.competences import (
    BALISE_COMPETENCE,
    CatalogueCompetences,
    OutilCompetence,
    lire_competence,
    lire_proposition,
    normaliser_nom,
)
from estran.core.config import ConfigMemoire
from estran.core.curation import Curation
from estran.interfaces import Competences, ErreurPermanente
from estran.interfaces.types import (
    Competence,
    DestinationCuration,
    ElementCuration,
    MessageModele,
    StatutCompetence,
    StatutValidation,
)
from estran.modules.competences import CompetencesSQLite
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde.arborescence import emplacement

S = StatutCompetence

MARKDOWN = """---
nom: Publier une version
description: Quand publier une version d'Estran (étiquette, notes, vérifications).
---

# Publier une version

## Étapes
1. Vérifier que la CI est verte.
2. Étiqueter `vX.Y.Z`.

## Règles
- Jamais un vendredi soir.

## Exemples
`git tag v0.3.0`
"""


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal", "veilleur"])
    return d


@pytest.fixture
def magasin(dossier: DossierDonnees) -> Iterator[CompetencesSQLite]:
    m = CompetencesSQLite(dossier.commun_db)
    yield m
    m.fermer()


def comp(nom: str = "publier-une-version", contenu: str = MARKDOWN, **champs: Any) -> Competence:
    f = lire_competence(contenu, nom)
    return Competence(nom=f.nom, description=f.description, contenu=f.contenu, **champs)


# --- Format (EF-CMPT-01) ----------------------------------------------------------------------


def test_ef_cmpt_01_format_valide_et_normalise() -> None:
    f = lire_competence(MARKDOWN.replace("\n", "\r\n"))
    assert f.nom == "publier-une-version"
    assert f.description.startswith("Quand publier")
    assert f.contenu.startswith("---\nnom: publier-une-version\n")
    assert "\r" not in f.contenu and f.contenu.endswith("`git tag v0.3.0`\n")
    # Relire le contenu normalisé redonne le même fichier.
    assert lire_competence(f.contenu).contenu == f.contenu


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("# Sans en-tête\n## Étapes\n## Règles\n## Exemples\n", "en-tête YAML"),
        ("---\nnom: x\n---\n## Étapes\n## Règles\n## Exemples\n", "description absente"),
        ("---\nnom: x\ndescription: d\n---\n## Étapes\n", "regles, exemples"),
        ("---\n- liste\n---\n", "dictionnaire"),
    ],
)
def test_ef_cmpt_01_format_invalide(texte: str, attendu: str) -> None:
    with pytest.raises(ErreurPermanente, match=attendu):
        lire_competence(texte)


def test_noms_et_sections_tolerants() -> None:
    assert normaliser_nom("  Déployer sur le Pi 5 ! ") == "deployer-sur-le-pi-5"
    texte = "---\nnom: x\ndescription: d\n---\n### Etape\n## REGLES\n## Exemple d'usage\n"
    assert lire_competence(texte).nom == "x"


def test_proposition_du_curateur_sans_en_tete() -> None:
    texte = (
        "# Relancer la CI\n\nRelance proprement.\n\n## Étapes\n1. a\n## Règles\n- b\n## Exemples\nc"
    )
    f = lire_proposition(texte, "Quand la CI échoue sans raison.")
    assert (f.nom, f.description) == ("relancer-la-ci", "Quand la CI échoue sans raison.")
    assert lire_proposition(texte).description == "Relance proprement."
    with pytest.raises(ErreurPermanente):
        lire_proposition("1. Lire\n2. Écrire")


# --- Magasin (EF-CMPT-04) -------------------------------------------------------------------


def test_magasin_respecte_son_contrat(magasin: CompetencesSQLite) -> None:
    assert isinstance(magasin, Competences)


def test_ef_cmpt_04_versions_et_historique(magasin: CompetencesSQLite) -> None:
    v1 = run(magasin.enregistrer(comp(agent="principal")))
    assert (v1.version, v1.statut) == (1, S.ACTIVE)
    # Même contenu : pas de nouvelle version.
    assert run(magasin.enregistrer(comp(agent="principal"))).id == v1.id
    v2 = run(magasin.enregistrer(comp(contenu=MARKDOWN + "\nDeuxième.\n", agent="principal")))
    assert v2.version == 2
    ancienne, nouvelle = run(magasin.historique("publier-une-version"))
    assert (ancienne.statut, ancienne.remplacee_par) == (S.REMPLACEE, v2.id)
    assert nouvelle.statut is S.ACTIVE
    assert run(magasin.lire("publier-une-version")).version == 2  # type: ignore[union-attr]
    assert run(magasin.lire("publier-une-version", 1)).id == v1.id  # type: ignore[union-attr]
    assert run(magasin.lire("inconnue")) is None


def test_ef_cmpt_04_visibilite_et_partage(magasin: CompetencesSQLite) -> None:
    run(magasin.enregistrer(comp("privee", agent="principal")))
    run(magasin.enregistrer(comp("commune")))  # du propriétaire : visible de tous
    noms = lambda agent: [c.nom for c in run(magasin.lister(agent))]  # noqa: E731
    assert noms("principal") == ["commune", "privee"]
    assert noms("veilleur") == ["commune"]
    run(magasin.modifier("privee", {"partagee": True}))
    assert noms("veilleur") == ["commune", "privee"]
    assert [c.nom for c in run(magasin.lister("veilleur", avec_partagees=False))] == ["commune"]
    # Un autre agent ne peut pas écraser une compétence qui ne lui appartient pas…
    with pytest.raises(ErreurPermanente, match="appartient"):
        run(magasin.enregistrer(comp("privee", contenu=MARKDOWN + "x", agent="veilleur")))
    # … le propriétaire si, sans en changer l'auteur ; le partage est conservé.
    v2 = run(magasin.enregistrer(comp("privee", contenu=MARKDOWN + "x")))
    assert (v2.agent, v2.partagee, v2.version) == ("principal", True, 2)


def test_retirer_et_reactiver(magasin: CompetencesSQLite) -> None:
    run(magasin.enregistrer(comp()))
    run(magasin.modifier("publier-une-version", {"statut": S.RETIREE}))
    assert run(magasin.lister("principal")) == []
    assert len(run(magasin.lister("principal", None))) == 1
    run(magasin.modifier("publier-une-version", {"statut": "active"}))
    assert len(run(magasin.lister("principal"))) == 1
    with pytest.raises(ErreurPermanente):
        run(magasin.modifier("publier-une-version", {"contenu": "x"}))
    with pytest.raises(ErreurPermanente):
        run(magasin.modifier("publier-une-version", {"statut": S.REMPLACEE}))


def test_export_une_version_par_fichier() -> None:
    place = emplacement("commun", "competence", "01ABC", "2026-12-09")
    assert (place.chemin, place.unique) == ("commun/competences/01ABC.json", True)


# --- Catalogue et outil (EF-CMPT-02) ---------------------------------------------------------


def test_ef_cmpt_02_catalogue_trie_et_borne(magasin: CompetencesSQLite) -> None:
    for nom in ("zeta", "alpha", "privee-veilleur"):
        run(magasin.enregistrer(comp(nom, agent="veilleur" if "veilleur" in nom else None)))
    bloc = run(CatalogueCompetences(magasin, "principal")())
    assert bloc is not None
    assert bloc.index("- alpha :") < bloc.index("- zeta :")
    assert "privee-veilleur" not in bloc and "Étapes" not in bloc  # descriptions seulement
    petit = run(CatalogueCompetences(magasin, "principal", budget_tokens=75)())
    assert petit is not None and "- alpha" in petit and "zeta" not in petit
    assert run(CatalogueCompetences(magasin, "principal", budget_tokens=0)()) is None
    assert run(CatalogueCompetences(magasin, "personne-sans-rien", budget_tokens=10)()) is None


def test_ef_cmpt_02_outil_charge_le_contenu(magasin: CompetencesSQLite) -> None:
    run(magasin.enregistrer(comp()))
    run(magasin.enregistrer(comp("secrete", agent="veilleur")))
    outil = OutilCompetence(magasin, "principal")
    assert outil.decrire()["categories"] == ["lecture"]
    texte = run(outil.executer({"nom": "Publier une version"}, {"agent": "principal"}))
    assert texte.startswith(BALISE_COMPETENCE + 'nom="publier-une-version" version="1">')
    assert "## Règles" in texte
    refus = run(outil.executer({"nom": "secrete"}, {"agent": "principal"}))
    assert refus.startswith("Erreur") and "publier-une-version" in refus
    assert run(outil.executer({}, {})).startswith("Erreur")


# --- Compaction : compétences chargées épinglées (EF-CMP-07) ---------------------------------


def _contexte_avec_competence() -> list[MessageModele]:
    charge = f'{BALISE_COMPETENCE}nom="x" version="1">\n' + "étape " * 400 + "\n</competence>"
    messages = [
        MessageModele(role="system", contenu="Consignes."),
        MessageModele(role="user", contenu="<carte>\nTitre : t\n</carte>"),
        MessageModele(role="assistant", contenu="Je charge la compétence.",
                      appels_outils=[{"id": "c", "nom": "competence", "arguments": {"nom": "x"}}]),
        MessageModele(role="tool", contenu=charge, id_appel="c"),
    ]  # fmt: skip
    for i in range(6):
        messages.append(
            MessageModele(role="assistant", contenu=f"tour {i}",
                          appels_outils=[{"id": f"a{i}", "nom": "lire", "arguments": {}}])
        )  # fmt: skip
        messages.append(MessageModele(role="tool", contenu="y" * 3000, id_appel=f"a{i}"))
    return messages


async def _archiver(texte: str, regles: dict[str, Any]) -> str:
    return "REF"


def test_ef_cmp_07_competence_chargee_ni_micro_compactee_ni_tronquee() -> None:
    messages = _contexte_avec_competence()
    charge = messages[3]

    class Refus:
        async def generer_pour_role(self, *a: Any, **k: Any) -> Any:
            raise AssertionError("pas d'appel")

    micro = run(CompacteurModele(Refus(), _archiver).micro_compacter(messages, {}))
    assert charge in micro.messages and micro.retires == 6 - 3

    async def compter(ms: Sequence[MessageModele]) -> int:
        return sum(len(str(m.contenu)) for m in ms) // 3

    r = run(tronquer(messages, 2000, compter, _archiver, {}))
    assert charge in r.messages and r.retires > 0
    # La compétence reste juste après le préfixe, avant la note de troncature.
    assert r.messages.index(charge) < next(
        i for i, m in enumerate(r.messages) if "Contexte tronqué" in str(m.contenu)
    )


def test_ef_cmp_07_compaction_par_modele_ne_propose_pas_la_competence() -> None:
    messages = _contexte_avec_competence()
    recus: list[str] = []

    class Modele:
        async def generer_pour_role(self, role: Any, ms: Sequence[MessageModele], **_: Any) -> Any:
            recus.append(str(ms[1].contenu))
            from types import SimpleNamespace

            return SimpleNamespace(
                reponse=SimpleNamespace(contenu='{"resume": "r", "elements": []}'), modele="m"
            )

    r = run(CompacteurModele(Modele(), _archiver).compacter(messages, {"tours_recents": 1}))
    assert BALISE_COMPETENCE not in recus[0]
    assert messages[3] in r.messages


# --- Curateur et validation (EF-CUR-04, EF-CMPT-03) -----------------------------------------


class FauxCurateur:
    def __init__(self, elements: list[ElementCuration]) -> None:
        self.elements = elements

    async def proposer(self, delta: dict[str, Any], voisins: Any = ()) -> list[ElementCuration]:
        return self.elements


@pytest.fixture
def curation_avec(dossier: DossierDonnees, magasin: CompetencesSQLite) -> Iterator[Any]:
    base = dossier.agent_db("principal")
    ouverts: list[Any] = []

    def fabriquer(elements: list[ElementCuration]) -> tuple[Curation, JournalCurationSQLite]:
        memoire, bible, journal = (
            MemoireSQLite(base),
            BibleSQLite(base),
            JournalCurationSQLite(base),
        )
        ouverts.extend([memoire, bible, journal])
        c = Curation(FauxCurateur(elements), memoire, bible, journal, ConfigMemoire(),
                     agent="principal", competences=magasin)  # fmt: skip
        return c, journal

    yield fabriquer
    for o in ouverts:
        o.fermer()


def _element(contenu: str, justification: str = "Quand publier.") -> ElementCuration:
    return ElementCuration(destination=DestinationCuration.COMPETENCE, contenu=contenu,
                           confiance=0.9, justification=justification)  # fmt: skip


DELTA = {"boucle": "B1", "carte": "C1", "projet": "Estran", "titre": "t", "resultat": "r"}
PROPOSITION = "# Publier\n\n## Étapes\n1. a\n## Règles\n- b\n## Exemples\nc\n"


def test_ef_cmpt_03_proposition_approuvee_puis_active(
    curation_avec: Any, magasin: CompetencesSQLite
) -> None:
    c, journal = curation_avec([_element(PROPOSITION)])
    run(c.traiter(dict(DELTA)))
    (demande,) = run(journal.demandes())
    assert demande.motif == "competence"
    assert demande.element.contenu.startswith("---\nnom: publier\n")  # déjà normalisée
    assert run(magasin.lister("principal")) == []  # rien d'actif avant l'accord
    run(c.accepter(demande.id))
    (active,) = run(magasin.lister("principal"))
    assert (active.nom, active.agent, active.origine) == ("publier", "principal", "curateur")
    assert active.sources == {"demande": demande.id, "boucle": "B1", "projet": "Estran"}
    assert run(journal.lire_demande(demande.id)).statut is StatutValidation.ACCEPTEE  # type: ignore[union-attr]
    # La même proposition, déjà en service à l'identique, n'est pas reproposée.
    c2, journal2 = curation_avec([_element(PROPOSITION)])
    run(c2.traiter(dict(DELTA)))
    assert run(journal2.demandes()) == []


def test_ef_cmpt_03_le_proprietaire_corrige_avant_d_accepter(
    curation_avec: Any, magasin: CompetencesSQLite
) -> None:
    c, journal = curation_avec([_element("1. Lire\n2. Écrire")])  # invalide, mais montrée
    run(c.traiter(dict(DELTA)))
    (demande,) = run(journal.demandes())
    with pytest.raises(ErreurPermanente):
        run(c.accepter(demande.id))
    run(c.accepter(demande.id, contenu=MARKDOWN))
    assert run(magasin.lire("publier-une-version")) is not None


def test_ef_cmpt_03_proposition_refusee(curation_avec: Any, magasin: CompetencesSQLite) -> None:
    c, journal = curation_avec([_element(PROPOSITION)])
    run(c.traiter(dict(DELTA)))
    (demande,) = run(journal.demandes())
    run(c.rejeter(demande.id))
    assert run(magasin.lister(None, None)) == []


# --- Ligne de commande ----------------------------------------------------------------------


def test_cli_competences(
    dossier: DossierDonnees, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    racine = ["--racine", str(dossier.racine)]
    fichier = tmp_path / "publier.md"
    fichier.write_text(MARKDOWN, encoding="utf-8")
    assert main(["competences", "ajouter", str(fichier), *racine]) == 0
    fichier.write_text(MARKDOWN + "\nAjout.\n", encoding="utf-8")
    assert main(["competences", "ajouter", str(fichier), "--partager", *racine]) == 0
    assert main(["competences", "lister", *racine]) == 0
    assert "publier-une-version\tv2\tactive\tpartagée" in capsys.readouterr().out
    assert main(["competences", "restaurer", "publier-une-version", "1", *racine]) == 0
    assert main(["competences", "historique", "publier-une-version", *racine]) == 0
    sortie = capsys.readouterr().out
    assert "v3\t" in sortie and sortie.count("remplacee") == 2
    assert main(["competences", "voir", "publier-une-version", *racine]) == 0
    assert "Ajout." not in capsys.readouterr().out
    assert main(["competences", "exporter", str(tmp_path / "export"), *racine]) == 0
    assert (tmp_path / "export" / "publier-une-version.md").read_text(encoding="utf-8")
    assert main(["competences", "retirer", "publier-une-version", *racine]) == 0
    assert main(["competences", "voir", "inconnue", *racine]) == 1
    fichier.write_text("pas une compétence", encoding="utf-8")
    assert main(["competences", "ajouter", str(fichier), *racine]) == 1


def test_cli_accepter_une_proposition(
    dossier: DossierDonnees, curation_avec: Any, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    c, journal = curation_avec([_element(PROPOSITION)])
    run(c.traiter(dict(DELTA)))
    (demande,) = run(journal.demandes())
    racine = ["--racine", str(dossier.racine)]
    assert main(["competences", "propositions", *racine]) == 0
    assert demande.id in capsys.readouterr().out
    corrige = tmp_path / "corrige.md"
    corrige.write_text(MARKDOWN, encoding="utf-8")
    assert main(["competences", "accepter", demande.id, "--markdown", str(corrige), *racine]) == 0
    assert main(["competences", "lister", *racine]) == 0
    assert "publier-une-version" in capsys.readouterr().out

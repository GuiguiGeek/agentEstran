"""Magasins SQLite du lot 2 : mémoire, bible et journal de curation (ADR 0016)."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.core.chargeur import charger
from estran.interfaces import CONTRATS, Bible, ErreurPermanente, JournalCuration, Memoire
from estran.interfaces.types import (
    DemandeValidation,
    DestinationCuration,
    EcritureCuration,
    ElementCuration,
    EntreeBible,
    EtageMemoire,
    NatureEntreeBible,
    Souvenir,
    StatutEntreeBible,
    StatutSouvenir,
    StatutValidation,
)
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.persistance import DossierDonnees, initialiser

E = EtageMemoire
S = StatutSouvenir
AGENT = "principal"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, [AGENT])
    return d.agent_db(AGENT)


@pytest.fixture
def memoire(base: Path) -> Iterator[MemoireSQLite]:
    m = MemoireSQLite(base)
    yield m
    m.fermer()


@pytest.fixture
def bible(base: Path) -> Iterator[BibleSQLite]:
    b = BibleSQLite(base)
    yield b
    b.fermer()


@pytest.fixture
def journal(base: Path) -> Iterator[JournalCurationSQLite]:
    j = JournalCurationSQLite(base)
    yield j
    j.fermer()


class FauxEmbedder:
    """Vecteurs à 3 dimensions : chat, chien, voiture."""

    identifiant_modele = "faux@1"
    dimension = 3

    async def vectoriser(self, textes: Sequence[str], requete: bool = False) -> list[list[float]]:
        def v(t: str) -> list[float]:
            t = t.lower()
            return [
                float(any(m in t for m in ("chat", "félin", "minou"))),
                float(any(m in t for m in ("chien", "canin"))),
                float(any(m in t for m in ("voiture", "auto"))),
            ]

        return [v(t) for t in textes]


def souvenir(contenu: str, etage: EtageMemoire = E.PROJET, **champs: Any) -> Souvenir:
    projet = None if etage is E.TRANSPROJET else champs.pop("projet", "Estran")
    return Souvenir(etage=etage, projet=projet, contenu=contenu, **champs)


# --- Points d'entrée et contrats -------------------------------------------------------------


@pytest.mark.parametrize(
    ("nom", "contrat", "classe"),
    [
        ("memoire.sqlite", "Memoire", MemoireSQLite),
        ("bible.sqlite", "Bible", BibleSQLite),
        ("curation.sqlite", "JournalCuration", JournalCurationSQLite),
    ],
)
def test_points_d_entree(nom: str, contrat: str, classe: type) -> None:
    assert charger(nom, CONTRATS[contrat]) is classe


def test_les_magasins_respectent_leurs_contrats(
    memoire: MemoireSQLite, bible: BibleSQLite, journal: JournalCurationSQLite
) -> None:
    assert isinstance(memoire, Memoire)
    assert isinstance(bible, Bible)
    assert isinstance(journal, JournalCuration)


# --- Mémoire ---------------------------------------------------------------------------------


def test_ef_mem_01_entree_complete(memoire: MemoireSQLite) -> None:
    cree = run(
        memoire.ecrire(
            souvenir(
                "Le client préfère PostgreSQL.",
                confiance=0.8,
                sources=[{"type": "carte", "id": "C1"}],
            )
        )
    )
    lu = run(memoire.lire(cree.id))
    assert lu == cree
    assert (lu.etage, lu.projet, lu.confiance, lu.usages, lu.statut) == (
        E.PROJET,
        "Estran",
        0.8,
        0,
        S.ACTIF,
    )
    assert lu.cree_le is not None and lu.sources == [{"type": "carte", "id": "C1"}]


def test_l_etage_projet_exige_un_projet_et_transprojet_n_en_a_pas(memoire: MemoireSQLite) -> None:
    with pytest.raises(ErreurPermanente):
        run(memoire.ecrire(Souvenir(etage=E.PROJET, contenu="x")))
    t = run(memoire.ecrire(Souvenir(etage=E.TRANSPROJET, projet="Estran", contenu="Tutoiement.")))
    assert t.projet is None


def test_ef_mem_03_recherche_floue_par_projet(memoire: MemoireSQLite) -> None:
    run(memoire.ecrire(souvenir("L'ordonnanceur prend la carte prioritaire.")))
    run(memoire.ecrire(souvenir("Le déploiement passe par Kubernetes.", projet="Autre")))
    run(memoire.ecrire(souvenir("Guillaume écrit en français.", E.TRANSPROJET)))
    run(memoire.ecrire(souvenir("Ordonnanceur archivé", E.ARCHIVE)))

    # Fragment, faute de frappe et accents ignorés.
    trouves = run(memoire.chercher("ordonanceur", projet="Estran"))
    assert {t.souvenir.etage for t in trouves} == {E.PROJET, E.ARCHIVE}
    assert run(memoire.chercher("kubernetes", projet="Estran")) == []
    assert run(memoire.chercher("francais", projet="Estran"))[0].souvenir.etage is E.TRANSPROJET
    seulement = run(memoire.chercher("ordonnanceur", etages=[E.ARCHIVE]))
    assert [t.souvenir.etage for t in seulement] == [E.ARCHIVE]


def test_ef_mem_03_recherche_par_le_sens(base: Path) -> None:
    m = MemoireSQLite(base, embedder=FauxEmbedder())
    try:
        run(m.ecrire(souvenir("Le minou dort sur le canapé.")))
        run(m.ecrire(souvenir("La voiture est au garage.")))
        trouves = run(m.chercher("chat"))  # aucun mot commun : seul le sens trouve
        assert [t.souvenir.contenu for t in trouves] == ["Le minou dort sur le canapé."]
    finally:
        m.fermer()


def test_revectoriser_apres_changement_de_modele(base: Path) -> None:
    sans = MemoireSQLite(base)
    run(sans.ecrire(souvenir("Un félin.")))
    sans.fermer()
    avec = MemoireSQLite(base, embedder=FauxEmbedder())
    try:
        assert run(avec.revectoriser()) == 1
        assert run(avec.revectoriser()) == 0
        assert run(avec.chercher("chat"))[0].souvenir.contenu == "Un félin."
    finally:
        avec.fermer()


def test_ef_mem_04_fusion_garde_les_sources(memoire: MemoireSQLite) -> None:
    a = run(
        memoire.ecrire(
            souvenir(
                "Tests avec pytest.",
                sources=[{"type": "carte", "id": "A"}],
                confiance=0.7,
                usages=2,
            )
        )
    )
    b = run(
        memoire.ecrire(
            souvenir(
                "On teste avec pytest.",
                sources=[{"type": "carte", "id": "B"}],
                confiance=0.9,
                usages=1,
            )
        )
    )
    fusion = run(memoire.fusionner([a.id, b.id]))
    assert fusion.contenu == "On teste avec pytest."  # la plus sûre
    assert fusion.sources == [{"type": "carte", "id": "A"}, {"type": "carte", "id": "B"}]
    assert (fusion.confiance, fusion.usages) == (0.9, 3)
    for ancien in (a, b):
        lu = run(memoire.lire(ancien.id))
        assert lu is not None and (lu.statut, lu.remplace_par) == (S.FUSIONNE, fusion.id)
    assert [s.id for s in run(memoire.lister())] == [fusion.id]
    with pytest.raises(ErreurPermanente):
        run(memoire.fusionner([a.id]))


def test_ef_mem_05_conflit_sans_ecraser(memoire: MemoireSQLite) -> None:
    a = run(memoire.ecrire(souvenir("Base : SQLite.")))
    run(memoire.marquer_conflit(a.id, "contredit par une autre entrée"))
    lu = run(memoire.lire(a.id))
    assert lu is not None and (lu.statut, lu.contenu) == (S.A_VALIDER, "Base : SQLite.")
    assert run(memoire.chercher("sqlite")) == []  # hors injection tant que non validé
    assert len(run(memoire.chercher("sqlite", statuts=[S.A_VALIDER]))) == 1


def test_ef_mem_06_usage_compte(memoire: MemoireSQLite) -> None:
    a = run(memoire.ecrire(souvenir("x y z")))
    run(memoire.noter_usage([a.id, a.id]))
    lu = run(memoire.lire(a.id))
    assert lu is not None and lu.usages == 1 and lu.dernier_usage is not None


def test_ef_mem_07_modifier_supprimer_exporter(memoire: MemoireSQLite) -> None:
    a = run(memoire.ecrire(souvenir("Ancien texte")))
    b = run(memoire.ecrire(souvenir("À jeter")))
    modifie = run(memoire.modifier(a.id, {"contenu": "Nouveau texte", "confiance": 0.5}))
    assert (modifie.contenu, modifie.confiance) == ("Nouveau texte", 0.5)
    with pytest.raises(ErreurPermanente):
        run(memoire.modifier(a.id, {"etage": "archive"}))
    with pytest.raises(ErreurPermanente):
        run(memoire.modifier(a.id, {"confiance": 2}))
    run(memoire.supprimer(b.id))
    assert run(memoire.lire(b.id)) is None
    assert [s.id for s in run(memoire.exporter())] == [a.id]


def test_ef_mem_08_memoire_propre_a_chaque_agent(tmp_path: Path) -> None:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["a", "b"])
    ma, mb = MemoireSQLite(d.agent_db("a")), MemoireSQLite(d.agent_db("b"))
    try:
        run(ma.ecrire(souvenir("Secret de l'agent A", E.TRANSPROJET)))
        assert run(mb.chercher("secret")) == [] and run(mb.exporter()) == []
    finally:
        ma.fermer()
        mb.fermer()


# --- Bible -----------------------------------------------------------------------------------


def decision(enonce: str, **champs: Any) -> EntreeBible:
    return EntreeBible(projet="Estran", enonce=enonce, **champs)


def test_ef_bib_02_decision_complete(bible: BibleSQLite) -> None:
    e = run(
        bible.ajouter(
            decision(
                "Python 3.12",
                carte="C1",
                alternatives=["Rust", "Go"],
                justification="écosystème IA",
                auteur="proprietaire",
            )
        )
    )
    lu = run(bible.lire(e.id))
    assert lu == e and lu.date is not None and lu.statut is StatutEntreeBible.ACTIVE
    assert (lu.carte, lu.alternatives, lu.auteur) == ("C1", ["Rust", "Go"], "proprietaire")


def test_ef_bib_03_action_unique_et_masquee(bible: BibleSQLite) -> None:
    action = EntreeBible(
        projet="Estran",
        nature=NatureEntreeBible.ACTION,
        enonce="Envoi",
        details={
            "outil": "courriel",
            "cle": "B-1-0-abc",
            "parametres": {"jeton": "ghp_" + "a" * 36},
            "statut": "faite",
        },
    )
    premiere = run(bible.ajouter(action))
    assert run(bible.ajouter(action)).id == premiere.id
    assert "ghp_" not in str(premiere.details["parametres"])
    assert len(run(bible.lister("Estran", nature=NatureEntreeBible.ACTION))) == 1


def test_ef_bib_04_remplacer_sans_effacer(bible: BibleSQLite) -> None:
    ancienne = run(bible.ajouter(decision("Base SQLite")))
    nouvelle = run(bible.remplacer(ancienne.id, decision("Base PostgreSQL")))
    lue = run(bible.lire(ancienne.id))
    assert lue is not None
    assert (lue.statut, lue.remplacee_par) == (StatutEntreeBible.REMPLACEE, nouvelle.id)
    assert nouvelle.cible == ancienne.id
    assert [e.enonce for e in run(bible.chercher("Estran", "base"))] == ["Base PostgreSQL"]
    assert len(run(bible.chercher("Estran", "base", actives_seulement=False))) == 2
    with pytest.raises(ErreurPermanente):
        run(bible.remplacer(ancienne.id, decision("Base MySQL")))
    with pytest.raises(ErreurPermanente):
        run(bible.remplacer(nouvelle.id, EntreeBible(projet="Autre", enonce="x")))


def test_ef_bib_06_annoter_et_annuler_sont_des_entrees(bible: BibleSQLite) -> None:
    e = run(bible.ajouter(decision("Licence MIT")))
    note = run(bible.annoter(e.id, "Vérifier les dépendances.", "proprietaire"))
    annulation = run(bible.annuler(e.id, "Apache 2.0 retenue", "proprietaire"))
    assert (note.nature, note.cible) == (NatureEntreeBible.NOTE, e.id)
    assert annulation.enonce.startswith("Annulation")
    lue = run(bible.lire(e.id))
    assert lue is not None and lue.statut is StatutEntreeBible.ANNULEE
    assert len(run(bible.lister("Estran"))) == 3


def test_ef_bib_05_export_markdown(bible: BibleSQLite) -> None:
    a = run(bible.ajouter(decision("Python", alternatives=["Rust"], justification="IA")))
    run(bible.remplacer(a.id, decision("Python 3.12")))
    run(bible.annoter(a.id, "précisé", "proprietaire"))
    run(
        bible.ajouter(
            EntreeBible(
                projet="Estran",
                nature=NatureEntreeBible.ACTION,
                enonce="Action",
                details={"outil": "git", "statut": "faite"},
            )
        )
    )
    texte = run(bible.exporter_markdown("Estran"))
    assert texte.startswith("# Bible du projet Estran")
    assert "## Décisions" in texte and "## Actions" in texte
    assert "statut : remplacée" in texte and "Alternatives écartées : Rust" in texte
    assert "Outil : `git`" in texte and "précisé" in texte
    assert run(bible.exporter_markdown("Vide")).count("Aucune.") == 2


# --- Journal de curation ---------------------------------------------------------------------


def element(contenu: str = "x", confiance: float = 0.4) -> ElementCuration:
    return ElementCuration(
        destination=DestinationCuration.PROJET, contenu=contenu, confiance=confiance
    )


def test_file_de_validation(journal: JournalCurationSQLite) -> None:
    d = run(
        journal.soumettre(
            DemandeValidation(projet="Estran", motif="conflit", element=element(), concernees=["A"])
        )
    )
    assert [x.id for x in run(journal.demandes())] == [d.id]
    conclue = run(journal.conclure(d.id, StatutValidation.ACCEPTEE, "ok"))
    assert conclue.statut is StatutValidation.ACCEPTEE and conclue.conclue_le is not None
    assert run(journal.demandes()) == []
    assert len(run(journal.demandes(None))) == 1
    with pytest.raises(ErreurPermanente):
        run(journal.conclure(d.id, StatutValidation.REJETEE))


def test_deltas_differes(journal: JournalCurationSQLite) -> None:
    i = run(journal.differer({"boucle": "B1", "resultat": "r"}, "panne"))
    assert run(journal.differer({"boucle": "B1", "resultat": "r"}, "encore")) == i
    assert run(journal.deltas_differes()) == [(i, {"boucle": "B1", "resultat": "r"})]
    run(journal.retirer_delta(i))
    assert run(journal.deltas_differes()) == []


def test_trace_des_ecritures(journal: JournalCurationSQLite) -> None:
    e = run(
        journal.tracer(
            EcritureCuration(boucle="B1", cible="souvenir", id_cible="S1", operation="ecrit")
        )
    )
    assert run(journal.ecritures("B1")) == [e]
    assert run(journal.marquer_annulee(e.id)).annulee
    assert run(journal.ecritures("B2")) == []

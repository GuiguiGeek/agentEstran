"""Kanban SQLite : contrat, machine d'états en base, dépendances et verrous (étape 1.2)."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Coroutine, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.chargeur import charger, verifier_compatibilite
from estran.core.ordonnanceur import Ordonnanceur
from estran.interfaces import (
    CONTRATS,
    CarteIntrouvable,
    ConflitConcurrent,
    DependanceCyclique,
    ErreurPermanente,
    Kanban,
    TransitionInterdite,
)
from estran.interfaces.types import Acteur, Carte, EtatCarte, ModeValidation
from estran.modules.kanban import KanbanSQLite
from estran.persistance import Base, DossierDonnees, initialiser, migrer, revenir

E = EtatCarte
AGENT = "principal"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Horloge:
    def __init__(self) -> None:
        self.a = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.a

    def avancer(self, secondes: float) -> None:
        self.a += timedelta(seconds=secondes)


@pytest.fixture
def chemin(tmp_path: Path) -> Path:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    return dossier.agent_db(AGENT)


@pytest.fixture
def horloge() -> Horloge:
    return Horloge()


@pytest.fixture
def kanban(chemin: Path, horloge: Horloge) -> Iterator[KanbanSQLite]:
    k = KanbanSQLite(chemin, horloge=horloge)
    yield k
    k.fermer()


def creer(k: KanbanSQLite, titre: str, **champs: Any) -> str:
    return run(k.creer(Carte(projet=champs.pop("projet", "Estran"), titre=titre, **champs)))


def amener_en_validation(k: KanbanSQLite, titre: str = "t", **champs: Any) -> str:
    id_carte = creer(k, titre, **champs)
    prise = run(k.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.id == id_carte
    run(k.transitionner(id_carte, E.EN_VALIDATION, acteur=Acteur.AGENT, agent=AGENT))
    return id_carte


# --- Contrat ------------------------------------------------------------------------------


def test_respecte_le_contrat_kanban(kanban: KanbanSQLite) -> None:
    assert isinstance(kanban, Kanban)
    verifier_compatibilite(CONTRATS["Kanban"], KanbanSQLite)


def test_declare_comme_module() -> None:
    assert charger("kanban.sqlite", CONTRATS["Kanban"]) is KanbanSQLite


# --- Création et lecture (EF-KAN-03, 04) --------------------------------------------------


def test_ef_kan_03_une_carte_porte_tous_ses_champs(kanban: KanbanSQLite) -> None:
    echeance = datetime(2026, 12, 31, tzinfo=UTC)
    parent = creer(kanban, "Lot 1")
    requise = creer(kanban, "Persistance")
    id_carte = creer(
        kanban, "Kanban", description="Machine d'états", priorite=1, niveau="expert",
        budget=2.5, echeance=echeance, criteres=["tests verts"], auteur="principal",
        agent=AGENT, parent=parent, dependances=[requise],
    )  # fmt: skip
    carte = run(kanban.lire(id_carte))
    assert carte.projet == "Estran"
    assert (carte.titre, carte.description, carte.priorite) == ("Kanban", "Machine d'états", 1)
    assert (carte.niveau, carte.budget, carte.echeance) == ("expert", 2.5, echeance)
    assert carte.criteres == ["tests verts"]
    assert (carte.auteur, carte.agent, carte.parent) == ("principal", AGENT, parent)
    assert carte.dependances == [requise]
    assert carte.etat is E.A_FAIRE
    assert carte.mode_validation is ModeValidation.HUMAIN  # Défaut du niveau expert.


def test_une_carte_nait_a_faire(kanban: KanbanSQLite) -> None:
    with pytest.raises(TransitionInterdite):
        creer(kanban, "x", etat=E.EN_COURS)


def test_priorite_hors_bornes_refusee() -> None:
    with pytest.raises(ValueError, match="priorite"):
        Carte(projet="p", titre="x", priorite=6)


def test_ef_kan_04_cartes_filles(kanban: KanbanSQLite) -> None:
    parent = creer(kanban, "Plan")
    fille = creer(kanban, "Étape", parent=parent, auteur=AGENT)
    assert run(kanban.lire(fille)).parent == parent
    with pytest.raises(CarteIntrouvable):
        creer(kanban, "Orpheline", parent="01INEXISTANT0000000000000")


def test_carte_introuvable(kanban: KanbanSQLite) -> None:
    with pytest.raises(CarteIntrouvable):
        run(kanban.lire("absente"))


def test_lister_par_projet_et_etat_trie_par_priorite(kanban: KanbanSQLite) -> None:
    b = creer(kanban, "b", priorite=3)
    a = creer(kanban, "a", priorite=1)
    autre = creer(kanban, "autre", projet="Autre")
    run(kanban.transitionner(b, E.BLOQUE))
    assert [c.id for c in run(kanban.lister())] == [a, b, autre]
    assert [c.id for c in run(kanban.lister(projet="Estran"))] == [a, b]
    assert [c.id for c in run(kanban.lister(etat=E.BLOQUE))] == [b]


# --- Modification et ordre (EF-KAN-05) ----------------------------------------------------


def test_ef_kan_05_modifier(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    avant = run(kanban.lire(id_carte))
    apres = run(kanban.modifier(id_carte, {"titre": "y", "priorite": 2, "niveau": "leger"}))
    assert (apres.titre, apres.priorite, apres.niveau) == ("y", 2, "leger")
    assert apres.revision == avant.revision + 1
    with pytest.raises(ErreurPermanente, match="non modifiables"):
        run(kanban.modifier(id_carte, {"etat": "termine"}))
    with pytest.raises(ValueError, match="priorite"):
        run(kanban.modifier(id_carte, {"priorite": 9}))


def test_l_agent_ne_modifie_que_sous_verrou(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    with pytest.raises(ConflitConcurrent):
        run(kanban.modifier(id_carte, {"niveau": "expert"}, acteur=Acteur.AGENT, agent=AGENT))
    run(kanban.prendre_prochaine(AGENT, 60))
    carte = run(kanban.modifier(id_carte, {"niveau": "expert"}, acteur=Acteur.AGENT, agent=AGENT))
    assert carte.niveau == "expert"


def test_ef_kan_05_reordonner(kanban: KanbanSQLite) -> None:
    a, b, c = (creer(kanban, t) for t in "abc")
    assert [x.id for x in run(kanban.lister())] == [a, b, c]
    run(kanban.reordonner([c, a, b]))
    assert [x.id for x in run(kanban.lister())] == [c, a, b]
    d = creer(kanban, "d")
    assert [x.id for x in run(kanban.lister())][-1] == d
    with pytest.raises(ErreurPermanente):
        run(kanban.reordonner([a, a]))


def test_une_carte_finale_ne_se_modifie_plus(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    run(kanban.transitionner(id_carte, E.ANNULE, motif="inutile"))
    assert run(kanban.lire(id_carte)).motif == "inutile"
    with pytest.raises(TransitionInterdite):
        run(kanban.modifier(id_carte, {"titre": "y"}))
    with pytest.raises(TransitionInterdite):
        run(kanban.transitionner(id_carte, E.A_FAIRE))


# --- Dépendances (EF-KAN-07, graphe acyclique) --------------------------------------------


def test_dependances_acycliques(kanban: KanbanSQLite) -> None:
    a, b, c = (creer(kanban, t) for t in "abc")
    run(kanban.ajouter_dependance(b, a))
    run(kanban.ajouter_dependance(c, b))
    run(kanban.ajouter_dependance(c, b))  # Idempotent.
    with pytest.raises(DependanceCyclique):
        run(kanban.ajouter_dependance(a, c))
    with pytest.raises(DependanceCyclique):
        run(kanban.ajouter_dependance(a, a))
    assert run(kanban.lire(c)).dependances == [b]
    run(kanban.retirer_dependance(c, b))
    run(kanban.ajouter_dependance(a, c))  # Plus de cycle une fois l'arête retirée.


def test_ef_kan_07_pas_de_demarrage_avant_les_dependances(kanban: KanbanSQLite) -> None:
    requise = creer(kanban, "requise", priorite=5)
    dependante = creer(kanban, "dépendante", priorite=1, dependances=[requise])
    prise = run(kanban.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.id == requise  # La plus prioritaire attend.
    assert run(kanban.prendre_prochaine("autre", 60)) is None
    run(kanban.transitionner(requise, E.EN_VALIDATION, acteur=Acteur.AGENT, agent=AGENT))
    run(kanban.conclure_validation(requise, AGENT, valide=True))
    prise = run(kanban.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.id == dependante


def test_une_carte_demarree_n_attend_pas_une_carte_non_terminee(kanban: KanbanSQLite) -> None:
    en_cours = creer(kanban, "en cours", priorite=1)
    autre = creer(kanban, "autre")
    run(kanban.prendre_prochaine(AGENT, 60))
    with pytest.raises(TransitionInterdite, match="déjà démarré"):
        run(kanban.ajouter_dependance(en_cours, autre))


# --- Transitions -------------------------------------------------------------------------


def test_prise_de_carte_par_priorite_puis_rang(kanban: KanbanSQLite) -> None:
    basse = creer(kanban, "basse", priorite=4)
    haute_2 = creer(kanban, "haute 2", priorite=2)
    haute_1 = creer(kanban, "haute 1", priorite=2)
    run(kanban.reordonner([haute_1, haute_2, basse]))
    ordre = []
    while (carte := run(kanban.prendre_prochaine(AGENT, 60))) is not None:
        assert carte.etat is E.EN_COURS and carte.verrou_agent == AGENT
        ordre.append(carte.id)
        run(kanban.transitionner(carte.id, E.BLOQUE, acteur=Acteur.AGENT, agent=AGENT))
    assert ordre == [haute_1, haute_2, basse]


def test_ef_kan_06_terminer_seulement_par_verdict(kanban: KanbanSQLite) -> None:
    id_carte = amener_en_validation(kanban)
    with pytest.raises(TransitionInterdite, match="conclure_validation"):
        run(kanban.transitionner(id_carte, E.TERMINE, acteur=Acteur.AGENT, agent=AGENT))
    carte = run(kanban.conclure_validation(id_carte, AGENT, valide=True, motif="tests verts"))
    assert carte.etat is E.TERMINE
    assert carte.verrou_agent is None


def test_verdict_hors_validation_refuse(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    with pytest.raises(TransitionInterdite):
        run(kanban.conclure_validation(id_carte, AGENT, valide=True))


def test_ef_rout_05_06_escalades_puis_blocage(kanban: KanbanSQLite) -> None:
    id_carte = amener_en_validation(kanban, niveau="leger")
    niveaux = []
    for _ in range(2):
        carte = run(kanban.conclure_validation(id_carte, AGENT, valide=False, motif="faux"))
        assert carte.etat is E.EN_COURS and carte.motif == "faux"
        niveaux.append(carte.niveau)
        run(kanban.transitionner(id_carte, E.EN_VALIDATION, acteur=Acteur.AGENT, agent=AGENT))
    assert niveaux == ["standard", "expert"]
    carte = run(kanban.conclure_validation(id_carte, AGENT, valide=False, motif="encore"))
    assert carte.etat is E.BLOQUE and carte.nb_escalades == 3
    assert carte.motif is not None and carte.motif.startswith("Escalades épuisées")
    # Le propriétaire débloque : la carte repart avec un crédit d'escalades neuf.
    carte = run(kanban.transitionner(id_carte, E.A_FAIRE))
    assert carte.etat is E.A_FAIRE and carte.nb_escalades == 0


def test_attente_d_approbation(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    run(kanban.prendre_prochaine(AGENT, 60))
    carte = run(
        kanban.transitionner(id_carte, E.EN_ATTENTE_APPROBATION, acteur=Acteur.AGENT, agent=AGENT)
    )
    assert carte.verrou_agent is None  # L'attente humaine ne garde pas le verrou.
    assert run(kanban.prendre_prochaine(AGENT, 60)) is None
    carte = run(kanban.transitionner(id_carte, E.EN_COURS))  # Le propriétaire approuve.
    assert carte.etat is E.EN_COURS
    reprise = run(kanban.prendre_prochaine(AGENT, 60))
    assert reprise is not None and reprise.id == id_carte


def test_ef_kan_05_bloquer_debloquer_annuler(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    assert run(kanban.transitionner(id_carte, E.BLOQUE, motif="attendre")).etat is E.BLOQUE
    assert run(kanban.prendre_prochaine(AGENT, 60)) is None
    with pytest.raises(TransitionInterdite):
        run(kanban.transitionner(id_carte, E.A_FAIRE, acteur=Acteur.AGENT, agent=AGENT))
    assert run(kanban.transitionner(id_carte, E.A_FAIRE)).etat is E.A_FAIRE
    run(kanban.prendre_prochaine(AGENT, 60))
    carte = run(kanban.transitionner(id_carte, E.ANNULE))
    assert carte.etat is E.ANNULE and carte.verrou_agent is None


# --- Verrous et baux (ET-BUS-07) ----------------------------------------------------------


def test_et_bus_07_verrou_exclusif_et_bail(kanban: KanbanSQLite, horloge: Horloge) -> None:
    id_carte = creer(kanban, "x")
    assert run(kanban.verrouiller(id_carte, "a", 60))
    assert not run(kanban.verrouiller(id_carte, "b", 60))
    horloge.avancer(30)
    assert run(kanban.verrouiller(id_carte, "a", 60))  # Renouvellement.
    horloge.avancer(59)
    assert not run(kanban.verrouiller(id_carte, "b", 60))
    horloge.avancer(2)  # Bail expiré : la carte est libre.
    assert run(kanban.verrouiller(id_carte, "b", 60))
    run(kanban.liberer(id_carte, "a"))  # Sans effet : « a » ne tient plus le verrou.
    assert run(kanban.lire(id_carte)).verrou_agent == "b"
    run(kanban.liberer(id_carte, "b"))
    assert run(kanban.lire(id_carte)).verrou_agent is None
    with pytest.raises(CarteIntrouvable):
        run(kanban.verrouiller("absente", "a", 60))


def test_l_agent_n_agit_pas_sans_verrou(kanban: KanbanSQLite, horloge: Horloge) -> None:
    id_carte = creer(kanban, "x")
    run(kanban.prendre_prochaine(AGENT, 60))
    with pytest.raises(ConflitConcurrent):
        run(kanban.transitionner(id_carte, E.EN_VALIDATION, acteur=Acteur.AGENT, agent="autre"))
    horloge.avancer(61)
    with pytest.raises(ConflitConcurrent):
        run(kanban.transitionner(id_carte, E.EN_VALIDATION, acteur=Acteur.AGENT, agent=AGENT))


def test_cu_12_reprise_prioritaire_apres_bail_expire(
    kanban: KanbanSQLite, horloge: Horloge
) -> None:
    en_cours = creer(kanban, "en cours", priorite=5)
    urgente = creer(kanban, "urgente", priorite=1, dependances=[en_cours])
    creer(kanban, "autre", priorite=2)
    prise = run(kanban.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.id != urgente
    premiere = prise.id
    assert run(kanban.prendre_prochaine(AGENT, 60)) is not None  # « autre ».
    # Panne : les baux expirent, l'agent redémarre et reprend d'abord ses cartes en cours.
    horloge.avancer(120)
    reprise = run(kanban.prendre_prochaine(AGENT, 60))
    assert reprise is not None and reprise.etat is E.EN_COURS
    assert reprise.id == premiere


# EF-KAN-01 : chaque agent a son propre kanban (dans son agent.db).
def test_carte_assignee_a_un_autre_agent_ignoree(kanban: KanbanSQLite) -> None:
    creer(kanban, "pour b", agent="b")
    assert run(kanban.prendre_prochaine("a", 60)) is None
    prise = run(kanban.prendre_prochaine("b", 60))
    assert prise is not None and prise.agent == "b"


def test_mise_a_jour_conditionnelle_detecte_une_ecriture_concurrente(
    chemin: Path, kanban: KanbanSQLite
) -> None:
    id_carte = creer(kanban, "x")
    ligne = kanban._dans_transaction(kanban._ligne, id_carte)
    # Un autre processus écrit entre la lecture et l'écriture.
    with closing(sqlite3.connect(chemin)) as c:
        c.execute("UPDATE carte SET revision = revision + 1 WHERE id = ?", (id_carte,))
        c.commit()
    with pytest.raises(ConflitConcurrent):
        kanban._dans_transaction(lambda s: kanban._ecrire(s, ligne, titre="y"))


def test_et_bus_07_deux_processus_ne_prennent_jamais_la_meme_carte(chemin: Path) -> None:
    preparation = KanbanSQLite(chemin)
    for i in range(30):
        creer(preparation, f"carte {i}")
    preparation.fermer()

    prises: dict[str, list[str]] = {}
    erreurs: list[BaseException] = []

    def travailleur(nom: str) -> None:
        k = KanbanSQLite(chemin)
        prises[nom] = []
        try:
            while (carte := run(k.prendre_prochaine(nom, 600))) is not None:
                prises[nom].append(carte.id)
        except BaseException as erreur:
            erreurs.append(erreur)
        finally:
            k.fermer()

    fils = [threading.Thread(target=travailleur, args=(f"agent-{i}",)) for i in range(4)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert erreurs == []
    toutes = [id_carte for ids in prises.values() for id_carte in ids]
    assert len(toutes) == 30
    assert len(set(toutes)) == 30


# --- Ordonnanceur et migration ------------------------------------------------------------


def test_ordonnanceur(kanban: KanbanSQLite) -> None:
    id_carte = creer(kanban, "x")
    ordonnanceur = Ordonnanceur(kanban, AGENT, bail_s=60)
    carte = run(ordonnanceur.prochaine_carte())
    assert carte is not None and carte.id == id_carte
    assert run(ordonnanceur.renouveler_bail(id_carte))
    # L'agent ne reprend pas la carte qu'il tient déjà : il n'y a rien d'autre à faire.
    assert run(ordonnanceur.prochaine_carte()) is None


def test_migration_0002_conserve_les_cartes_de_l_etape_1_1(tmp_path: Path) -> None:
    chemin = tmp_path / "agent.db"
    migrer(chemin, Base.AGENT, cible="0001")
    with closing(sqlite3.connect(chemin)) as c:
        c.execute(
            "INSERT INTO projet VALUES ('Estran', 'actif', '[]', 'P', "
            "'2026-12-08T00:00:00.000000Z', '2026-12-08T00:00:00.000000Z', 1)"
        )
        c.execute(
            "INSERT INTO carte (id, projet_id, titre, description, priorite, etat, criteres,"
            " mode_validation, nb_escalades, revision, cree_le, modifie_le, version_schema)"
            " VALUES ('C', 'P', 'ancienne', '', 3, 'a_faire', '[]', 'auto', 0, 0,"
            " '2026-12-08T00:00:00.000000Z', '2026-12-08T00:00:00.000000Z', 1)"
        )
        c.commit()
    assert migrer(chemin, Base.AGENT, cible="0002").actuelle == "0002"
    migrer(chemin, Base.AGENT)  # colonnes des migrations suivantes (épopée, ADR 0093)
    k = KanbanSQLite(chemin)
    try:
        carte = run(k.lire("C"))
    finally:
        k.fermer()
    assert carte.mode_validation is ModeValidation.AUTO_EVALUATION
    assert (carte.auteur, carte.rang, carte.agent) == ("proprietaire", 0, None)
    assert revenir(chemin, Base.AGENT, "0001").actuelle == "0001"
    with closing(sqlite3.connect(chemin)) as c:
        assert c.execute("SELECT mode_validation FROM carte").fetchone() == ("auto",)


def test_ef_pla_03_echeance_la_plus_proche_d_abord_a_priorite_egale(
    kanban: KanbanSQLite,
) -> None:
    from datetime import UTC, datetime, timedelta

    t = datetime(2026, 12, 9, tzinfo=UTC)
    sans = creer(kanban, "sans échéance", priorite=2)
    tard = creer(kanban, "tard", priorite=2, echeance=t + timedelta(days=3))
    tot = creer(kanban, "tôt", priorite=2, echeance=t + timedelta(hours=2))
    urgente = creer(kanban, "priorité 1", priorite=1)
    ordre = []
    while (carte := run(kanban.prendre_prochaine(AGENT, 60))) is not None:
        ordre.append(carte.id)
        run(kanban.transitionner(carte.id, E.BLOQUE, acteur=Acteur.AGENT, agent=AGENT))
    assert ordre == [urgente, tot, tard, sans]


# --- Opérations ajoutées en 0.3.0 (recherche proactive, ADR 0033) ---------------------------


def test_eligible_sans_verrouiller(kanban: KanbanSQLite, horloge: Horloge) -> None:
    assert not run(kanban.eligible(AGENT))
    premiere = creer(kanban, "première")
    seconde = creer(kanban, "seconde")
    run(kanban.ajouter_dependance(seconde, premiere))
    assert run(kanban.eligible(AGENT))
    assert run(kanban.eligible(AGENT, projet="Autre")) is False
    assert run(kanban.lire(premiere)).verrou_agent is None  # rien n'est pris
    assert creer(kanban, "pour un autre", agent="autre")
    prise = run(kanban.prendre_prochaine(AGENT, 60))
    assert prise is not None and prise.id == premiere
    # La seconde attend la première ; la carte d'un autre agent ne compte pas.
    assert not run(kanban.eligible(AGENT))
    horloge.avancer(61)  # bail expiré : la carte est à reprendre
    assert run(kanban.eligible(AGENT))


def test_consigner_rapport_termine_et_proposition_bloquee(kanban: KanbanSQLite) -> None:
    rapport = run(kanban.consigner(
        Carte(projet="Estran", titre="Rapport", etat=E.TERMINE, motif="fait"), AGENT
    ))  # fmt: skip
    proposition = run(kanban.consigner(
        Carte(projet="Estran", titre="Idée", etat=E.BLOQUE, parent=rapport, motif="à valider"),
        AGENT,
    ))  # fmt: skip
    lu = run(kanban.lire(rapport))
    assert (lu.etat, lu.auteur, lu.motif) == (E.TERMINE, AGENT, "fait")
    idee = run(kanban.lire(proposition))
    assert (idee.etat, idee.parent, idee.motif) == (E.BLOQUE, rapport, "à valider")
    assert not run(kanban.eligible(AGENT))
    # Le propriétaire accepte la proposition en la débloquant : elle devient éligible.
    run(kanban.transitionner(proposition, E.A_FAIRE))
    assert run(kanban.eligible(AGENT))
    with pytest.raises(TransitionInterdite):
        run(kanban.transitionner(rapport, E.A_FAIRE))


@pytest.mark.parametrize("etat", [E.A_FAIRE, E.EN_COURS, E.EN_VALIDATION, E.ANNULE])
def test_consigner_refuse_les_autres_etats(kanban: KanbanSQLite, etat: EtatCarte) -> None:
    with pytest.raises(TransitionInterdite):
        run(kanban.consigner(Carte(projet="Estran", titre="x", etat=etat), AGENT))
    autre = creer(kanban, "autre")
    with pytest.raises(TransitionInterdite):
        run(kanban.consigner(
            Carte(projet="Estran", titre="y", etat=E.BLOQUE, dependances=[autre]), AGENT
        ))  # fmt: skip


def test_ef_vis_09_chaque_changement_d_etat_est_journalise(
    kanban: KanbanSQLite, chemin: Path, horloge: Horloge
) -> None:
    """Le flux cumulé par état lit l'historique des transitions (ADR 0048)."""
    id_carte = amener_en_validation(kanban)
    horloge.avancer(30)
    run(kanban.conclure_validation(id_carte, AGENT, valide=True))
    run(kanban.modifier(creer(kanban, "autre"), {"titre": "renommée"}))
    with closing(sqlite3.connect(chemin)) as c:
        lignes = c.execute(
            "SELECT de, vers, le FROM transition_carte WHERE carte_id = ? ORDER BY le, rowid",
            (id_carte,),
        ).fetchall()
        total = c.execute("SELECT COUNT(*) FROM transition_carte").fetchone()[0]
    assert [(de, vers) for de, vers, _ in lignes] == [
        (None, "a_faire"),
        ("a_faire", "en_cours"),
        ("en_cours", "en_validation"),
        ("en_validation", "termine"),
    ]
    assert lignes[-1][2] == "2026-12-08T20:00:30.000000Z"
    # Une modification sans changement d'état n'ajoute rien : naissance de « autre » seule.
    assert total == 5

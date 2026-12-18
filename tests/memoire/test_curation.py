"""Curateur, file de validation, injection du bloc projet et outil de rappel (lot 2)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.config import ConfigMemoire
from estran.core.curation import CONSIGNES_CURATEUR, CurateurModele, Curation, lire_elements
from estran.core.evenements import BusEvenements, definir_bus
from estran.core.memoire import InjecteurContexte, OutilRappel, priorite
from estran.core.registre_modeles import Role
from estran.interfaces import Curateur, ErreurPermanente, Outil
from estran.interfaces.types import (
    Carte,
    DestinationCuration,
    ElementCuration,
    EntreeBible,
    EtageMemoire,
    NatureEntreeBible,
    Souvenir,
    SouvenirTrouve,
    StatutEntreeBible,
    StatutSouvenir,
    StatutValidation,
)
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.modules.telemetrie import PuitsMemoire
from estran.persistance import DossierDonnees, initialiser

D = DestinationCuration
E = EtageMemoire
S = StatutSouvenir


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


@dataclass
class Magasins:
    memoire: MemoireSQLite
    bible: BibleSQLite
    journal: JournalCurationSQLite


@pytest.fixture
def m(tmp_path: Path) -> Iterator[Magasins]:
    d = DossierDonnees(tmp_path / "donnees")
    initialiser(d, ["principal"])
    base = d.agent_db("principal")
    magasins = Magasins(MemoireSQLite(base), BibleSQLite(base), JournalCurationSQLite(base))
    yield magasins
    for x in (magasins.memoire, magasins.bible, magasins.journal):
        x.fermer()


@pytest.fixture
def puits() -> Iterator[PuitsMemoire]:
    p = PuitsMemoire()
    nouveau = BusEvenements()
    nouveau.brancher(p)
    ancien = definir_bus(nouveau)
    yield p
    definir_bus(ancien)


class FauxCurateur:
    def __init__(self, elements: list[ElementCuration] | Exception) -> None:
        self.elements = elements
        self.appels: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []

    async def proposer(
        self, delta: dict[str, Any], voisins: Sequence[dict[str, Any]] = ()
    ) -> list[ElementCuration]:
        self.appels.append((delta, list(voisins)))
        if isinstance(self.elements, Exception):
            raise self.elements
        return self.elements


def el(destination: D, contenu: str, confiance: float = 0.9, **champs: Any) -> ElementCuration:
    return ElementCuration(destination=destination, contenu=contenu, confiance=confiance, **champs)


def delta(**champs: Any) -> dict[str, Any]:
    return {
        "boucle": "B1",
        "carte": "C1",
        "projet": "Estran",
        "titre": "Choisir la base",
        "resultat": "PostgreSQL retenu.",
        "actions": [],
        **champs,
    }


def curation(m: Magasins, curateur: Any, **config: Any) -> Curation:
    # Ces essais portent sur le rangement ; l'exigence de preuves a les siens (ADR 0095).
    config.setdefault("preuves_exigees", [])
    return Curation(
        curateur, m.memoire, m.bible, m.journal, ConfigMemoire(**config), agent="principal"
    )


# --- Lecture de la réponse du modèle --------------------------------------------------------


def test_lire_elements_tolere_le_bruit() -> None:
    """EF-CUR-02 : liste structurée (destination, confiance, justification)."""
    texte = (
        "Voici :\n```json\n["
        '{"destination": "projet", "contenu": "A", "confiance": 1.4},'
        '{"destination": "inconnue", "contenu": "B", "confiance": 0.5},'
        '{"destination": "transprojet", "contenu": "", "confiance": 0.5},'
        '{"destination": "rien", "contenu": "", "confiance": 0},'
        '"pas un objet",'
        '{"destination": "bible", "contenu": "C", "confiance": "0.7", "contredit": "X",'
        ' "justification": "choix acté"}'
        "]\n```"
    )
    elements = lire_elements(texte)
    assert [(e.destination, e.contenu, e.confiance) for e in elements] == [
        (D.PROJET, "A", 1.0),
        (D.RIEN, "", 0.0),
        (D.BIBLE, "C", 0.7),
    ]
    assert elements[2].contredit == []
    assert elements[2].justification == "choix acté"
    assert {d.value for d in D} >= {"bible", "projet", "transprojet", "competence", "rien"}
    with pytest.raises(ErreurPermanente):
        lire_elements("Je ne sais pas.")


def test_curateur_modele_appelle_le_role_curateur() -> None:
    """EF-CUR-01 : le modèle du rôle « curateur » examine le delta de la boucle."""

    @dataclass
    class Reponse:
        contenu: str

    @dataclass
    class Resultat:
        reponse: Reponse

    class Faux:
        def __init__(self) -> None:
            self.recus: list[Any] = []

        async def generer_pour_role(self, role: Role, messages: Any, **_: Any) -> Resultat:
            self.recus.append((role, messages))
            return Resultat(Reponse('[{"destination": "projet", "contenu": "x", "confiance": 1}]'))

    faux = Faux()
    curateur = CurateurModele(faux, "principal")
    assert isinstance(curateur, Curateur)
    elements = run(curateur.proposer(delta(), [{"id": "S1", "type": "projet", "contenu": "y"}]))
    assert [e.contenu for e in elements] == ["x"]
    role, messages = faux.recus[0]
    assert role is Role.CURATEUR and messages[0].contenu == CONSIGNES_CURATEUR
    assert "<delta>" in messages[1].contenu and '"S1"' in messages[1].contenu


# --- Rangement -------------------------------------------------------------------------------


def test_ef_cur_03_ecriture_directe_et_trace(m: Magasins, puits: PuitsMemoire) -> None:
    c = curation(
        m,
        FauxCurateur(
            [
                el(D.PROJET, "Le projet vise PostgreSQL 16."),
                el(D.TRANSPROJET, "Guillaume veut des PR en français."),
                el(D.RIEN, ""),
            ]
        ),
    )
    ecritures = run(c.traiter(delta()))
    assert ecritures is not None
    assert [(e.cible, e.operation) for e in ecritures] == [("souvenir", "ecrit")] * 2
    projet, trans = (run(m.memoire.lire(e.id_cible)) for e in ecritures)
    assert projet is not None and (projet.etage, projet.projet) == (E.PROJET, "Estran")
    assert projet.sources == [{"type": "boucle", "id": "B1"}, {"type": "carte", "id": "C1"}]
    assert trans is not None and (trans.etage, trans.projet) == (E.TRANSPROJET, None)
    assert run(m.journal.ecritures("B1")) == list(reversed(ecritures))
    noms = [e.nom for e in puits.evenements]
    assert noms.count("curation.ecriture") == 2


def test_ef_cur_03_confiance_faible_en_validation(m: Magasins) -> None:
    c = curation(m, FauxCurateur([el(D.PROJET, "Peut-être Redis.", confiance=0.4)]))
    run(c.traiter(delta()))
    (demande,) = run(m.journal.demandes())
    assert demande.motif == "confiance_faible" and demande.souvenir is not None
    s = run(m.memoire.lire(demande.souvenir))
    assert s is not None and s.statut is S.A_VALIDER
    run(c.accepter(demande.id))
    s = run(m.memoire.lire(demande.souvenir))
    assert s is not None and s.statut is S.ACTIF


def test_ef_mem_05_contradiction_en_validation_sans_ecraser(m: Magasins) -> None:
    ancien = run(
        m.memoire.ecrire(Souvenir(etage=E.PROJET, projet="Estran", contenu="La base est SQLite."))
    )
    curateur = FauxCurateur([el(D.PROJET, "La base est PostgreSQL.", contredit=[ancien.id])])
    c = curation(m, curateur)
    run(c.traiter(delta(resultat="La base est PostgreSQL.")))
    # Le curateur a vu l'entrée proche.
    assert any(v["id"] == ancien.id for v in curateur.appels[0][1])
    (demande,) = run(m.journal.demandes())
    assert (demande.motif, demande.concernees) == ("conflit", [ancien.id])
    lu = run(m.memoire.lire(ancien.id))
    assert lu is not None and lu.statut is S.ACTIF  # rien n'est écrasé
    run(c.accepter(demande.id, "oui"))
    lu = run(m.memoire.lire(ancien.id))
    assert lu is not None and (lu.statut, lu.remplace_par) == (S.REMPLACE, demande.souvenir)
    assert run(m.journal.lire_demande(demande.id)).statut is StatutValidation.ACCEPTEE  # type: ignore[union-attr]


def test_rejet_annule_la_proposition(m: Magasins) -> None:
    c = curation(m, FauxCurateur([el(D.PROJET, "Douteux.", confiance=0.1)]))
    run(c.traiter(delta()))
    (demande,) = run(m.journal.demandes())
    run(c.rejeter(demande.id))
    s = run(m.memoire.lire(demande.souvenir or ""))
    assert s is not None and s.statut is S.ANNULE
    with pytest.raises(ErreurPermanente):
        run(c.accepter(demande.id))


def test_ef_mem_04_doublon_fusionne(m: Magasins) -> None:
    ancien = run(
        m.memoire.ecrire(
            Souvenir(
                etage=E.PROJET,
                projet="Estran",
                contenu="Tests : pytest.",
                sources=[{"type": "carte", "id": "C0"}],
            )
        )
    )
    c = curation(
        m, FauxCurateur([el(D.PROJET, "Les tests passent par pytest.", doublon_de=[ancien.id])])
    )
    (ecriture,) = run(c.traiter(delta())) or []
    assert ecriture.operation == "fusionne"
    fusion = run(m.memoire.lire(ecriture.id_cible))
    assert fusion is not None and fusion.contenu == "Les tests passent par pytest."
    assert {"type": "carte", "id": "C0"} in fusion.sources
    assert {"type": "boucle", "id": "B1"} in fusion.sources
    # EF-CUR-05 : annuler la fusion rend l'entrée d'origine active.
    run(c.annuler_ecriture(ecriture.id))
    lu = run(m.memoire.lire(ancien.id))
    assert lu is not None and lu.statut is S.ACTIF
    assert run(m.memoire.lire(fusion.id)).statut is S.ANNULE  # type: ignore[union-attr]


def test_ef_bib_decision_et_remplacement(m: Magasins) -> None:
    ancienne = run(m.bible.ajouter(EntreeBible(projet="Estran", enonce="Base : SQLite.")))
    c = curation(
        m,
        FauxCurateur(
            [
                el(
                    D.BIBLE,
                    "Base : PostgreSQL.",
                    alternatives=["SQLite"],
                    justification="concurrence",
                    contredit=[ancienne.id],
                )
            ]
        ),
    )
    (ecriture,) = run(c.traiter(delta())) or []
    assert (ecriture.cible, ecriture.operation) == ("bible", "remplace")
    nouvelle = run(m.bible.lire(ecriture.id_cible))
    assert nouvelle is not None and nouvelle.alternatives == ["SQLite"]
    lue = run(m.bible.lire(ancienne.id))
    assert lue is not None and lue.statut is StatutEntreeBible.REMPLACEE
    run(c.annuler_ecriture(ecriture.id))
    assert run(m.bible.lire(nouvelle.id)).statut is StatutEntreeBible.ANNULEE  # type: ignore[union-attr]
    run(c.annuler_ecriture(ecriture.id))  # deux fois : sans effet


def test_decision_peu_sure_puis_acceptee(m: Magasins) -> None:
    c = curation(m, FauxCurateur([el(D.BIBLE, "Cache Redis.", confiance=0.3)]))
    run(c.traiter(delta()))
    assert run(m.bible.lister("Estran")) == []
    (demande,) = run(m.journal.demandes())
    run(c.accepter(demande.id))
    (entree,) = run(m.bible.lister("Estran"))
    assert (entree.enonce, entree.auteur) == ("Cache Redis.", "proprietaire")


def test_ef_cur_04_competence_proposee(m: Magasins) -> None:
    c = curation(m, FauxCurateur([el(D.COMPETENCE, "1. Lire\n2. Écrire")]))
    run(c.traiter(delta()))
    (demande,) = run(m.journal.demandes())
    assert demande.motif == "competence"


def test_ef_bib_03_actions_consignees_une_fois(m: Magasins) -> None:
    actions = [
        {"outil": "lire", "statut": "faite", "risque": "lecture", "cle_idempotence": "k0"},
        {
            "outil": "courriel",
            "statut": "faite",
            "risque": "externe",
            "cle_idempotence": "k1",
            "parametres": {"a": "x"},
            "approbation": "proprietaire",
        },
        {"outil": "deployer", "statut": "prevue", "risque": "externe", "cle_idempotence": "k2"},
    ]
    c = curation(m, FauxCurateur([]))
    run(c.traiter(delta(actions=actions)))
    run(c.traiter(delta(actions=actions)))
    (action,) = run(m.bible.lister("Estran", nature=NatureEntreeBible.ACTION))
    assert action.details["outil"] == "courriel"
    assert action.details["approbation"] == "proprietaire"


def test_ef_bib_01_une_bible_par_projet_decisions_et_actions_externes(m: Magasins) -> None:
    externe = {"outil": "courriel", "statut": "faite", "risque": "externe",
               "cle_idempotence": "k9"}  # fmt: skip
    c = curation(m, FauxCurateur([el(D.BIBLE, "Base : SQLite.")]))
    run(c.traiter(delta(projet="Alpha", boucle="B1", actions=[externe])))
    c = curation(m, FauxCurateur([el(D.BIBLE, "Interface : web.")]))
    run(c.traiter(delta(projet="Beta", boucle="B2")))
    alpha = run(m.bible.lister("Alpha"))
    assert {(e.nature, e.enonce if e.nature is NatureEntreeBible.DECISION else e.details["outil"])
            for e in alpha} == {(NatureEntreeBible.DECISION, "Base : SQLite."),
                                (NatureEntreeBible.ACTION, "courriel")}  # fmt: skip
    (beta,) = run(m.bible.lister("Beta"))
    assert beta.enonce == "Interface : web."


def test_ef_cur_06_echec_differe_puis_repris(m: Magasins, puits: PuitsMemoire) -> None:
    curateur = FauxCurateur(RuntimeError("modèle indisponible"))
    c = curation(m, curateur)
    assert run(c.traiter(delta())) is None  # ne lève pas
    assert len(run(m.journal.deltas_differes())) == 1
    assert any(e.nom == "curation.echec" for e in puits.evenements)
    curateur.elements = [el(D.PROJET, "Repris.")]
    # La curation suivante reprend d'abord le delta en attente.
    run(c.traiter(delta(boucle="B2")))
    assert run(m.journal.deltas_differes()) == []
    assert len(run(m.memoire.lister())) == 2


# --- Injection du bloc projet ---------------------------------------------------------------


def carte(**champs: Any) -> Carte:
    return Carte(projet="Estran", titre="Configurer la base de données", **champs)


def test_ef_mem_02_bloc_projet_dans_le_budget(m: Magasins) -> None:
    run(
        m.bible.ajouter(
            EntreeBible(
                projet="Estran",
                enonce="La base de données est SQLite.",
                justification="zéro serveur",
            )
        )
    )
    run(m.bible.ajouter(EntreeBible(projet="Autre", enonce="Base de données Oracle.")))
    utile = run(
        m.memoire.ecrire(
            Souvenir(
                etage=E.PROJET, projet="Estran", contenu="La base de données vit dans agent.db."
            )
        )
    )
    run(m.memoire.ecrire(Souvenir(etage=E.TRANSPROJET, contenu="Répondre en français.")))
    run(m.memoire.ecrire(Souvenir(etage=E.PROJET, projet="Autre", contenu="Base de données x")))
    injecteur = InjecteurContexte(m.memoire, m.bible)
    bloc = run(injecteur(carte()))
    assert bloc is not None
    assert "SQLite" in bloc and "zéro serveur" in bloc and "Oracle" not in bloc
    assert "agent.db" in bloc and "Répondre en français." in bloc and "x" not in bloc.split()
    assert run(m.memoire.lire(utile.id)).usages == 1  # type: ignore[union-attr]

    serre = InjecteurContexte(m.memoire, m.bible, ConfigMemoire(budget_injection_tokens=20))
    petit = run(serre(carte())) or ""
    assert len(petit) < len(bloc)
    assert (
        run(InjecteurContexte(m.memoire, None, ConfigMemoire(budget_injection_tokens=0))(carte()))
        is None
    )


def test_ef_mem_06_decroissance_sans_suppression() -> None:
    maintenant = datetime(2026, 12, 8, tzinfo=UTC)

    def t(jours: float, usages: int = 0) -> SouvenirTrouve:
        s = Souvenir(
            etage=E.PROJET,
            projet="p",
            contenu="c",
            usages=usages,
            cree_le=maintenant - timedelta(days=jours),
        )
        return SouvenirTrouve(souvenir=s, score=1.0)

    recent, vieux = priorite(t(0), maintenant, 30), priorite(t(30), maintenant, 30)
    assert vieux == pytest.approx(recent / 2)
    assert priorite(t(30, usages=5), maintenant, 30) > vieux
    assert priorite(t(3650), maintenant, 30) > 0


# --- Outil de rappel -------------------------------------------------------------------------


def test_ef_mem_03_outil_rappel(m: Magasins) -> None:
    archive = run(
        m.memoire.ecrire(
            Souvenir(
                etage=E.ARCHIVE, projet="Estran", contenu="Résultat d'outil : 42 fichiers indexés."
            )
        )
    )
    run(m.bible.ajouter(EntreeBible(projet="Estran", enonce="Indexer chaque nuit.")))
    outil = OutilRappel(m.memoire, m.bible)
    assert isinstance(outil, Outil)
    assert outil.decrire()["categories"] == ["lecture"]
    ctx = {"projet": "Estran"}
    texte = run(outil.executer({"requete": "fichiers indexés"}, ctx))
    assert archive.id in texte and "archive" in texte
    assert "Indexer chaque nuit." in run(
        outil.executer({"requete": "indexer", "etage": "bible"}, ctx)
    )
    assert "42 fichiers" in run(outil.executer({"identifiant": f"archive:{archive.id}"}, ctx))
    assert run(outil.executer({"identifiant": archive.id}, {"projet": "Autre"})).startswith(
        "Aucune"
    )
    assert run(outil.executer({}, ctx)).startswith("Erreur")
    assert run(outil.executer({"requete": "x", "etage": "?"}, ctx)).startswith("Erreur")
    assert json.dumps(outil.decrire())  # sérialisable

"""Spans, imbrication, contexte et instrumentation automatique (ET-CTR-04, ET-OBS-01)."""

import asyncio
from collections.abc import Iterator
from typing import Protocol

import pytest

from estran.core import evenements as ev
from estran.core.evenements import (
    BusEvenements,
    attributs_appel_modele,
    contexte,
    instrumenter,
    signaler,
    span,
    tracer,
)
from estran.core.masquage import Masqueur
from estran.interfaces import PuitsEvenements
from estran.interfaces.types import Evenement, StatutEvenement
from estran.modules.telemetrie import PuitsMemoire


@pytest.fixture
def puits() -> Iterator[PuitsMemoire]:
    memoire = PuitsMemoire()
    bus = BusEvenements(Masqueur(["valeur-secrete-123"]))
    bus.brancher(memoire)
    ancien = ev.definir_bus(bus)
    yield memoire
    ev.definir_bus(ancien)


def _par_nom(puits: PuitsMemoire) -> dict[str, Evenement]:
    return {e.nom: e for e in puits.evenements}


def test_span_emis_a_la_cloture_avec_duree(puits: PuitsMemoire) -> None:
    with span("boucle.executer", carte="c1") as s:
        s.definir(resultat="ok")
    (e,) = puits.evenements
    assert e.module == "boucle"
    assert e.statut is StatutEvenement.OK
    assert e.attributs == {"carte": "c1", "resultat": "ok"}
    assert e.fin is not None and e.duree_ms is not None and e.duree_ms >= 0
    assert len(e.id_trace) == 32 and len(e.id_span) == 16


def test_nom_module_point_operation_obligatoire() -> None:
    with pytest.raises(ValueError, match="module"), span("sans_module"):
        pass


def test_module_explicite_prefixe_le_nom(puits: PuitsMemoire) -> None:
    with span("lire", module="kanban"):
        pass
    assert puits.noms() == ["kanban.lire"]


def test_ef_mon_02_trace_imbriquee_boucle_tour_appel(puits: PuitsMemoire) -> None:
    with span("boucle.executer"), span("boucle.tour"):
        with span("modeles.appel"):
            pass
        signaler("outils.refus", motif="interdit")
    spans = _par_nom(puits)
    boucle, tour = spans["boucle.executer"], spans["boucle.tour"]
    assert boucle.id_parent is None
    assert tour.id_parent == boucle.id_span
    assert spans["modeles.appel"].id_parent == tour.id_span
    ponctuel = spans["outils.refus"]
    assert ponctuel.id_parent == tour.id_span and ponctuel.fin == ponctuel.debut
    assert {e.id_trace for e in puits.evenements} == {boucle.id_trace}


def test_deux_boucles_successives_deux_traces(puits: PuitsMemoire) -> None:
    with span("boucle.executer"):
        pass
    with span("boucle.executer"):
        pass
    assert len({e.id_trace for e in puits.evenements}) == 2


def test_attributs_de_contexte_recopies(puits: PuitsMemoire) -> None:
    with contexte(agent="principal", projet="p1"), contexte(boucle="b7", tour=1):
        with span("boucle.tour"):
            pass
        with contexte(tour=None), span("boucle.cloture"):
            pass
    spans = _par_nom(puits)
    assert spans["boucle.tour"].attributs == {
        "agent": "principal",
        "projet": "p1",
        "boucle": "b7",
        "tour": 1,
    }
    assert "tour" not in spans["boucle.cloture"].attributs
    with span("hors.contexte"):
        pass
    assert _par_nom(puits)["hors.contexte"].attributs == {}


def test_erreur_notee_puis_propagee(puits: PuitsMemoire) -> None:
    with pytest.raises(KeyError), span("rag.chercher"):
        raise KeyError("absent")
    (e,) = puits.evenements
    assert e.statut is StatutEvenement.ERREUR
    assert e.attributs["erreur.type"] == "KeyError"
    assert "absent" in e.attributs["erreur.message"]


def test_secrets_masques_avant_les_puits(puits: PuitsMemoire) -> None:
    with pytest.raises(RuntimeError), span("modeles.appel", entete="Bearer abcdefghijklmnop1234"):
        raise RuntimeError("refus pour valeur-secrete-123")
    (e,) = puits.evenements
    assert "valeur-secrete-123" not in e.attributs["erreur.message"]
    assert "abcdefghijklmnop1234" not in e.attributs["entete"]


def test_ef_mon_03_un_puits_en_panne_ne_gene_pas_l_appelant(puits: PuitsMemoire) -> None:
    class Casse:
        def recevoir(self, evenement: Evenement) -> None:
            raise OSError("disque plein")

        async def vider(self) -> None:
            raise OSError("disque plein")

    bus = ev.bus()
    bus.brancher(Casse())
    with span("boucle.executer"):
        pass
    asyncio.run(bus.vider())
    assert bus.erreurs_puits == 2
    assert puits.noms() == ["boucle.executer"]


def test_annulation_asyncio(puits: PuitsMemoire) -> None:
    @tracer("outils.attendre")
    async def attendre() -> None:
        await asyncio.sleep(10)

    async def scenario() -> None:
        tache = asyncio.create_task(attendre())
        await asyncio.sleep(0)
        tache.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tache

    asyncio.run(scenario())
    assert puits.evenements[0].statut is StatutEvenement.ANNULE


def test_tracer_fonctions_et_coroutines(puits: PuitsMemoire) -> None:
    @tracer()
    def additionner(a: int, b: int) -> int:
        return a + b

    @tracer("memoire.chercher")
    async def chercher(requete: str) -> list[str]:
        with span("rag.fusion"):
            return [requete]

    assert additionner(1, 2) == 3
    assert additionner.__name__ == "additionner"
    with span("boucle.tour"):
        assert asyncio.run(chercher("x")) == ["x"]
    spans = _par_nom(puits)
    assert "test_evenements.additionner" in spans
    assert spans["rag.fusion"].id_parent == spans["memoire.chercher"].id_span


def test_contexte_propage_aux_taches_asyncio(puits: PuitsMemoire) -> None:
    async def sous_tache() -> None:
        with span("outils.executer"):
            await asyncio.sleep(0)

    async def tour() -> None:
        with contexte(agent="a1"), span("boucle.tour"):
            await asyncio.gather(sous_tache(), sous_tache())

    asyncio.run(tour())
    tour_span = _par_nom(puits)["boucle.tour"]
    enfants = [e for e in puits.evenements if e.nom == "outils.executer"]
    assert len(enfants) == 2
    assert all(e.id_parent == tour_span.id_span for e in enfants)
    assert all(e.attributs["agent"] == "a1" for e in enfants)


def test_generateurs_laisses_tels_quels() -> None:
    def generer() -> Iterator[int]:
        yield 1

    assert tracer("x.y")(generer) is generer


class ContratEssai(Protocol):
    async def lire(self, cle: str) -> str: ...

    def ecrire(self, cle: str, valeur: str) -> None: ...


class ImplementationEssai:
    def __init__(self) -> None:
        self.donnees: dict[str, str] = {}
        self.reglage = 1

    async def lire(self, cle: str) -> str:
        return self.donnees[cle]

    def ecrire(self, cle: str, valeur: str) -> None:
        self.donnees[cle] = valeur

    def interne(self) -> str:
        return "non tracé"


def test_et_ctr_04_instrumentation_sans_code_dans_l_implementation(puits: PuitsMemoire) -> None:
    impl = instrumenter(ImplementationEssai(), ContratEssai, module="stockage")
    impl.ecrire("a", "1")
    assert asyncio.run(impl.lire("a")) == "1"
    assert impl.interne() == "non tracé"
    assert impl.reglage == 1
    impl.reglage = 2
    assert ev.cible_instrumentee(impl).reglage == 2
    with pytest.raises(KeyError):
        asyncio.run(impl.lire("absent"))
    assert puits.noms() == ["stockage.ecrire", "stockage.lire", "stockage.lire"]
    assert puits.evenements[-1].statut is StatutEvenement.ERREUR


def test_module_par_defaut_nom_du_contrat(puits: PuitsMemoire) -> None:
    instrumenter(ImplementationEssai(), ContratEssai).ecrire("a", "1")
    assert puits.noms() == ["contratessai.ecrire"]


def test_un_puits_ne_s_instrumente_pas() -> None:
    with pytest.raises(ValueError, match="puits"):
        instrumenter(PuitsMemoire(), PuitsEvenements)


def test_attributs_genai() -> None:
    attributs = attributs_appel_modele(
        modele="claude-sonnet", fournisseur="anthropic", tokens_entree=10, cout=0.01
    )
    assert attributs == {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "anthropic",
        "gen_ai.request.model": "claude-sonnet",
        "gen_ai.usage.input_tokens": 10,
        "estran.cout": 0.01,
    }


def test_sans_puits_rien_n_est_fait() -> None:
    bus = BusEvenements()
    ancien = ev.definir_bus(bus)
    try:
        with span("boucle.executer"):
            pass
    finally:
        ev.definir_bus(ancien)
    assert bus.erreurs_puits == 0

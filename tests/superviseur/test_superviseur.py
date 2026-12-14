"""Superviseur : détection des crashs, relance à délai croissant, arrêt propre, configuration."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from estran.core.config import ConfigSuperviseur
from estran.core.evenements import BusEvenements, definir_bus
from estran.core.liaison import EtatAgent, TypeMessage
from estran.core.superviseur import PolitiqueRedemarrage, Superviseur
from estran.interfaces.types import Evenement
from estran.modules.telemetrie import PuitsMemoire

RAPIDE = ConfigSuperviseur(
    intervalle_battement_s=0.02,
    battement_max_s=0.2,
    delai_arret_s=1,
    redemarrage_initial_s=0.01,
    redemarrage_max_s=0.04,
    stabilite_s=60,
    surveillance_config_s=0.02,
)


class FauxProcessus:
    """Agent simulé : bat tant qu'il est « vivant », obéit (ou non) à l'ordre d'arrêt."""

    compteur = 0

    def __init__(self, *, bat: bool = True, obeit: bool = True) -> None:
        FauxProcessus.compteur += 1
        self.pid = FauxProcessus.compteur
        self.bat = bat
        self.obeit = obeit
        self.recus: list[dict[str, Any]] = []
        self.tue = False
        self._file: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._fin: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        self._battement = asyncio.create_task(self._battre())

    async def _battre(self) -> None:
        while self.bat:
            self.emettre({"type": "battement", "etat": "inactif"})
            await asyncio.sleep(0.02)

    def emettre(self, message: dict[str, Any]) -> None:
        self._file.put_nowait(message)

    def mourir(self, code: int) -> None:
        self.bat = False
        if not self._fin.done():
            self._fin.set_result(code)
            self._file.put_nowait(None)

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        while (message := await self._file.get()) is not None:
            yield message

    async def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
        self.recus.append({"type": type_.value, **champs})
        if type_ is TypeMessage.ARRETER and self.obeit:
            self.emettre({"type": "arrete"})
            self.mourir(0)

    async def attendre(self) -> int:
        return await self._fin

    def tuer(self) -> None:
        self.tue = True
        self.mourir(-9)


class FauxLanceur:
    def __init__(self, fabrique: Callable[[int], FauxProcessus] | None = None) -> None:
        self.lances: list[FauxProcessus] = []
        self._fabrique = fabrique or (lambda _rang: FauxProcessus())

    async def lancer(self, agent: str) -> FauxProcessus:
        processus = self._fabrique(len(self.lances))
        self.lances.append(processus)
        return processus


async def jusqu_a(condition: Callable[[], bool], delai: float = 3.0) -> None:
    fin = asyncio.get_running_loop().time() + delai
    while not condition():
        assert asyncio.get_running_loop().time() < fin, "condition jamais atteinte"
        await asyncio.sleep(0.005)


def demarrer(sup: Superviseur) -> asyncio.Task[None]:
    return asyncio.create_task(sup.executer())


def nouveau(lanceur: FauxLanceur, **options: Any) -> Superviseur:
    options.setdefault("periode_verification_s", 0.01)
    return Superviseur(["alpha"], lanceur, RAPIDE, **options)


def test_politique_de_redemarrage_croissante_plafonnee_puis_remise_a_zero() -> None:
    p = PolitiqueRedemarrage(initial_s=1, maximum_s=8, stabilite_s=60)
    assert [p.delai(0) for _ in range(5)] == [1, 2, 4, 8, 8]
    assert p.delai(61) == 1  # a tourné assez longtemps : on repart du minimum
    assert p.delai(0) == 2


def test_et_arc_02_crash_detecte_et_agent_relance() -> None:
    async def scenario() -> tuple[Superviseur, FauxLanceur]:
        lanceur = FauxLanceur()
        sup = nouveau(lanceur)
        tache = demarrer(sup)
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)
        lanceur.lances[0].mourir(1)
        await jusqu_a(lambda: len(lanceur.lances) == 2)
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return sup, lanceur

    sup, _lanceur = asyncio.run(scenario())
    suivi = sup.etat.agents["alpha"]
    assert suivi.redemarrages == 1 and "code 1" in (suivi.derniere_erreur or "")
    assert suivi.etat is EtatAgent.ARRETE


def test_et_arc_02_agent_fige_sans_battement_est_tue_et_relance() -> None:
    async def scenario() -> tuple[Superviseur, FauxLanceur]:
        lanceur = FauxLanceur(lambda rang: FauxProcessus(bat=rang > 0))
        sup = nouveau(lanceur)
        tache = demarrer(sup)
        await jusqu_a(lambda: len(lanceur.lances) == 2)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return sup, lanceur

    sup, lanceur = asyncio.run(scenario())
    assert lanceur.lances[0].tue
    assert "battement" in (sup.etat.agents["alpha"].derniere_erreur or "")


def test_relances_successives_espacees() -> None:
    async def scenario() -> list[float | None]:
        delais: list[float | None] = []
        lanceur = FauxLanceur()
        sup = nouveau(lanceur)

        def noter(etat: Any) -> None:
            delais.append(etat["agents"]["alpha"]["prochaine_relance_s"])

        sup._publier = noter
        tache = demarrer(sup)
        for n in range(1, 5):
            await jusqu_a(lambda n=n: len(lanceur.lances) == n)
            lanceur.lances[-1].mourir(1)
        await jusqu_a(lambda: len(lanceur.lances) == 5)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return delais

    delais = [d for d in asyncio.run(scenario()) if d is not None]
    assert delais == [0.01, 0.02, 0.04, 0.04]


def test_et_arc_03_arret_propre_demande_aux_agents() -> None:
    async def scenario() -> FauxLanceur:
        lanceur = FauxLanceur()
        sup = nouveau(lanceur)
        tache = demarrer(sup)
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return lanceur

    lanceur = asyncio.run(scenario())
    (processus,) = lanceur.lances
    assert processus.recus == [{"type": "arreter", "delai_s": 1}]
    assert not processus.tue


def test_et_arc_03_agent_qui_n_obeit_pas_est_termine_de_force(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("estran.core.superviseur.MARGE_ARRET_S", 0.05)
    config = RAPIDE.model_copy(update={"delai_arret_s": 0.05, "battement_max_s": 5})

    async def scenario() -> FauxLanceur:
        lanceur = FauxLanceur(lambda _rang: FauxProcessus(obeit=False))
        sup = Superviseur(["alpha"], lanceur, config, periode_verification_s=0.01)
        tache = demarrer(sup)
        await jusqu_a(lambda: len(lanceur.lances) == 1)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return lanceur

    assert asyncio.run(scenario()).lances[0].tue


def test_suspension_par_coupe_circuit_visible_dans_l_etat() -> None:
    async def scenario() -> dict[str, Any]:
        lanceur = FauxLanceur()
        sup = nouveau(lanceur)
        tache = demarrer(sup)
        await jusqu_a(lambda: len(lanceur.lances) == 1)
        processus = lanceur.lances[0]
        processus.bat = False
        processus.emettre({"type": "suspendu", "motif": "Coupe-circuit : 3 appels identiques"})
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.SUSPENDU)
        etat = sup.etat.vers_dict()
        assert await sup.commander("alpha", TypeMessage.REPRENDRE)
        assert processus.recus[-1] == {"type": "reprendre"}
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return etat

    agent = asyncio.run(scenario())["agents"]["alpha"]
    assert agent["etat"] == "suspendu" and "Coupe-circuit" in agent["motif_suspension"]


def test_et_cfg_02_configuration_invalide_refusee_valide_transmise(tmp_path: Path) -> None:
    modeles = tmp_path / "modeles.yaml"
    modeles.write_text("ok\n", encoding="utf-8")
    estran = tmp_path / "estran.yaml"
    estran.write_text("version_format: 1\n", encoding="utf-8")

    def valider() -> None:
        if "erreur" in modeles.read_text(encoding="utf-8"):
            raise ValueError("modeles.yaml : fournisseur inconnu")

    async def scenario() -> tuple[Superviseur, FauxProcessus, list[dict[str, Any]]]:
        lanceur = FauxLanceur()
        sup = nouveau(
            lanceur,
            fichiers_a_chaud=[modeles],
            valider_config=valider,
            fichiers_redemarrage=[estran],
        )
        tache = demarrer(sup)
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)
        processus = lanceur.lances[0]
        modeles.write_text("erreur, plus longue\n", encoding="utf-8")
        await jusqu_a(lambda: sup.etat.config_erreur is not None)
        recus_apres_refus = list(processus.recus)
        modeles.write_text("corrigé, encore plus long\n", encoding="utf-8")
        await jusqu_a(lambda: sup.etat.config_erreur is None)
        processus.emettre({"type": "config", "statut": "appliquee"})
        estran.write_text("version_format: 1\nlangue: fr\n", encoding="utf-8")
        await jusqu_a(lambda: sup.etat.redemarrage_requis)
        await jusqu_a(lambda: sup.etat.agents["alpha"].config_agent == "appliquee")
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return sup, processus, recus_apres_refus

    sup, processus, recus_apres_refus = asyncio.run(scenario())
    assert recus_apres_refus == []  # rien n'est transmis tant que la config est invalide
    assert {"type": "recharger"} in processus.recus
    assert sup.etat.config_rechargee_le is not None


def test_la_telemetrie_des_agents_rejoint_le_bus_du_superviseur() -> None:
    puits = PuitsMemoire()
    bus = BusEvenements()
    bus.brancher(puits)
    ancien = definir_bus(bus)
    try:
        evenement = Evenement(module="boucle", nom="boucle.executer", debut=datetime.now(UTC))

        async def scenario() -> None:
            lanceur = FauxLanceur()
            sup = nouveau(lanceur)
            tache = demarrer(sup)
            await jusqu_a(lambda: len(lanceur.lances) == 1)
            lanceur.lances[0].emettre(
                {"type": "evenement", "evenement": evenement.model_dump(mode="json")}
            )
            await jusqu_a(lambda: any(e.nom == "boucle.executer" for e in puits.evenements))
            sup.arreter()
            await asyncio.wait_for(tache, 3)

        asyncio.run(scenario())
    finally:
        definir_bus(ancien)
    noms = [e.nom for e in puits.evenements]
    assert "superviseur.demarrage" in noms and "superviseur.arret" in noms


def test_lancement_impossible_relance_plus_tard() -> None:
    class LanceurCapricieux(FauxLanceur):
        async def lancer(self, agent: str) -> FauxProcessus:
            if not self.lances and not getattr(self, "echoue", False):
                self.echoue = True
                raise OSError("exécutable introuvable")
            return await super().lancer(agent)

    async def scenario() -> Superviseur:
        lanceur = LanceurCapricieux()
        sup = nouveau(lanceur)
        tache = demarrer(sup)
        await jusqu_a(lambda: len(lanceur.lances) == 1)
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return sup

    suivi = asyncio.run(scenario()).etat.agents["alpha"]
    assert suivi.redemarrages == 1 and "introuvable" in (suivi.derniere_erreur or "")


def test_agents_crees_suspendus_et_retires_a_chaud() -> None:
    """EF-AGT-05 : le superviseur suit la liste des agents sans toucher aux autres."""
    voulus: dict[str, Any] = {"agents": ["alpha"], "suspendus": {}}

    async def scenario() -> tuple[Superviseur, FauxLanceur]:
        lanceur = FauxLanceur()
        sup = Superviseur(
            ["alpha", "gamma"], lanceur, RAPIDE, periode_verification_s=0.01,
            agents_voulus=lambda: (list(voulus["agents"]), dict(voulus["suspendus"])),
        )  # fmt: skip
        tache = demarrer(sup)
        await jusqu_a(lambda: sup.etat.agents.get("alpha") is not None
                      and sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)  # fmt: skip
        assert "gamma" not in sup.etat.agents  # ni voulu ni suspendu : retiré de l'état
        premier = lanceur.lances[0]

        voulus["agents"] = ["alpha", "beta"]
        await jusqu_a(lambda: "beta" in sup.etat.agents
                      and sup.etat.agents["beta"].etat is EtatAgent.INACTIF)  # fmt: skip

        voulus["agents"] = ["beta"]
        voulus["suspendus"] = {"alpha": "Vacances"}
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.SUSPENDU)
        assert sup.etat.agents["alpha"].motif_suspension == "Vacances"
        assert {"type": "arreter", "delai_s": RAPIDE.delai_arret_s} in premier.recus
        assert sup.etat.agents["beta"].etat is EtatAgent.INACTIF  # pas touché (EF-AGT-03)

        voulus["agents"] = ["alpha", "beta"]
        voulus["suspendus"] = {}
        await jusqu_a(lambda: sup.etat.agents["alpha"].etat is EtatAgent.INACTIF)
        sup.arreter()
        await tache
        return sup, lanceur

    _sup, lanceur = asyncio.run(scenario())
    assert len(lanceur.lances) == 3  # alpha, beta, puis alpha repris


def test_reconcilier_arrete_agents_en_parallele() -> None:
    """Suspendre plusieurs agents les arrête simultanément, pas séquentiellement."""
    import time

    voulus: dict[str, Any] = {"agents": ["a1", "a2", "a3"], "suspendus": {}}

    class ProcessusLent(FauxProcessus):
        async def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
            if type_ is TypeMessage.ARRETER:
                await asyncio.sleep(0.15)
            await super().envoyer(type_, **champs)

    class LanceurLent(FauxLanceur):
        async def lancer(self, agent: str) -> FauxProcessus:
            p = ProcessusLent()
            self.lances.append(p)
            return p

    async def scenario() -> float:
        sup = Superviseur(
            ["a1", "a2", "a3"],
            LanceurLent(),
            RAPIDE,
            periode_verification_s=0.01,
            agents_voulus=lambda: (list(voulus["agents"]), dict(voulus["suspendus"])),
        )
        tache = demarrer(sup)
        await jusqu_a(
            lambda: all(
                sup.etat.agents.get(n) is not None
                and sup.etat.agents[n].etat is EtatAgent.INACTIF
                for n in ("a1", "a2", "a3")
            )
        )
        debut = time.monotonic()
        voulus["agents"] = []
        voulus["suspendus"] = {"a1": "s", "a2": "s", "a3": "s"}
        await sup.reconcilier()
        duree = time.monotonic() - debut
        sup.arreter()
        await asyncio.wait_for(tache, 3)
        return duree

    # 3 × 0.15 s en parallèle doit être bien inférieur à 0.40 s.
    assert asyncio.run(scenario()) < 0.40

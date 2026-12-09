"""Le travailleur lance la recherche proactive quand rien n'attend (EF-PRO-01, 03)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from estran.core.boucle import FileMessagesProprietaire, ResultatBoucle
from estran.core.config import ConfigSuperviseur
from estran.core.liaison import TypeMessage
from estran.core.travailleur import TravailleurAgent
from estran.interfaces.types import StatutBoucle

RAPIDE = ConfigSuperviseur(
    intervalle_battement_s=0.01, battement_max_s=1, attente_min_s=0.01, attente_max_s=0.04,
    delai_arret_s=1,
)  # fmt: skip


class FausseBoucle:
    def __init__(self, issues: list[ResultatBoucle | None] | None = None) -> None:
        self.messages = FileMessagesProprietaire()
        self.issues = list(issues or [])
        self.appels = 0

    async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None:
        self.appels += 1
        await asyncio.sleep(0)
        return self.issues.pop(0) if self.issues else None

    async def attendre_curations(self) -> None:
        return None


class FauxProactif:
    """Session qui dure jusqu'à son interruption (ou ``duree``), et rend « fait »."""

    def __init__(self, duree: float = 10, sessions_max: int = 1) -> None:
        self.duree = duree
        self.sessions_max = sessions_max
        self.lancees = 0
        self.en_cours = 0
        self.max_simultanees = 0
        self.interrompues = 0
        self.eligible = False

    async def lancer(self, interruption: asyncio.Event | None = None) -> object | None:
        if self.lancees >= self.sessions_max:
            return None
        self.lancees += 1
        self.en_cours += 1
        self.max_simultanees = max(self.max_simultanees, self.en_cours)
        try:
            assert interruption is not None
            try:
                await asyncio.wait_for(interruption.wait(), self.duree)
                self.interrompues += 1
            except TimeoutError:
                pass
            return "fait"
        finally:
            self.en_cours -= 1

    async def carte_eligible(self) -> bool:
        return self.eligible


def envois(_type: TypeMessage, **_champs: Any) -> None:
    return None


async def jusqu_a(condition: Callable[[], bool], delai: float = 2.0) -> None:
    fin = asyncio.get_running_loop().time() + delai
    while not condition():
        assert asyncio.get_running_loop().time() < fin, "condition jamais atteinte"
        await asyncio.sleep(0.005)


def demarrer(
    proactif: FauxProactif, boucle: FausseBoucle | None = None, simultanees: int = 1
) -> tuple[TravailleurAgent, FausseBoucle]:
    boucle = boucle or FausseBoucle()
    return (
        TravailleurAgent(boucle, envois, RAPIDE, simultanees=simultanees, proactif=proactif),
        boucle,
    )


def test_ef_pro_01_session_quand_aucune_carte_puis_message_l_interrompt() -> None:
    async def scenario() -> FauxProactif:
        proactif = FauxProactif()
        t, _ = demarrer(proactif)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: proactif.en_cours == 1)
        t.commande({"type": TypeMessage.MESSAGE.value, "texte": "Nouvelle demande"})
        await jusqu_a(lambda: proactif.interrompues == 1)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return proactif

    assert asyncio.run(scenario()).lancees == 1


def test_ef_pro_03_reveil_periodique_n_interrompt_que_si_une_carte_attend() -> None:
    async def scenario() -> FauxProactif:
        proactif = FauxProactif()
        t, _ = demarrer(proactif)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: proactif.en_cours == 1)
        t.commande({"type": TypeMessage.REVEILLER.value})  # battement de 5 min, rien de neuf
        await asyncio.sleep(0.05)
        assert proactif.interrompues == 0 and proactif.en_cours == 1
        proactif.eligible = True
        t.commande({"type": TypeMessage.REVEILLER.value})  # une carte vient d'arriver
        await jusqu_a(lambda: proactif.interrompues == 1)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return proactif

    asyncio.run(scenario())


def test_une_seule_session_a_la_fois_et_pas_pendant_une_carte() -> None:
    async def scenario() -> FauxProactif:
        proactif = FauxProactif(duree=0.1, sessions_max=2)
        issue = ResultatBoucle(StatutBoucle.TERMINEE, "c", "b")
        t, boucle = demarrer(proactif, FausseBoucle([issue]), simultanees=3)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: proactif.lancees == 2, delai=3)
        await jusqu_a(lambda: proactif.en_cours == 0)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        assert boucle.appels >= 2
        return proactif

    assert asyncio.run(scenario()).max_simultanees == 1


def test_arret_pendant_une_session_attend_son_rapport() -> None:
    async def scenario() -> FauxProactif:
        proactif = FauxProactif()
        t, _ = demarrer(proactif)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: proactif.en_cours == 1)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return proactif

    proactif = asyncio.run(scenario())
    assert proactif.interrompues == 1 and proactif.en_cours == 0


def test_sans_mode_proactif_rien_ne_change() -> None:
    t = TravailleurAgent(FausseBoucle(), envois, RAPIDE)
    assert asyncio.run(t._session_proactive()) is False


def test_ef_pro_03_reveil_local_d_une_delegation() -> None:
    async def scenario() -> FauxProactif:
        proactif = FauxProactif()
        t, _ = demarrer(proactif)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: proactif.en_cours == 1)
        proactif.eligible = True
        t.reveiller()  # carte déléguée par un autre agent (lot 6)
        await jusqu_a(lambda: proactif.interrompues == 1)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return proactif

    asyncio.run(scenario())

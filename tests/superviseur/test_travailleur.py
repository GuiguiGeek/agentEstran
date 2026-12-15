"""Côté agent de la supervision : battements, attente, suspension, rechargement, arrêt."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from estran.core.boucle import FileMessagesProprietaire, ResultatBoucle
from estran.core.config import ConfigSuperviseur
from estran.core.liaison import EtatAgent, TypeMessage
from estran.core.travailleur import TravailleurAgent
from estran.interfaces.types import StatutBoucle

RAPIDE = ConfigSuperviseur(
    intervalle_battement_s=0.01,
    battement_max_s=1,
    attente_min_s=0.01,
    attente_max_s=0.04,
    delai_arret_s=1,
)


def resultat(statut: StatutBoucle, **champs: Any) -> ResultatBoucle:
    return ResultatBoucle(statut, "carte", "boucle", **champs)


class FausseBoucle:
    """Rend les issues prévues, puis ``None`` (rien à faire)."""

    def __init__(self, issues: list[ResultatBoucle | None] | None = None, duree: float = 0):
        self.messages = FileMessagesProprietaire()
        self.issues = list(issues or [])
        self.duree = duree
        self.appels = 0
        self.annulee = False
        self.curations_attendues = False

    async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None:
        self.appels += 1
        try:
            await asyncio.sleep(self.duree)
        except asyncio.CancelledError:
            self.annulee = True
            raise
        return self.issues.pop(0) if self.issues else None

    async def attendre_curations(self) -> None:
        self.curations_attendues = True


class Envois:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def __call__(self, type_: TypeMessage, **champs: Any) -> None:
        self.messages.append({"type": type_.value, **champs})

    def de_type(self, type_: TypeMessage) -> list[dict[str, Any]]:
        return [m for m in self.messages if m["type"] == type_.value]


async def jusqu_a(condition: Callable[[], bool], delai: float = 2.0) -> None:
    fin = asyncio.get_running_loop().time() + delai
    while not condition():
        assert asyncio.get_running_loop().time() < fin, "condition jamais atteinte"
        await asyncio.sleep(0.005)


def test_battements_reguliers_puis_arret_propre() -> None:
    async def scenario() -> tuple[FausseBoucle, Envois]:
        boucle, envois = FausseBoucle(), Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: len(envois.de_type(TypeMessage.BATTEMENT)) >= 5)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return boucle, envois

    boucle, envois = asyncio.run(scenario())
    etats = {m["etat"] for m in envois.de_type(TypeMessage.BATTEMENT)}
    assert EtatAgent.INACTIF.value in etats
    assert envois.messages[-1]["type"] == TypeMessage.ARRETE.value
    assert boucle.curations_attendues


def test_rien_a_faire_espace_les_recherches_jusqu_au_plafond() -> None:
    t = TravailleurAgent(FausseBoucle(), Envois(), RAPIDE)
    attentes = [t._apres(None) for _ in range(5)]
    assert attentes == [0.01, 0.02, 0.04, 0.04, 0.04]
    # Une carte traitée remet l'attente au minimum.
    assert t._apres(resultat(StatutBoucle.TERMINEE)) == 0
    assert t._apres(None) == 0.01


def test_modeles_indisponibles_la_boucle_patiente_avant_de_relancer() -> None:
    t = TravailleurAgent(FausseBoucle(), Envois(), RAPIDE)
    assert t._apres(resultat(StatutBoucle.EN_COURS, motif="indisponibles")) == 0.01
    assert t._apres(resultat(StatutBoucle.EN_COURS)) == 0.02


def test_ef_hum_09_coupe_circuit_suspend_l_agent_jusqu_a_reprise() -> None:
    issues = [resultat(StatutBoucle.INTERROMPUE, motif="Coupe-circuit", coupe_circuit=True)]

    async def scenario() -> tuple[FausseBoucle, Envois, int]:
        boucle, envois = FausseBoucle(issues), Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: bool(envois.de_type(TypeMessage.SUSPENDU)))
        await asyncio.sleep(0.1)
        appels_suspendu = boucle.appels
        assert t.etat is EtatAgent.SUSPENDU
        t.commande({"type": "reprendre"})
        await jusqu_a(lambda: boucle.appels > appels_suspendu)
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return boucle, envois, appels_suspendu

    _boucle, envois, appels_suspendu = asyncio.run(scenario())
    assert appels_suspendu == 1  # aucune carte prise pendant la suspension
    assert envois.de_type(TypeMessage.SUSPENDU)[0]["motif"] == "Coupe-circuit"
    suspendus = [m for m in envois.de_type(TypeMessage.BATTEMENT) if m["etat"] == "suspendu"]
    assert suspendus and suspendus[0]["motif"] == "Coupe-circuit"


def test_une_interruption_sans_coupe_circuit_ne_suspend_pas() -> None:
    t = TravailleurAgent(FausseBoucle(), Envois(), RAPIDE)
    assert t._apres(resultat(StatutBoucle.INTERROMPUE, motif="Budget atteint")) == 0
    assert t.etat is not EtatAgent.SUSPENDU


def test_et_cfg_02_rechargement_applique_au_debut_de_la_boucle_suivante() -> None:
    journal: list[str] = []

    class BoucleJournal(FausseBoucle):
        async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None:
            journal.append("carte")
            await asyncio.sleep(0.05)
            return resultat(StatutBoucle.TERMINEE)

    async def recharger() -> None:
        journal.append("rechargement")

    async def scenario() -> Envois:
        envois = Envois()
        t = TravailleurAgent(BoucleJournal(), envois, RAPIDE, recharger=recharger)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: journal == ["carte"])
        t.commande({"type": "recharger"})  # pendant la carte : elle n'est pas interrompue
        await jusqu_a(lambda: len(journal) >= 3)
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return envois

    envois = asyncio.run(scenario())
    assert journal[:3] == ["carte", "rechargement", "carte"]
    assert envois.de_type(TypeMessage.CONFIG)[0]["statut"] == "appliquee"


def test_et_cfg_02_configuration_refusee_l_ancienne_reste_active() -> None:
    async def recharger() -> None:
        raise ValueError("modeles.yaml invalide")

    async def scenario() -> tuple[FausseBoucle, Envois]:
        boucle, envois = FausseBoucle(), Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE, recharger=recharger)
        tache = asyncio.create_task(t.executer())
        t.commande({"type": "recharger"})
        await jusqu_a(lambda: bool(envois.de_type(TypeMessage.CONFIG)))
        await jusqu_a(lambda: boucle.appels >= 2)  # l'agent continue de tourner
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return boucle, envois

    _, envois = asyncio.run(scenario())
    config = envois.de_type(TypeMessage.CONFIG)[0]
    assert config["statut"] == "refusee" and "invalide" in config["erreur"]


def test_et_arc_03_arret_attend_la_fin_du_tour_dans_le_delai() -> None:
    async def scenario() -> FausseBoucle:
        boucle = FausseBoucle([resultat(StatutBoucle.TERMINEE)], duree=0.2)
        t = TravailleurAgent(boucle, Envois(), RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels == 1)
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return boucle

    boucle = asyncio.run(scenario())
    assert not boucle.annulee and boucle.issues == []  # la carte est allée au bout


def test_et_arc_03_arret_hors_delai_interrompt_le_tour() -> None:
    async def scenario() -> FausseBoucle:
        boucle = FausseBoucle([resultat(StatutBoucle.TERMINEE)], duree=10)
        t = TravailleurAgent(boucle, Envois(), RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels == 1)
        t.commande({"type": "arreter", "delai_s": 0.05})
        await asyncio.wait_for(tache, 2)
        return boucle

    # Interrompre équivaut à un crash : la boucle reprendra de son dernier point de reprise.
    assert asyncio.run(scenario()).annulee


def test_actif_pendant_une_carte() -> None:
    async def scenario() -> Envois:
        boucle, envois = FausseBoucle([resultat(StatutBoucle.TERMINEE)], duree=0.1), Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels >= 2)
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return envois

    etats = [m["etat"] for m in asyncio.run(scenario()).de_type(TypeMessage.BATTEMENT)]
    assert "actif" in etats


def test_une_erreur_imprevue_ne_tue_pas_l_agent() -> None:
    class BoucleFragile(FausseBoucle):
        async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None:
            self.appels += 1
            if self.appels == 1:
                raise RuntimeError("base verrouillée")
            return None

    async def scenario() -> BoucleFragile:
        boucle = BoucleFragile()
        t = TravailleurAgent(boucle, Envois(), RAPIDE)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels >= 2)
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return boucle

    assert asyncio.run(scenario()).appels >= 2


def test_message_du_proprietaire_depose_dans_la_file() -> None:
    boucle = FausseBoucle()
    t = TravailleurAgent(boucle, Envois(), RAPIDE)
    t.commande({"type": "message", "texte": "Priorise le rapport."})
    assert boucle.messages.vider() == ["Priorise le rapport."]


def test_ef_pla_05_boucles_simultanees() -> None:
    """Deux boucles : deux cartes avancent en même temps, et l'agent reste « actif »."""

    async def scenario() -> tuple[int, int]:
        boucle = FausseBoucle([resultat(StatutBoucle.TERMINEE)] * 4, duree=0.1)
        envois = Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE, simultanees=2)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels >= 2)
        en_meme_temps = t._en_cours
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 3)
        return en_meme_temps, boucle.appels

    en_meme_temps, appels = asyncio.run(scenario())
    assert en_meme_temps == 2 and appels >= 2


def test_ef_pla_04_reveil_relance_la_recherche() -> None:
    async def scenario() -> int:
        lente = ConfigSuperviseur(
            intervalle_battement_s=0.01, battement_max_s=1, attente_min_s=5, attente_max_s=5,
            delai_arret_s=1,
        )  # fmt: skip
        boucle = FausseBoucle()
        t = TravailleurAgent(boucle, Envois(), lente)
        tache = asyncio.create_task(t.executer())
        await jusqu_a(lambda: boucle.appels >= 1)
        t.commande({"type": TypeMessage.REVEILLER.value})
        await jusqu_a(lambda: boucle.appels >= 2, delai=1)  # sans attendre les 5 s
        t.commande({"type": "arreter", "delai_s": 1})
        await asyncio.wait_for(tache, 2)
        return boucle.appels

    assert asyncio.run(scenario()) >= 2


def test_simultanees_une_carte_active_ne_passe_pas_inactif_ni_proactif() -> None:
    """Avec simultanees=2 et 1 seule carte, le 2e fil libre ne passe pas en INACTIF ni proactif."""

    class BoucleUneCarte(FausseBoucle):
        def __init__(self) -> None:
            super().__init__()
            self.en_cours = asyncio.Event()
            self.liberer = asyncio.Event()

        async def executer_une_carte(self, projet: str | None = None) -> ResultatBoucle | None:
            self.appels += 1
            if self.appels == 1:
                self.en_cours.set()
                await self.liberer.wait()
                return resultat(StatutBoucle.TERMINEE)
            return None

    class FauxProactif:
        def __init__(self) -> None:
            self.lancements = 0

        async def lancer(self, interruption: asyncio.Event | None = None) -> object | None:
            self.lancements += 1
            return object()

        async def carte_eligible(self) -> bool:
            return False

    async def scenario() -> tuple[list[str], int]:
        boucle = BoucleUneCarte()
        proactif = FauxProactif()
        envois = Envois()
        t = TravailleurAgent(boucle, envois, RAPIDE, simultanees=2, proactif=proactif)
        tache = asyncio.create_task(t.executer())
        await asyncio.wait_for(boucle.en_cours.wait(), 2)
        await jusqu_a(lambda: boucle.appels >= 3)
        etats_pendant = [
            m["etat"] for m in envois.de_type(TypeMessage.BATTEMENT) if boucle.appels >= 2
        ]
        lancements_pendant = proactif.lancements
        assert t.etat_publie is EtatAgent.ACTIF
        boucle.liberer.set()
        t.arreter()
        await asyncio.wait_for(tache, 2)
        return etats_pendant, lancements_pendant

    etats, lancements = asyncio.run(scenario())
    assert "actif" in etats
    assert lancements == 0


def test_agent_mutualise_embedder_et_moteur_rag(tmp_path: Any, monkeypatch: Any) -> None:
    """Un seul Embedder et un seul MoteurRag partagés dans assembler(), fermés dans fermer()."""
    from pathlib import Path

    from estran.core.config import ConfigEstran
    from estran.core.registre_modeles import charger_config_modeles
    from estran.modules.rag import pipeline as mod_pipeline
    from estran.modules.superviseur import agent as mod_agent
    from estran.persistance import DossierDonnees, initialiser

    racine = Path(__file__).resolve().parents[2]
    dossier = DossierDonnees(tmp_path)
    initialiser(dossier, ["principal"])

    embedders_crees: list[Any] = []
    moteurs_crees: list[Any] = []
    bases_fermees: list[bool] = []

    class FauxEmbedder:
        identifiant = "faux"
        dimension = 4

        def __init__(self) -> None:
            self.charges = 0

        def charger(self) -> None:
            self.charges += 1

        async def vectoriser(self, textes: Any, *, requete: bool = False) -> list[list[float]]:
            return [[0.0, 0.0, 0.0, 1.0] for _ in textes]

    class FausseBase:
        def fermer(self) -> None:
            bases_fermees.append(True)

    class FauxMoteurRag:
        def __init__(self, chemin: Path, embedder: Any) -> None:
            self.chemin = chemin
            self.embedder = embedder
            self.base = FausseBase()
            moteurs_crees.append(self)

        async def rechercher(self, *args: Any, **kwargs: Any) -> list[Any]:
            return []

        async def contexte(self, *args: Any, **kwargs: Any) -> str:
            return ""

        async def indexer(self, *args: Any, **kwargs: Any) -> Any:
            return None

    def faux_embedder(_dossier: DossierDonnees) -> FauxEmbedder:
        e = FauxEmbedder()
        embedders_crees.append(e)
        return e

    monkeypatch.setattr(mod_agent, "_embedder", faux_embedder)
    monkeypatch.setattr(mod_pipeline, "MoteurRag", FauxMoteurRag)

    assemble = mod_agent.assembler(
        "principal",
        dossier,
        ConfigEstran(),
        charger_config_modeles(racine / "config/modeles.yaml", racine / "config/roles.yaml"),
        bacs_disponibles=["restreint"],
    )
    try:
        # Un seul EmbedderONNX créé, et chercher_documents inscrit même sans rag.db existant.
        assert len(embedders_crees) == 1
        assert "chercher_documents" in assemble.boucle.noms_outils()
        assert assemble.rag is not None
        # Ouvrir le RAG via la fabrique ou surveillance_sources réutilise la même instance.
        m1 = assemble.rag()
        surv = mod_agent.surveillance_sources(
            dossier, "principal", tmp_path, ouvrir_rag=assemble.rag
        )
        m2 = surv.moteur()
        assert m1 is m2 and len(moteurs_crees) == 1
    finally:
        assemble.fermer()
    assert bases_fermees == [True]


def test_verifications_proactives_gardees_jusqu_a_leur_fin() -> None:
    """Issue 123 : chaque vérification lancée par un réveil reste référencée jusqu'au bout,
    même quand un second réveil arrive avant la fin de la première."""

    class ProactifLent:
        def __init__(self) -> None:
            self.liberer = asyncio.Event()
            self.appels = 0

        async def carte_eligible(self) -> bool:
            self.appels += 1
            await self.liberer.wait()
            return True

    async def scenario() -> None:
        proactif = ProactifLent()
        t = TravailleurAgent(FausseBoucle(), Envois(), RAPIDE, proactif=proactif)
        interruption = asyncio.Event()
        t._interruption_proactive = interruption
        t.commande({"type": TypeMessage.REVEILLER.value})
        t.commande({"type": TypeMessage.REVEILLER.value})
        assert len(t._verifications) == 2
        await jusqu_a(lambda: proactif.appels == 2)
        proactif.liberer.set()
        await jusqu_a(lambda: not t._verifications)
        assert interruption.is_set()

    asyncio.run(scenario())

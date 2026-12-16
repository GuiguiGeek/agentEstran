"""Sous-agents à contexte neuf (EF-COO-02, ET-BUS-08, ADR 0029)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import AsyncIterator, Coroutine, Sequence
from pathlib import Path
from typing import Any

import pytest

from estran.core.budgets import ConfigBudgets, GardienBudgets
from estran.core.config import ConfigEstran
from estran.core.multi_agents import ConfigAgents
from estran.core.outils import ConfigOutils
from estran.core.politique import ConfigPolitique
from estran.core.registre_modeles import EntreeModele, charger_config_modeles
from estran.core.sous_agents import (
    Episode,
    Mission,
    OutilSousAgent,
    PolitiqueSousAgent,
    StatutEpisode,
    plafond_mission,
    restreindre_outils,
)
from estran.interfaces.types import (
    Carte,
    Consommation,
    DecisionApprobation,
    Evaluation,
    MessageModele,
    ReponseModele,
)
from estran.modules.controle import RegistreConsommationSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.superviseur.sous_agent import (
    LanceurProcessus,
    dossier_mission,
    executer_mission,
)
from estran.persistance import DossierDonnees, initialiser

RACINE = Path(__file__).resolve().parents[2]


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def mission(**champs: Any) -> Mission:
    valeurs: dict[str, Any] = {
        "parent": "alpha", "titre": "Résumer", "consignes": "Résume le texte.",
        "plafond_cout": 0.2, "payeur": "alpha", "delai_s": 60,
    }  # fmt: skip
    valeurs.update(champs)
    return Mission(**valeurs)


# --- Règles pures ------------------------------------------------------------------------


def test_outils_restreints_jamais_elargis() -> None:
    parent = ["lire_fichier", "chercher_web", "deleguer", "rappel", "sous_agent"]
    assert restreindre_outils(parent, None) == (["chercher_web", "lire_fichier"], [])
    assert restreindre_outils(parent, ["lire_fichier"]) == (["lire_fichier"], [])
    # Ni un outil que le parent n'a pas, ni un outil de coordination ou de mémoire.
    assert restreindre_outils(parent, ["executer_commande", "deleguer"]) == (
        [], ["deleguer", "executer_commande"]
    )  # fmt: skip


def test_git_le_sous_agent_ne_publie_ni_n_integre_et_rend_sa_branche() -> None:
    # ADR 0094 : le sous-agent travaille sur une branche éphémère rendue au parent.
    parent = ["git_preparer", "git_etat", "git_enregistrer", "git_publier", "git_integrer"]
    assert restreindre_outils(parent, None)[0] == ["git_enregistrer", "git_etat", "git_preparer"]
    episode = Episode(
        mission="m1", statut=StatutEpisode.REUSSI,
        git=[{"depot": "projet", "branche": "estran/sa-m1", "commits": ["abc Écrit a.txt"],
              "fichiers": ["A\ta.txt"], "non_enregistre": False}],
    )  # fmt: skip
    assert episode.resume()["git"] == [{"depot": "projet", "branche": "estran/sa-m1", "commits": 1}]


def test_plafond_borne_par_la_config_et_le_reste_de_la_carte() -> None:
    assert plafond_mission(None, 0.5, None) == 0.5
    assert plafond_mission(2.0, 0.5, None) == 0.5
    assert plafond_mission(0.1, 0.5, None) == 0.1
    assert plafond_mission(None, 0.5, 0.05) == 0.05
    assert plafond_mission(None, 0.5, 0.0) == 0.0


class PolitiqueFixe:
    def __init__(self, decision: DecisionApprobation) -> None:
        self.decision = decision

    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Evaluation:
        return Evaluation(decision=self.decision, motif="règle")

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        return outil != "interdit_au_parent"


def test_un_sous_agent_n_attend_pas_d_approbation() -> None:
    politique = PolitiqueSousAgent(
        PolitiqueFixe(DecisionApprobation.A_APPROUVER), ["ecrire_fichier", "interdit_au_parent"]
    )
    evaluation = run(politique.evaluer({"outil": "ecrire_fichier"}, {}))
    assert evaluation.decision is DecisionApprobation.INTERDIT
    assert "agent parent" in evaluation.motif
    hors = run(politique.evaluer({"outil": "executer_commande"}, {}))
    assert hors.decision is DecisionApprobation.INTERDIT
    assert politique.outil_permis("ecrire_fichier", "alpha", None)
    assert not politique.outil_permis("executer_commande", "alpha", None)
    assert not politique.outil_permis("interdit_au_parent", "alpha", None)
    autorise = PolitiqueSousAgent(PolitiqueFixe(DecisionApprobation.AUTORISE), ["lire_fichier"])
    assert run(autorise.evaluer({"outil": "lire_fichier"}, {})).decision is (
        DecisionApprobation.AUTORISE
    )


# --- Outil sous_agent --------------------------------------------------------------------


class FauxLanceur:
    def __init__(self, cout: float = 0.03) -> None:
        self.missions: list[Mission] = []
        self.cout = cout

    async def lancer(self, mission: Mission) -> Episode:
        self.missions.append(mission)
        return Episode(
            mission=mission.id, statut=StatutEpisode.REUSSI, resultat="Voici le résumé.",
            actions=[{"outil": "lire_fichier", "statut": "faite"}], cout=self.cout, tours=2,
            outils=list(mission.outils or []),
        )  # fmt: skip


@pytest.fixture
def dossier(tmp_path: Path) -> DossierDonnees:
    d = DossierDonnees(tmp_path)
    initialiser(d, ["alpha"])
    return d


def test_l_outil_plafonne_la_mission_et_remonte_le_cout(dossier: DossierDonnees) -> None:
    async def scenario() -> tuple[Any, dict[str, Any], FauxLanceur]:
        kanban = KanbanSQLite(dossier.agent_db("alpha"))
        consommation = RegistreConsommationSQLite(dossier.commun_db)
        try:
            id_carte = await kanban.creer(Carte(projet="p", titre="Carte", budget=0.3))
            await consommation.enregistrer(
                Consommation(agent="alpha", carte=id_carte, modele="m", cout=0.25)
            )
            lanceur = FauxLanceur()
            outil = OutilSousAgent(
                "alpha", lanceur, ConfigAgents, lambda: ["lire_fichier", "chercher_web"],
                kanban=kanban, budgets=GardienBudgets(ConfigBudgets(), consommation),
                imputation=lambda carte: "beta",
            )  # fmt: skip
            contexte: dict[str, Any] = {"agent": "alpha", "projet": "p", "carte": id_carte}
            resultat = await outil.executer(
                {"titre": "Lire", "consignes": "Lis.", "outils": ["lire_fichier"]}, contexte
            )
            return resultat, contexte, lanceur
        finally:
            kanban.fermer()
            consommation.fermer()

    resultat, contexte, lanceur = run(scenario())
    envoyee = lanceur.missions[0]
    assert envoyee.outils == ["lire_fichier"]
    assert envoyee.plafond_cout == pytest.approx(0.05)  # reste de la carte : 0,3 - 0,25
    assert envoyee.payeur == "beta"  # carte déléguée : le demandeur paie
    assert envoyee.carte_parent == contexte["carte"]
    assert resultat["statut"] == "reussi" and resultat["resultat"] == "Voici le résumé."
    assert contexte["cout_annexe"] == pytest.approx(0.03)
    assert contexte["episode"]["statut"] == "reussi"


def test_l_outil_refuse_ce_que_le_parent_n_a_pas_ou_un_budget_epuise(
    dossier: DossierDonnees,
) -> None:
    async def scenario() -> list[Any]:
        kanban = KanbanSQLite(dossier.agent_db("alpha"))
        consommation = RegistreConsommationSQLite(dossier.commun_db)
        try:
            id_carte = await kanban.creer(Carte(projet="p", titre="Carte", budget=0.1))
            await consommation.enregistrer(
                Consommation(agent="alpha", carte=id_carte, modele="m", cout=0.1)
            )
            lanceur = FauxLanceur()
            outil = OutilSousAgent(
                "alpha", lanceur, ConfigAgents, lambda: ["lire_fichier"], kanban=kanban,
                budgets=GardienBudgets(ConfigBudgets(), consommation),
            )  # fmt: skip
            ctx = {"carte": id_carte}
            refus_outil = await outil.executer(
                {"titre": "t", "consignes": "c", "outils": ["executer_commande"]}, dict(ctx)
            )
            refus_budget = await outil.executer({"titre": "t", "consignes": "c"}, dict(ctx))
            inactif = OutilSousAgent(
                "alpha", lanceur,
                lambda: ConfigAgents.model_validate({"sous_agents": {"actif": False}}),
                lambda: ["lire_fichier"],
            )  # fmt: skip
            refus_config = await inactif.executer({"titre": "t", "consignes": "c"}, {})
            return [refus_outil, refus_budget, refus_config, lanceur.missions]
        finally:
            kanban.fermer()
            consommation.fermer()

    refus_outil, refus_budget, refus_config, missions = run(scenario())
    assert "executer_commande" in refus_outil
    assert "épuisé" in refus_budget
    assert "désactivés" in refus_config
    assert missions == []


def test_profil_sans_sous_agents() -> None:
    config = ConfigAgents.model_validate({"agents": {"alpha": {"sous_agents": False}}})
    outil = OutilSousAgent("alpha", FauxLanceur(), lambda: config, lambda: [])
    assert "désactivés" in run(outil.executer({"titre": "t", "consignes": "c"}, {}))


def test_simultanes_limites() -> None:
    en_cours = 0
    maximum = 0

    class LanceurLent(FauxLanceur):
        async def lancer(self, mission: Mission) -> Episode:
            nonlocal en_cours, maximum
            en_cours += 1
            maximum = max(maximum, en_cours)
            await asyncio.sleep(0.02)
            en_cours -= 1
            return await super().lancer(mission)

    config = ConfigAgents.model_validate({"sous_agents": {"simultanes": 2}})
    outil = OutilSousAgent("alpha", LanceurLent(), lambda: config, lambda: [])

    async def scenario() -> None:
        await asyncio.gather(
            *(outil.executer({"titre": "t", "consignes": "c"}, {}) for _ in range(5))
        )

    run(scenario())
    assert maximum == 2


# --- Processus enfant --------------------------------------------------------------------


class FournisseurValide:
    """Rend une réponse finale qui sert aussi de verdict favorable du validateur."""

    def __init__(self, entree: EntreeModele) -> None:
        self.entree = entree

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele:
        return ReponseModele(
            contenu='Résumé fait. {"valide": true, "score": 1, "motif": "ok"}',
            tokens_entree=10, tokens_sortie=5, cout=0.01,
        )  # fmt: skip

    def generer_en_flux(self, *args: Any, **kwargs: Any) -> AsyncIterator[str]:
        raise NotImplementedError

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
        return 1

    def capacites(self) -> set[str]:
        return {"outils"}

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return 0.0


def test_mission_traitee_dans_un_contexte_neuf_puis_efface(dossier: DossierDonnees) -> None:
    m = mission(carte_parent="carte-parent", payeur="beta", outils=["lire_fichier"])
    episode = run(
        executer_mission(
            m, dossier, ConfigEstran(),
            charger_config_modeles(RACINE / "config/modeles.yaml", RACINE / "config/roles.yaml"),
            ConfigPolitique(), ConfigBudgets(), ConfigOutils(), fournisseur=FournisseurValide,
        )
    )  # fmt: skip
    assert episode.statut is StatutEpisode.REUSSI, episode.motif
    assert "Résumé fait" in episode.resultat
    assert episode.cout > 0
    assert episode.outils == ["lire_fichier"]
    assert not dossier_mission(dossier, "alpha", m.id).exists()  # contexte détruit

    async def lignes() -> tuple[float, int]:
        registre = RegistreConsommationSQLite(dossier.commun_db)
        try:
            return await registre.totaux(agent="beta", carte="carte-parent")
        finally:
            registre.fermer()

    cout, _ = run(lignes())
    assert cout == pytest.approx(episode.cout)  # rattaché à la carte du parent, payé par beta


ECHO_EPISODE = """
import json, sys
mission = json.loads(sys.stdin.read())
assert sys.argv[-1] == mission["parent"]
print("bruit", file=sys.stderr)
print(json.dumps({"mission": mission["id"], "statut": "reussi", "resultat": "fait",
                  "cout": 0.02}))
"""


def test_lanceur_processus_rend_l_episode(dossier: DossierDonnees) -> None:
    lanceur = LanceurProcessus([sys.executable, "-c", ECHO_EPISODE], dossier)
    episode = run(lanceur.lancer(mission()))
    assert episode.statut is StatutEpisode.REUSSI
    assert episode.resultat == "fait" and episode.cout == pytest.approx(0.02)


def test_lanceur_processus_echec_et_delai(dossier: DossierDonnees) -> None:
    echec = LanceurProcessus([sys.executable, "-c", "import sys; sys.exit('panne')"], dossier)
    episode = run(echec.lancer(mission()))
    assert episode.statut is StatutEpisode.ECHEC and "panne" in episode.motif

    m = mission(delai_s=1)
    dossier_mission(dossier, "alpha", m.id).mkdir(parents=True)
    lent = LanceurProcessus(
        [sys.executable, "-c", "import time; time.sleep(30)"], dossier, marge_s=0.2
    )
    episode = run(lent.lancer(m))
    assert episode.statut is StatutEpisode.DELAI
    assert not dossier_mission(dossier, "alpha", m.id).exists()


def test_commande_sous_agent_refuse_une_mission_d_un_autre_agent(tmp_path: Path) -> None:
    dossier = DossierDonnees(tmp_path)
    initialiser(dossier, ["alpha"])
    resultat = subprocess.run(
        [sys.executable, "-m", "estran", "sous-agent", "alpha", "--racine", str(tmp_path),
         "--fichier", str(RACINE / "config/estran.yaml"),
         "--modeles", str(RACINE / "config/modeles.yaml"),
         "--roles", str(RACINE / "config/roles.yaml")],
        input=mission(parent="beta").model_dump_json().encode(), capture_output=True,
        timeout=60, check=False,
    )  # fmt: skip
    assert resultat.returncode == 1
    assert resultat.stdout == b""
    assert "ne vient pas" in resultat.stderr.decode("utf-8", "replace")


def test_le_recu_du_parent_compte_le_sous_agent() -> None:
    from estran.core.boucle import _cout_annexe, _Etat

    etat = _Etat(debut="2026-12-09T00:00:00+00:00", cout=0.1)
    _cout_annexe(etat, {"cout_annexe": 0.05, "episode": {"mission": "m", "statut": "reussi"}})
    _cout_annexe(etat, {})
    assert etat.cout == pytest.approx(0.15)
    assert etat.sous_agents == [{"mission": "m", "statut": "reussi"}]
    assert _Etat.depuis_dict(etat.vers_dict()).sous_agents == etat.sous_agents
    assert json.dumps(etat.vers_dict())


def test_agent_assemble_avec_l_outil_sous_agent(dossier: DossierDonnees) -> None:
    from estran.modules.superviseur.agent import assembler

    lanceur = FauxLanceur()
    assemble = assembler(
        "alpha", dossier, ConfigEstran(),
        charger_config_modeles(RACINE / "config/modeles.yaml", RACINE / "config/roles.yaml"),
        bacs_disponibles=["restreint"], lanceur_sous_agents=lanceur,
    )  # fmt: skip
    try:
        assert "sous_agent" in assemble.boucle.noms_outils()
        assert assemble.proactif is not None
        assert "sous_agent" not in assemble.proactif.outils_permis(None)
        outil = assemble.boucle._outils["sous_agent"]
        resultat = run(outil.executer({"titre": "t", "consignes": "c"}, {}))
        assert resultat["statut"] == "reussi"
        herites = lanceur.missions[0].outils or []
        assert "lire_fichier" in herites
        assert not {"sous_agent", "deleguer", "rappel"} & set(herites)
    finally:
        assemble.fermer()


def test_sous_agent_branche_compaction_profil_et_ferme_rag(
    dossier: DossierDonnees, monkeypatch: pytest.MonkeyPatch
) -> None:
    from estran.core.boucle import BoucleAgentique
    from estran.modules.superviseur import agent as mod_agent
    from estran.modules.superviseur import sous_agent as mod_sa

    boucles_creees: list[BoucleAgentique] = []
    rag_ferme = False

    class FausseBase:
        def fermer(self) -> None:
            nonlocal rag_ferme
            rag_ferme = True

    class FauxRag:
        base = FausseBase()

        async def rechercher(self, *args: Any, **kwargs: Any) -> list[Any]:
            return []

        async def contexte(self, *args: Any, **kwargs: Any) -> str:
            return ""

    def faux_source_rag(*args: Any, **kwargs: Any) -> Any:
        return lambda: FauxRag()

    original_init = BoucleAgentique.__init__

    def spy_init(self: BoucleAgentique, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        boucles_creees.append(self)

    monkeypatch.setattr(mod_agent, "_source_rag", faux_source_rag)
    monkeypatch.setattr(mod_sa, "BoucleAgentique", BoucleAgentique)
    monkeypatch.setattr(BoucleAgentique, "__init__", spy_init)

    # Déclencher l'ouverture paresseuse du RAG pendant la mission.
    class FournisseurOuvreRag(FournisseurValide):
        async def generer(
            self,
            messages: Sequence[MessageModele],
            outils: Sequence[dict[str, Any]] = (),
            parametres: dict[str, Any] | None = None,
        ) -> ReponseModele:
            if boucles_creees:
                outil_rag = boucles_creees[0]._outils.get("chercher_documents")
                if outil_rag is not None:
                    await outil_rag.executer({"requete": "test"}, {"projet": "p"})
            return await super().generer(messages, outils, parametres)

    m = mission(outils=["chercher_documents"])
    episode = run(
        executer_mission(
            m, dossier, ConfigEstran(),
            charger_config_modeles(RACINE / "config/modeles.yaml", RACINE / "config/roles.yaml"),
            ConfigPolitique(), ConfigBudgets(), ConfigOutils(), fournisseur=FournisseurOuvreRag,
        )
    )  # fmt: skip
    assert episode.statut is StatutEpisode.REUSSI, episode.motif
    assert len(boucles_creees) == 1
    assert boucles_creees[0]._compaction is not None
    assert boucles_creees[0]._profil_modele is not None
    assert rag_ferme is True
    assert not dossier_mission(dossier, "alpha", m.id).exists()

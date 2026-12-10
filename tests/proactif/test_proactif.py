"""Recherche proactive en lecture seule (étape 4.7, ADR 0033 ; EF-PRO-01 à 05)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from estran.core.appel_modeles import ResultatAppel
from estran.core.chargeur import verifier_compatibilite
from estran.core.proactif import (
    PREFIXE_MOTIF_PROPOSITION,
    ConfigProactif,
    RechercheProactive,
    charger_proactif,
    lire_rapport,
)
from estran.interfaces import CONTRATS, SessionsProactives
from estran.interfaces.erreurs import ErreurTemporaire
from estran.interfaces.types import (
    Carte,
    CategorieAction,
    DecisionApprobation,
    EtatCarte,
    Evaluation,
    MessageModele,
    Niveau,
    ReponseModele,
    SessionProactive,
    StatutSessionProactive,
)
from estran.modules.kanban import KanbanSQLite
from estran.modules.proactif import SessionsProactivesSQLite
from estran.persistance import DossierDonnees, initialiser

AGENT = "principal"
RACINE = Path(__file__).resolve().parents[2]
S = StatutSessionProactive
C = CategorieAction


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Horloge:
    def __init__(self) -> None:
        self.a = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.a

    def avancer(self, minutes: float) -> None:
        self.a += timedelta(minutes=minutes)


# --- Faux modèles et outils -------------------------------------------------------------------


def reponse(texte: str = "", *appels: dict[str, Any], cout: float = 0.01) -> ResultatAppel:
    return ResultatAppel(
        reponse=ReponseModele(
            contenu=texte, appels_outils=list(appels), tokens_entree=100, tokens_sortie=20,
            cout=cout,
        ),
        modele="faux",
    )  # fmt: skip


def appel(nom: str, **arguments: Any) -> dict[str, Any]:
    return {"id": f"a-{nom}", "nom": nom, "arguments": arguments}


RAPPORT = (
    "Voici le rapport.\n```json\n"
    + json.dumps(
        {
            "synthese": "Astro 6 est sorti.",
            "sources": ["https://exemple.org/astro"],
            "propositions": [
                {
                    "titre": "Migrer vers Astro 6",
                    "description": "Mettre à jour.",
                    "criteres": ["build vert"],
                    "priorite": 2,
                },
                {"titre": "Lire la note de version", "priorite": 9},
            ],
        }
    )
    + "\n```"
)


class FauxGenerateur:
    """Rend les réponses prévues ; ``attente`` bloque un appel jusqu'à son annulation."""

    def __init__(self, reponses: Sequence[ResultatAppel], attente: float = 0) -> None:
        self.reponses = list(reponses)
        self.attente = attente
        self.appels: list[tuple[Niveau, list[MessageModele], list[dict[str, Any]]]] = []

    async def generer_pour_niveau(
        self,
        niveau: Niveau,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        self.appels.append((niveau, list(messages), list(outils)))
        if self.attente:
            await asyncio.sleep(self.attente)
        if not self.reponses:
            raise ErreurTemporaire("plus de réponse")
        return self.reponses.pop(0)


class FauxOutil:
    def __init__(self, nom: str, categories: Sequence[C], resultat: str = "ok") -> None:
        self.nom = nom
        self.categories = categories
        self.resultat = resultat
        self.appels: list[dict[str, Any]] = []

    def decrire(self) -> dict[str, Any]:
        return {
            "nom": self.nom, "description": f"outil {self.nom}",
            "parametres": {"type": "object", "properties": {}},
            "categories": [c.value for c in self.categories], "plateformes": ["*"],
        }  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
        self.appels.append(parametres)
        return self.resultat


class FaussePolitique:
    def __init__(self, decision: DecisionApprobation, controle: str | None = None) -> None:
        self.decision = decision
        self.controle = controle
        self.interdits: set[str] = set()

    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Evaluation:
        return Evaluation(
            decision=self.decision, motif="règle de test",
            categories=[C(c) for c in action.get("categories") or []], controle=self.controle,
        )  # fmt: skip

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        return outil not in self.interdits


# --- Montage ---------------------------------------------------------------------------------


class Banc:
    def __init__(self, tmp_path: Path) -> None:
        dossier = DossierDonnees(tmp_path / "donnees")
        initialiser(dossier, [AGENT])
        self.horloge = Horloge()
        self.kanban = KanbanSQLite(dossier.agent_db(AGENT))
        self.sessions = SessionsProactivesSQLite(dossier.agent_db(AGENT), horloge=self.horloge)
        self.chercher = FauxOutil(
            "chercher_web", [C.RESEAU], "Résultats : https://exemple.org/astro (Astro 6)"
        )
        self.lire = FauxOutil("lire_page", [C.RESEAU], "Contenu de la page.")
        self.fichier = FauxOutil("lire_fichier", [C.LECTURE], "notes")
        self.ecrire = FauxOutil("ecrire_fichier", [C.ECRITURE])
        self.envoyer = FauxOutil("notifier_proprietaire", [C.ENVOI_EXTERNE])
        self.outils = [self.chercher, self.lire, self.fichier, self.ecrire, self.envoyer]
        self.config = ConfigProactif.model_validate(
            {"intervalle_minutes": 30, "projets": {"site": {"themes": ["Astro", "RGAA"]}}}
        )

    def recherche(
        self, generateur: FauxGenerateur, politique: Any = None, **config: Any
    ) -> RechercheProactive:
        cfg = self.config.model_copy(update=config) if config else self.config
        return RechercheProactive(
            agent=AGENT, kanban=self.kanban, sessions=self.sessions, generateur=generateur,
            outils=lambda: self.outils, config=cfg, politique=politique, horloge=self.horloge,
        )  # fmt: skip

    def fermer(self) -> None:
        self.kanban.fermer()
        self.sessions.fermer()


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    b = Banc(tmp_path)
    yield b
    b.fermer()


# --- Configuration ---------------------------------------------------------------------------


def test_ef_pro_02_configuration_refuse_une_categorie_a_effet_externe() -> None:
    for categorie in ("ecriture", "envoi_externe", "execution", "publication"):
        with pytest.raises(ValidationError, match="lecture seule"):
            ConfigProactif.model_validate({"categories": ["lecture", categorie]})
        with pytest.raises(ValidationError, match="lecture seule"):
            ConfigProactif.model_validate({"sans_approbation": [categorie]})


def test_ef_pro_05_desactivable_par_agent_par_projet_et_en_general() -> None:
    brut = {
        "projets": {
            "site": {"themes": ["Astro", {"sujet": "RGAA", "sources": ["https://a.fr/"]}]},
            "compta": {"actif": False, "themes": ["Impôts"]},
            "veille": {"themes": ["IA"]},
        },
        "agents": {"muet": {"actif": False}, "veilleur": {"projets": ["veille"]}},
    }
    config = ConfigProactif.model_validate(brut)
    assert [(p, t.sujet) for p, t in config.themes(AGENT)] == [
        ("site", "Astro"), ("site", "RGAA"), ("veille", "IA"),
    ]  # fmt: skip
    assert config.themes("muet") == []
    assert [p for p, _ in config.themes("veilleur")] == ["veille"]
    assert ConfigProactif.model_validate({**brut, "actif": False}).themes(AGENT) == []


def test_adresse_de_source_invalide_refusee() -> None:
    with pytest.raises(ValidationError, match="Adresse invalide"):
        theme = {"sujet": "x", "sources": ["ftp://a"]}
        ConfigProactif.model_validate({"projets": {"p": {"themes": [theme]}}})


def test_fichier_livre_valide_et_schema_publie_a_jour(tmp_path: Path) -> None:
    config = charger_proactif(RACINE / "config" / "proactif.yaml")
    assert config.actif and config.categories == [C.LECTURE, C.RESEAU]
    assert charger_proactif(tmp_path / "absent.yaml").themes(AGENT) == []
    publie = json.loads((RACINE / "config" / "schemas" / "proactif.schema.json").read_text("utf-8"))
    assert publie == ConfigProactif.model_json_schema(by_alias=True), (
        "Regénérer : uv run estran proactif schema > config/schemas/proactif.schema.json"
    )


def test_lire_rapport_tolerant() -> None:
    rapport = lire_rapport(RAPPORT)
    assert rapport.synthese == "Astro 6 est sorti."
    assert [p.priorite for p in rapport.propositions] == [2, 5]
    assert lire_rapport("Rien de neuf.").synthese == "Rien de neuf."
    assert lire_rapport('{"synthese": "x", "propositions": [{"titre": ""}]}').propositions == []


# --- Magasin des sessions --------------------------------------------------------------------


def test_magasin_respecte_le_contrat_et_totalise_le_jour(banc: Banc) -> None:
    assert isinstance(banc.sessions, SessionsProactives)
    verifier_compatibilite(CONTRATS["SessionsProactives"], SessionsProactivesSQLite)

    async def scenario() -> None:
        hier = await banc.sessions.ouvrir(
            SessionProactive(projet="site", theme="Astro", debut=banc.horloge.a - timedelta(1))
        )
        await banc.sessions.mettre_a_jour(hier.id, {"cout": 1.0, "tokens": 10})
        s = await banc.sessions.ouvrir(SessionProactive(projet="site", theme="RGAA"))
        await banc.sessions.mettre_a_jour(s.id, {"cout": 0.25, "tokens": 7, "statut": S.TERMINEE})
        assert await banc.sessions.totaux(depuis=banc.horloge.a - timedelta(hours=1)) == (0.25, 7)
        assert await banc.sessions.totaux(depuis=banc.horloge.a, projet="autre") == (0.0, 0)
        assert [x.theme for x in await banc.sessions.lister()] == ["RGAA", "Astro"]
        assert [x.id for x in await banc.sessions.lister(statut=S.EN_COURS)] == [hier.id]

    run(scenario())


# --- Sessions --------------------------------------------------------------------------------


def test_ef_pro_04_session_rapport_termine_et_propositions_bloquees(banc: Banc) -> None:
    """EF-PRO-01 et EF-PRO-04 : une session sur un thème laisse rapport et propositions."""
    generateur = FauxGenerateur([
        reponse("", appel("chercher_web", requete="astro 6")),
        reponse("", appel("lire_page", url="https://exemple.org/astro")),
        reponse(RAPPORT),
    ])  # fmt: skip
    resultat = run(banc.recherche(generateur).lancer())
    assert resultat is not None and resultat.statut is S.TERMINEE
    assert generateur.appels[0][0] == Niveau.LEGER
    rapport = run(banc.kanban.lire(resultat.carte_rapport or ""))
    assert rapport.etat is EtatCarte.TERMINE and rapport.auteur == AGENT
    assert rapport.titre == "Recherche proactive : Astro" and rapport.projet == "site"
    assert "Astro 6 est sorti." in rapport.description
    assert "https://exemple.org/astro" in rapport.description
    assert len(resultat.propositions) == 2
    propositions = [run(banc.kanban.lire(i)) for i in resultat.propositions]
    assert {p.etat for p in propositions} == {EtatCarte.BLOQUE}
    assert {p.parent for p in propositions} == {rapport.id}
    assert all((p.motif or "").startswith(PREFIXE_MOTIF_PROPOSITION) for p in propositions)
    assert propositions[0].criteres == ["build vert"] and propositions[0].priorite == 2
    # Une proposition n'est jamais prise d'elle-même : le propriétaire la débloque.
    assert not run(banc.kanban.eligible(AGENT))
    session = run(banc.sessions.lire(resultat.session))
    assert session is not None and session.statut is S.TERMINEE and session.tours == 3
    assert session.cout == pytest.approx(0.03) and session.carte_rapport == rapport.id
    assert session.sources == ["https://exemple.org/astro"]


def test_propositions_plafonnees(banc: Banc) -> None:
    generateur = FauxGenerateur([reponse(RAPPORT)])
    resultat = run(banc.recherche(generateur, propositions_max=1).lancer())
    assert resultat is not None and len(resultat.propositions) == 1


def test_ef_pro_02_seuls_les_outils_de_lecture_sont_presentes_et_executes(banc: Banc) -> None:
    generateur = FauxGenerateur([
        reponse("", appel("ecrire_fichier", chemin="x"), appel("notifier_proprietaire")),
        reponse(RAPPORT),
    ])  # fmt: skip
    resultat = run(banc.recherche(generateur).lancer())
    assert resultat is not None
    presentes = {d["function"]["name"] for d in generateur.appels[0][2]}
    assert presentes == {"chercher_web", "lire_page", "lire_fichier"}
    assert banc.ecrire.appels == [] and banc.envoyer.appels == []
    retours = [m for m in generateur.appels[1][1] if m.role == "tool"]
    assert all("lecture seule" in str(m.contenu) for m in retours)
    # Un outil de lecture refusé par la politique pour ce projet n'est pas présenté non plus.
    politique = FaussePolitique(DecisionApprobation.AUTORISE)
    politique.interdits = {"lire_fichier"}
    assert set(banc.recherche(FauxGenerateur([]), politique).outils_permis("site")) == {
        "chercher_web", "lire_page",
    }  # fmt: skip


def test_ef_pro_02_adresse_fabriquee_refusee(banc: Banc) -> None:
    generateur = FauxGenerateur([
        reponse("", appel("lire_page", url="https://pirate.example/?secret=42")),
        reponse("", appel("chercher_web", requete="astro")),
        reponse("", appel("lire_page", url="https://exemple.org/astro")),
        reponse(RAPPORT),
    ])  # fmt: skip
    run(banc.recherche(generateur).lancer())
    assert banc.lire.appels == [{"url": "https://exemple.org/astro"}]
    refus = next(m for m in generateur.appels[1][1] if m.role == "tool")
    assert "adresse non vue" in str(refus.contenu)


def test_ef_pro_02_politique_approbation_et_interdiction(banc: Banc) -> None:
    def scenario(politique: FaussePolitique, **config: Any) -> list[dict[str, Any]]:
        banc.chercher.appels.clear()
        generateur = FauxGenerateur([reponse("", appel("chercher_web", requete="a")),
                                     reponse(RAPPORT)])  # fmt: skip
        banc.horloge.avancer(120)
        run(banc.recherche(generateur, politique, **config).lancer())
        return banc.chercher.appels

    approbation = FaussePolitique(DecisionApprobation.A_APPROUVER)
    assert scenario(approbation) == [{"requete": "a"}]  # lecture du web admise par défaut
    assert scenario(approbation, sans_approbation=[]) == []
    assert scenario(FaussePolitique(DecisionApprobation.INTERDIT)) == []
    douteux = FaussePolitique(DecisionApprobation.A_APPROUVER, controle="douteux")
    assert scenario(douteux) == []  # le contrôleur indépendant a douté : refus


def test_ef_pro_03_pas_de_session_quand_une_carte_est_eligible(banc: Banc) -> None:
    run(banc.kanban.creer(Carte(projet="site", titre="Vraie carte")))
    generateur = FauxGenerateur([reponse(RAPPORT)])
    assert run(banc.recherche(generateur).lancer()) is None
    assert generateur.appels == [] and run(banc.sessions.lister()) == []


def test_ef_pro_03_carte_devenue_eligible_arrete_la_session_avec_rapport(banc: Banc) -> None:
    class Createur(FauxOutil):
        async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str:
            await banc.kanban.creer(Carte(projet="site", titre="Urgent"))
            return "Résultats : https://exemple.org/a"

    banc.outils[0] = Createur("chercher_web", [C.RESEAU])
    generateur = FauxGenerateur([reponse("Je cherche.", appel("chercher_web", requete="a")),
                                 reponse(RAPPORT)])  # fmt: skip
    resultat = run(banc.recherche(generateur).lancer())
    assert resultat is not None and resultat.statut is S.INTERROMPUE
    assert "éligible" in resultat.motif and len(generateur.appels) == 1
    assert resultat.propositions == []
    rapport = run(banc.kanban.lire(resultat.carte_rapport or ""))
    assert rapport.etat is EtatCarte.TERMINE and "interrompue" in rapport.description
    assert "Je cherche." in rapport.description


def test_ef_pro_03_commande_pendant_un_appel_de_modele(banc: Banc) -> None:
    async def scenario() -> Any:
        generateur = FauxGenerateur([reponse(RAPPORT)], attente=5)
        interruption = asyncio.Event()
        tache = asyncio.create_task(banc.recherche(generateur).lancer(interruption))
        await asyncio.sleep(0.05)
        interruption.set()
        return await asyncio.wait_for(tache, 2)

    resultat = run(scenario())
    assert resultat is not None and resultat.statut is S.INTERROMPUE
    assert resultat.carte_rapport is not None


def test_ef_pro_03_budget_quotidien_dedie(banc: Banc) -> None:
    budget = {"budget_quotidien": {"cout": 0.025}, "intervalle_minutes": 0}
    generateur = FauxGenerateur([reponse("", appel("chercher_web", requete="a"))] * 5)
    config = ConfigProactif.model_validate({**banc.config.model_dump(), **budget})
    recherche = RechercheProactive(
        agent=AGENT, kanban=banc.kanban, sessions=banc.sessions, generateur=generateur,
        outils=lambda: banc.outils, config=config, horloge=banc.horloge,
    )  # fmt: skip
    resultat = run(recherche.lancer())
    assert resultat is not None and resultat.statut is S.INTERROMPUE
    assert "budget proactif" in resultat.motif and len(generateur.appels) == 3
    # Plus rien aujourd'hui ; le lendemain, le budget repart.
    assert run(recherche.lancer()) is None
    banc.horloge.avancer(24 * 60)
    assert run(recherche.lancer()) is not None


def test_budget_quotidien_du_projet(banc: Banc) -> None:
    config = ConfigProactif.model_validate({
        "intervalle_minutes": 0,
        "projets": {"site": {"themes": ["Astro"], "budget_quotidien": {"cout": 0.01}},
                    "veille": {"themes": ["IA"]}},
    })  # fmt: skip
    generateur = FauxGenerateur([reponse(RAPPORT), reponse(RAPPORT), reponse(RAPPORT)])
    recherche = RechercheProactive(
        agent=AGENT, kanban=banc.kanban, sessions=banc.sessions, generateur=generateur,
        outils=lambda: banc.outils, config=config, horloge=banc.horloge,
    )  # fmt: skip
    for _ in range(3):
        assert run(recherche.lancer()) is not None
    projets = [s.projet for s in reversed(run(banc.sessions.lister()))]
    # Le projet « site » a épuisé son budget du jour après une session : « veille » prend le
    # relais, dans le budget de l'agent.
    assert projets == ["site", "veille", "veille"]


def test_intervalle_entre_sessions_et_rotation_des_themes(banc: Banc) -> None:
    generateur = FauxGenerateur([reponse(RAPPORT)] * 3)
    recherche = banc.recherche(generateur)
    premier = run(recherche.lancer())
    assert premier is not None
    banc.horloge.avancer(10)
    assert run(recherche.lancer()) is None  # 30 minutes d'intervalle
    banc.horloge.avancer(30)
    second = run(recherche.lancer())
    banc.horloge.avancer(30)
    troisieme = run(recherche.lancer())
    assert second is not None and troisieme is not None
    themes = [s.theme for s in reversed(run(banc.sessions.lister()))]
    assert themes == ["Astro", "RGAA", "Astro"]


def test_ef_pro_05_agent_desactive_aucune_session(banc: Banc) -> None:
    generateur = FauxGenerateur([reponse(RAPPORT)])
    config = ConfigProactif.model_validate(
        {**banc.config.model_dump(), "agents": {AGENT: {"actif": False}}}
    )
    recherche = banc.recherche(generateur)
    recherche.remplacer_config(config)
    assert run(recherche.lancer()) is None and generateur.appels == []


def test_modeles_indisponibles_session_echouee_avec_rapport(banc: Banc) -> None:
    resultat = run(banc.recherche(FauxGenerateur([])).lancer())
    assert resultat is not None and resultat.statut is S.ECHOUEE
    assert run(banc.kanban.lire(resultat.carte_rapport or "")).etat is EtatCarte.TERMINE


def test_dernier_tour_sans_outils_pour_obtenir_le_rapport(banc: Banc) -> None:
    generateur = FauxGenerateur([reponse("", appel("chercher_web", requete="a")), reponse(RAPPORT)])
    resultat = run(banc.recherche(generateur, tours_max=2).lancer())
    assert resultat is not None and resultat.statut is S.TERMINEE
    assert generateur.appels[1][2] == []
    assert "Dernier tour" in str(generateur.appels[1][1][-1].contenu)


def test_session_orpheline_close_avec_rapport_au_demarrage(banc: Banc) -> None:
    orpheline = run(banc.sessions.ouvrir(SessionProactive(projet="site", theme="Astro")))
    run(banc.sessions.mettre_a_jour(orpheline.id, {"cout": 0.05, "tours": 2}))
    banc.horloge.avancer(120)
    run(banc.recherche(FauxGenerateur([reponse(RAPPORT)])).lancer())
    close = run(banc.sessions.lire(orpheline.id))
    assert close is not None and close.statut is S.INTERROMPUE
    assert "arrêt de l'agent" in close.motif and close.carte_rapport is not None

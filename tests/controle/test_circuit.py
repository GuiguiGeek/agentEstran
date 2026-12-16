"""Circuit complet : boucle, registre partagé et centre de contrôle (lot 4).

L'agent demande, le propriétaire répond par le centre (boutons ou commandes), la carte
reprend avec la réponse ; une demande sans réponse expire et vaut refus.
"""

import asyncio
from collections.abc import Callable, Coroutine, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.boucle import BoucleAgentique
from estran.core.budgets import (
    PREFIXE_MOTIF_BUDGET,
    ConfigBudgets,
    GardienBudgets,
    GenerateurBudgete,
)
from estran.core.config import ConfigBoucle
from estran.core.controle import CentreControle
from estran.core.liaison import TypeMessage
from estran.core.politique import ConfigPolitique, PolitiqueConfigurable
from estran.core.routage import ConfigRoutage, RouteurRegles
from estran.interfaces.types import (
    Carte,
    Consommation,
    DemandeApprobation,
    EtatCarte,
    MessageEntrant,
    MessageModele,
    ModeValidation,
    NatureDemande,
    Niveau,
    ReponseApprobation,
    ReponseModele,
    StatutAction,
    StatutBoucle,
    Verdict,
)
from estran.modules.controle import RegistreApprobationsSQLite, RegistreConsommationSQLite
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.persistance import DossierDonnees, initialiser

AGENT = "principal"
E = EtatCarte
R = ReponseApprobation


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Horloge:
    def __init__(self) -> None:
        self.a = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.a

    def avancer(self, secondes: float) -> None:
        self.a += timedelta(seconds=secondes)


def appel(nom: str, i: int = 0, **arguments: Any) -> dict[str, Any]:
    return {"id": f"appel-{nom}-{i}", "nom": nom, "arguments": arguments}


def finale(texte: str = "Travail terminé.", cout: float = 0.01) -> ReponseModele:
    return ReponseModele(contenu=texte, tokens_entree=100, tokens_sortie=20, cout=cout)


def outils(*appels: dict[str, Any], cout: float = 0.01) -> ReponseModele:
    return ReponseModele(contenu="", appels_outils=list(appels), tokens_entree=50,
                         tokens_sortie=10, cout=cout)  # fmt: skip


@dataclass
class FauxModele:
    scenario: list[ReponseModele]
    recus: list[list[MessageModele]] = field(default_factory=list)
    outils_vus: list[list[str]] = field(default_factory=list)

    async def generer_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.recus.append(list(messages))
        self.outils_vus.append([o["function"]["name"] for o in outils])
        return ResultatAppel(reponse=self.scenario.pop(0), modele="m")


@dataclass
class FauxOutil:
    nom: str
    categories: list[str]
    executions: list[dict[str, Any]] = field(default_factory=list)

    def decrire(self) -> dict[str, Any]:
        return {"nom": self.nom, "description": self.nom, "categories": self.categories,
                "consequences": f"Effet de {self.nom}",
                "parametres": {"type": "object", "properties": {}}}  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        self.executions.append(parametres)
        return "fait"


class Valide:
    async def valider(self, carte: Carte, resultat: str) -> Verdict:
        return Verdict(valide=True, score=1.0, motif="ok")


class FauxCanal:
    nom = "telegram"

    def __init__(self) -> None:
        self.envoyes: list[str] = []
        self.demandes: list[DemandeApprobation] = []

    async def envoyer(self, texte: str) -> None:
        self.envoyes.append(texte)

    async def demander_approbation(self, demande: DemandeApprobation) -> None:
        self.demandes.append(demande)

    async def recevoir(self) -> Any:  # pragma: no cover - non utilisé ici
        await asyncio.Event().wait()
        yield


class FauxPilote:
    def __init__(self) -> None:
        self.commandes: list[tuple[str, TypeMessage, dict[str, Any]]] = []
        self.arret = False

    async def commander(self, agent: str, type_: TypeMessage, **champs: Any) -> bool:
        self.commandes.append((agent, type_, champs))
        return True

    def arreter(self) -> None:
        self.arret = True

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]:
        return {AGENT: {"etat": "inactif"}}


@dataclass
class Banc:
    dossier: DossierDonnees
    horloge: Horloge
    canal: FauxCanal = field(default_factory=FauxCanal)
    pilote: FauxPilote = field(default_factory=FauxPilote)
    budgets: ConfigBudgets = field(default_factory=ConfigBudgets)
    politique: ConfigPolitique = field(default_factory=ConfigPolitique)
    ouverts: list[Any] = field(default_factory=list)

    def _ouvrir[T](self, fabrique: Callable[[], T]) -> T:
        objet = fabrique()
        self.ouverts.append(objet)
        return objet

    def kanban(self, agent: str = AGENT) -> KanbanSQLite:
        return self._ouvrir(lambda: KanbanSQLite(self.dossier.agent_db(agent),
                                                 horloge=self.horloge))  # fmt: skip

    def approbations(self) -> RegistreApprobationsSQLite:
        return self._ouvrir(
            lambda: RegistreApprobationsSQLite(self.dossier.commun_db, horloge=self.horloge)
        )

    def gardien(self) -> GardienBudgets:
        registre = self._ouvrir(
            lambda: RegistreConsommationSQLite(self.dossier.commun_db, horloge=self.horloge)
        )
        return GardienBudgets(self.budgets, registre, notifier=self.canal.envoyer,
                              horloge=self.horloge)  # fmt: skip

    def boucle(self, modele: FauxModele, outils: Sequence[Any] = (), **options: Any
               ) -> BoucleAgentique:  # fmt: skip
        journal = self._ouvrir(lambda: JournalBoucleSQLite(
            self.dossier.agent_db(AGENT), self.dossier.objets, horloge=self.horloge))  # fmt: skip
        options.setdefault("budgets", self.gardien())
        return BoucleAgentique(
            agent=AGENT, kanban=self.kanban(), journal=journal, generateur=modele,
            validateur=Valide(), outils=outils, config=ConfigBoucle(bail_s=60),
            politique=PolitiqueConfigurable(self.politique), canal=self.canal,
            approbations=self.approbations(), horloge=self.horloge,
            delai_approbation=lambda: timedelta(minutes=30), **options,
        )  # fmt: skip

    def centre(self) -> CentreControle:
        return CentreControle(
            pilote=self.pilote, agents=[AGENT], kanban=lambda _a: self.kanban(),
            approbations=self.approbations(), canaux=[self.canal], budgets=self.gardien(),
            horloge=self.horloge,
        )  # fmt: skip

    def carte(self, titre: str = "Publier la page", **champs: Any) -> str:
        champs.setdefault("niveau", "standard")
        champs.setdefault("mode_validation", ModeValidation.AUTO_EVALUATION)
        champs.setdefault("description", "Publier la page d'accueil du site.")
        return run(self.kanban().creer(Carte(projet="Estran", titre=titre, **champs)))

    def lire(self, id_carte: str) -> Carte:
        return run(self.kanban().lire(id_carte))


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


def bouton(demande: str, reponse: R, texte: str = "") -> MessageEntrant:
    return MessageEntrant(canal="telegram", auteur="42", demande=demande, reponse=reponse,
                          texte=texte)  # fmt: skip


def commande(texte: str) -> MessageEntrant:
    return MessageEntrant(canal="telegram", auteur="42", texte=texte)


def suspendre(banc: Banc, publier: FauxOutil) -> tuple[str, DemandeApprobation]:
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("publier", page="accueil"))])
    resultat = run(banc.boucle(modele, [publier]).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.SUSPENDUE
    assert banc.lire(id_carte).etat is E.EN_ATTENTE_APPROBATION
    assert len(banc.canal.demandes) == 1
    return id_carte, banc.canal.demandes[0]


# --- Demande (EF-HUM-04) ---------------------------------------------------------------------


def test_hum_04_demande_complete_envoyee_avec_boutons(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    id_carte, demande = suspendre(banc, publier)
    assert demande.nature is NatureDemande.ACTION and demande.outil == "publier"
    assert demande.parametres == {"page": "accueil"} and demande.carte == id_carte
    assert demande.categories == ["publication"] and "publication" in demande.raison
    assert demande.cout_estime == pytest.approx(0.01)
    assert demande.consequences == "Effet de publier"
    assert demande.expiration == banc.horloge() + timedelta(minutes=30)
    assert publier.executions == []


def test_hum_04_approuver_par_bouton_reprend_et_execute(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    id_carte, demande = suspendre(banc, publier)
    reponse = run(banc.centre().traiter(bouton(demande.id, R.APPROUVEE)))
    assert "approuvée" in reponse and banc.canal.envoyes[-1] == reponse
    assert banc.lire(id_carte).etat is E.EN_COURS
    assert (AGENT, TypeMessage.REPRENDRE, {}) in banc.pilote.commandes

    fin = run(banc.boucle(FauxModele([finale()]), [publier]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert publier.executions == [{"page": "accueil"}]
    # Une seconde réponse arrive trop tard.
    assert "déjà tranchée" in run(banc.centre().traiter(bouton(demande.id, R.REFUSEE)))


def test_hum_04_refuser_informe_le_modele_sans_executer(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    _, demande = suspendre(banc, publier)
    run(banc.centre().traiter(commande(f"/refuser {demande.id} trop tôt")))
    suite = FauxModele([finale("Je publierai plus tard.")])
    fin = run(banc.boucle(suite, [publier]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert publier.executions == []
    resultat_outil = str(suite.recus[0][-1].contenu)
    assert "Refusé par le propriétaire : trop tôt" in resultat_outil
    actions = run(JournalBoucleSQLite(banc.dossier.agent_db(AGENT), banc.dossier.objets)
                  .actions(fin.boucle))  # fmt: skip
    assert [a.statut for a in actions] == [StatutAction.ECHOUEE]


def test_hum_04_modifier_par_bouton_puis_consigne(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    _, demande = suspendre(banc, publier)
    centre = banc.centre()
    assert "Écrivez la consigne" in run(centre.traiter(bouton(demande.id, R.MODIFIEE)))
    run(centre.traiter(commande("Publie plutôt la page contact.")))
    suite = FauxModele([finale()])
    run(banc.boucle(suite, [publier]).executer_une_carte())
    contenus = [str(m.contenu) for m in suite.recus[0]]
    assert any("<message_proprietaire>\nPublie plutôt la page contact." in c for c in contenus)
    assert "avec une consigne" in contenus[-2] or "avec une consigne" in contenus[-1]


def test_hum_05_sans_reponse_la_demande_expire_et_vaut_refus(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    id_carte, _ = suspendre(banc, publier)
    centre = banc.centre()
    run(centre.echeances())
    assert banc.lire(id_carte).etat is E.EN_ATTENTE_APPROBATION
    banc.horloge.avancer(31 * 60)
    run(centre.echeances())
    assert banc.lire(id_carte).etat is E.EN_COURS
    assert "expirée" in banc.canal.envoyes[-1]
    suite = FauxModele([finale()])
    run(banc.boucle(suite, [publier]).executer_une_carte())
    assert publier.executions == []
    assert "Sans réponse dans le délai" in str(suite.recus[0][-1].contenu)


def test_retour_en_cours_a_la_main_vaut_approbation_et_est_journalise(banc: Banc) -> None:
    publier = FauxOutil("publier", ["publication"])
    id_carte, demande = suspendre(banc, publier)
    run(banc.kanban().transitionner(id_carte, E.EN_COURS))
    run(banc.boucle(FauxModele([finale()]), [publier]).executer_une_carte())
    assert len(publier.executions) == 1
    tranchee = run(banc.approbations().lire(demande.id))
    assert tranchee is not None and tranchee.reponse is R.APPROUVEE and tranchee.canal == "kanban"
    assert run(banc.approbations().verifier_journal()) == []


def test_validation_humaine_refusee_escalade(banc: Banc) -> None:
    id_carte = banc.carte(mode_validation=ModeValidation.HUMAIN)
    run(banc.boucle(FauxModele([finale("Brouillon")])).executer_une_carte())
    demande = banc.canal.demandes[-1]
    assert demande.nature is NatureDemande.VALIDATION_HUMAINE and "Brouillon" in demande.raison
    run(banc.centre().traiter(commande(f"/refuser {demande.id} trop court")))
    fin = run(banc.boucle(FauxModele([])).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.ECHOUEE
    carte = banc.lire(id_carte)
    assert carte.nb_escalades == 1 and "trop court" in (carte.motif or "")


# --- Permissions d'outils (EF-OUT-02) --------------------------------------------------------


def test_interpellation_interdite_par_la_politique(banc: Banc) -> None:
    banc.politique = ConfigPolitique.model_validate(
        {"outils_interdits": ["interpeller_proprietaire"]}
    )
    banc.carte()
    modele = FauxModele([outils(appel("interpeller_proprietaire", question="?")), finale()])
    run(banc.boucle(modele, [FauxOutil("lire", ["lecture"])]).executer_une_carte())
    assert modele.outils_vus[0] == ["lire"]
    assert "outil inconnu" in str(modele.recus[1][-1].contenu)
    assert run(banc.approbations().en_attente()) == []


def test_out_02_outils_non_permis_caches_au_modele(banc: Banc) -> None:
    banc.politique = ConfigPolitique.model_validate(
        {"projets": {"Estran": {"outils_interdits": ["publier"]}}}
    )
    lire = FauxOutil("lire", ["lecture"])
    publier = FauxOutil("publier", ["publication"])
    banc.carte()
    modele = FauxModele([outils(appel("publier")), finale()])
    run(banc.boucle(modele, [lire, publier]).executer_une_carte())
    assert modele.outils_vus[0] == ["interpeller_proprietaire", "lire"]
    assert publier.executions == [] and "non autorisé" in str(modele.recus[1][-1].contenu)


# --- Budgets (EF-BUD-03, 04) -----------------------------------------------------------------


def _depenser(banc: Banc, cout: float, **champs: Any) -> None:
    base = {"agent": AGENT, "projet": "Estran", "modele": "m", "cout": cout}
    run(banc.gardien().comptabiliser(Consommation(**(base | champs))))


def test_bud_03_plafond_global_atteint_aucune_carte_prise(banc: Banc) -> None:
    banc.budgets = ConfigBudgets.model_validate({"global": {"jour": {"cout": 1.0}}})
    id_carte = banc.carte()
    _depenser(banc, 1.0, projet="Autre")
    assert run(banc.boucle(FauxModele([])).executer_une_carte()) is None
    assert banc.lire(id_carte).etat is E.A_FAIRE
    assert any("Plafond atteint" in t for t in banc.canal.envoyes)


def test_bud_03_plafond_de_projet_bloque_puis_debloque_a_la_periode_suivante(
    banc: Banc,
) -> None:
    banc.budgets = ConfigBudgets.model_validate({"projets": {"Estran": {"jour": {"cout": 0.5}}}})
    id_carte = banc.carte()
    gardien = banc.gardien()
    # Comptabilité réelle : le générateur enveloppé enregistre chaque appel (EF-BUD-02).
    modele = GenerateurBudgete(FauxModele([outils(appel("lire"), cout=0.6), finale()]),
                               gardien, AGENT)  # fmt: skip
    boucle = banc.boucle(modele, [FauxOutil("lire", ["lecture"])], budgets=gardien)
    fin = run(boucle.executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    carte = banc.lire(id_carte)
    assert carte.etat is E.BLOQUE and (carte.motif or "").startswith(PREFIXE_MOTIF_BUDGET)

    centre = banc.centre()
    run(centre.echeances())
    assert banc.lire(id_carte).etat is E.BLOQUE
    banc.horloge.avancer(36 * 3600)  # le jour suivant, quel que soit le fuseau
    run(centre.echeances())
    assert banc.lire(id_carte).etat is E.A_FAIRE


def test_bud_04_carte_couteuse_attend_confirmation(banc: Banc) -> None:
    banc.budgets = ConfigBudgets.model_validate({"confirmation_au_dela": 1.0})
    _depenser(banc, 3.0, carte="ancienne")
    id_carte = banc.carte()
    attente = run(banc.boucle(FauxModele([])).executer_une_carte())
    assert attente is not None and attente.statut is StatutBoucle.SUSPENDUE
    demande = banc.canal.demandes[-1]
    assert demande.nature is NatureDemande.CONFIRMATION_BUDGET
    assert demande.cout_estime == pytest.approx(3.0)
    run(banc.centre().traiter(commande(f"/approuver {demande.id}")))
    fin = run(banc.boucle(FauxModele([finale()])).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert banc.lire(id_carte).etat is E.TERMINE


def test_bud_04_confirmation_refusee_bloque_la_carte(banc: Banc) -> None:
    banc.budgets = ConfigBudgets.model_validate({"confirmation_au_dela": 1.0})
    _depenser(banc, 3.0, carte="ancienne")
    id_carte = banc.carte()
    run(banc.boucle(FauxModele([])).executer_une_carte())
    run(banc.centre().traiter(commande(f"/refuser {banc.canal.demandes[-1].id}")))
    fin = run(banc.boucle(FauxModele([])).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert banc.lire(id_carte).etat is E.BLOQUE


def test_bud_01_plafond_de_carte_par_defaut(banc: Banc) -> None:
    banc.budgets = ConfigBudgets.model_validate({"carte": {"cout": 0.015}})
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("lire")), outils(appel("lire", 1)), finale()])
    fin = run(banc.boucle(modele, [FauxOutil("lire", ["lecture"])]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert "Budget atteint" in fin.motif and banc.lire(id_carte).etat is E.BLOQUE


# --- Commandes (EF-HUM-07, 08) ---------------------------------------------------------------


# EF-KAN-09 : le kanban est aussi consultable depuis Telegram (« /kanban »).
def test_hum_07_commandes_minimales(banc: Banc) -> None:
    centre = banc.centre()
    assert "/statut" in run(centre.traiter(commande("/aide")))
    cree = run(centre.traiter(commande("/tache Estran Écrire la doc")))
    id_carte = cree.split()[1]
    assert banc.lire(id_carte).titre == "Écrire la doc"
    assert "Écrire la doc" in run(centre.traiter(commande("/kanban Estran")))
    assert "Priorité" in run(centre.traiter(commande(f"/priorite {id_carte} 1")))
    assert banc.lire(id_carte).priorite == 1
    statut = run(centre.traiter(commande("/statut@EstranBot")))
    assert "principal : inactif" in statut and "Approbations en attente : 0" in statut
    assert "Aucun plafond" in run(centre.traiter(commande("/budget")))
    assert "suspendu" in run(centre.traiter(commande("/pause")))
    assert "repris" in run(centre.traiter(commande("/reprise @principal")))
    assert "Aucune demande" in run(centre.traiter(commande("/approbations")))
    assert "inconnue" in run(centre.traiter(commande("/danser")))
    assert "Impossible" in run(centre.traiter(commande("/approuver 0000")))
    run(centre.traiter(commande("/arret")))
    assert banc.pilote.arret


def test_hum_08_texte_libre_transmis_a_l_agent(banc: Banc) -> None:
    reponse = run(banc.centre().traiter(commande("Pense à citer tes sources.")))
    assert "Transmis à principal" in reponse
    assert (AGENT, TypeMessage.MESSAGE, {"texte": "Pense à citer tes sources."}) in (
        banc.pilote.commandes
    )


# --- Routage dans la boucle (EF-ROUT) --------------------------------------------------------


@dataclass
class FauxModeleForce(FauxModele):
    forces: list[str] = field(default_factory=list)

    async def generer_pour_modele(
        self, nom: str, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.forces.append(nom)
        return await self.generer_pour_niveau(Niveau.STANDARD, messages, outils, parametres)


class Casse(FauxOutil):
    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        raise RuntimeError("disque plein")


def test_rout_09_decision_journalisee_dans_le_recu(banc: Banc) -> None:
    routeur = RouteurRegles(ConfigRoutage.model_validate(
        {"regles": [{"nom": "simple", "niveau": "leger", "si": {"etiquettes": ["tri"]}}]}
    ))  # fmt: skip
    id_carte = banc.carte("Trier la boîte #tri", niveau=None)
    fin = run(banc.boucle(FauxModele([finale()]), routeur=routeur).executer_une_carte())
    assert fin is not None and fin.recu is not None and fin.recu.niveau == "leger"
    assert fin.recu.routage is not None and fin.recu.routage["decideur"] == "regle:simple"
    assert banc.lire(id_carte).niveau == "leger"


def test_rout_08_modele_force_utilise(banc: Banc) -> None:
    banc.carte("Rédiger #modele:claude-expert")
    modele = FauxModeleForce([finale()])
    fin = run(banc.boucle(modele, routeur=RouteurRegles()).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert modele.forces == ["claude-expert"]


def test_rout_05_06_erreurs_d_outil_repetees_escaladent_puis_bloquent(banc: Banc) -> None:
    casse = Casse("casse", ["lecture"])
    id_carte = banc.carte(niveau="standard")
    scenario = [outils(appel("casse", i, n=i)) for i in range(3)]
    fin = run(banc.boucle(FauxModele(scenario), [casse]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.ECHOUEE
    assert "3 erreurs d'outil" in fin.motif
    carte = banc.lire(id_carte)
    assert (carte.etat, carte.niveau, carte.nb_escalades) == (E.EN_COURS, "expert", 1)

    # Deuxième échec au niveau expert, puis troisième : plafond de 2 dépassé, carte bloquée.
    for _ in range(2):
        scenario = [outils(appel("casse", i, n=i)) for i in range(3)]
        run(banc.boucle(FauxModele(scenario), [casse]).executer_une_carte())
    carte = banc.lire(id_carte)
    assert carte.etat is E.BLOQUE and "Escalades épuisées" in (carte.motif or "")
    assert any("bloquée" in t and "Escalades" in t for t in banc.canal.envoyes)


def test_rout_05_une_reussite_remet_le_compteur_a_zero(banc: Banc) -> None:
    casse, lire = Casse("casse", ["lecture"]), FauxOutil("lire", ["lecture"])
    banc.carte()
    scenario = [outils(appel("casse", 0, n=0)), outils(appel("casse", 1, n=1)),
                outils(appel("lire")), outils(appel("casse", 2, n=2)), finale()]  # fmt: skip
    fin = run(banc.boucle(FauxModele(scenario), [casse, lire]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE

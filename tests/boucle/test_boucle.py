"""Boucle agentique : étapes, reprise après crash sans action en double, garde-fous (1.5).

Les tests branchent la boucle sur le vrai kanban et le vrai journal SQLite ; seuls le modèle,
les outils et le validateur sont simulés. Un crash du processus est simulé par une exception
``Crash`` (``BaseException``, que la boucle ne rattrape pas), puis une boucle neuve, sur les
mêmes fichiers, reprend après l'expiration du bail.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ErreurModelesIndisponibles, ResultatAppel
from estran.core.boucle import (
    BoucleAgentique,
    FileMessagesProprietaire,
    PolitiqueParDefaut,
    ValidateurModele,
    cle_idempotence,
    lire_verdict,
)
from estran.core.config import ConfigBoucle
from estran.core.registre_modeles import Role
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.types import (
    Acteur,
    Carte,
    DecisionApprobation,
    EtatCarte,
    Evaluation,
    MessageModele,
    ModeValidation,
    Niveau,
    ReponseModele,
    StatutAction,
    StatutBoucle,
    Verdict,
)
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.persistance import DossierDonnees, initialiser

E = EtatCarte
AGENT = "principal"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Crash(BaseException):
    """Arrêt brutal du processus au milieu d'une boucle."""


class Horloge:
    def __init__(self) -> None:
        self.a = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.a

    def avancer(self, secondes: float) -> None:
        self.a += timedelta(seconds=secondes)


def appel(nom: str, i: int = 0, **arguments: Any) -> dict[str, Any]:
    return {"id": f"appel-{nom}-{i}", "nom": nom, "arguments": arguments}


Etape = ReponseModele | Exception | BaseException | Callable[[], ReponseModele]


@dataclass
class FauxModele:
    """Rejoue un scénario de réponses ; garde les messages reçus à chaque appel."""

    scenario: list[Etape]
    recus: list[list[MessageModele]] = field(default_factory=list)
    niveaux: list[Niveau] = field(default_factory=list)

    async def generer_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.recus.append(list(messages))
        self.niveaux.append(niveau)
        etape = self.scenario.pop(0)
        if isinstance(etape, BaseException):
            raise etape
        reponse = etape() if callable(etape) else etape
        return ResultatAppel(reponse=reponse, modele=f"modele-{niveau}")


def finale(texte: str = "Travail terminé.", cout: float = 0.01) -> ReponseModele:
    return ReponseModele(contenu=texte, tokens_entree=100, tokens_sortie=20, cout=cout)


def outils(*appels: dict[str, Any], texte: str = "", cout: float = 0.01) -> ReponseModele:
    return ReponseModele(contenu=texte, appels_outils=list(appels), tokens_entree=50,
                         tokens_sortie=10, cout=cout)  # fmt: skip


@dataclass
class FauxOutil:
    nom: str
    risque: str = "lecture"
    resultat: Any = "ok"
    executions: list[dict[str, Any]] = field(default_factory=list)
    crash: bool = False
    pendant: Callable[[], None] | None = None

    def decrire(self) -> dict[str, Any]:
        return {"nom": self.nom, "description": f"Outil {self.nom}", "risque": self.risque,
                "parametres": {"type": "object", "properties": {}}}  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        self.executions.append({"parametres": parametres, **contexte})
        if self.pendant is not None:
            self.pendant()
        if self.crash:
            self.crash = False
            raise Crash
        if isinstance(self.resultat, Exception):
            raise self.resultat
        return self.resultat


@dataclass
class OutilVerifie(FauxOutil):
    constat: str | None = "déjà fait"
    verifications: int = 0

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        self.verifications += 1
        return self.constat


@dataclass
class FauxValidateur:
    verdicts: list[bool] = field(default_factory=lambda: [True])
    recus: list[tuple[str, str]] = field(default_factory=list)

    async def valider(self, carte: Carte, resultat: str) -> Verdict:
        self.recus.append((carte.id, resultat))
        valide = self.verdicts.pop(0) if self.verdicts else True
        return Verdict(valide=valide, score=1.0 if valide else 0.2,
                       motif="Conforme." if valide else "Il manque les tests.")  # fmt: skip


class FauxCanal:
    def __init__(self) -> None:
        self.envoyes: list[str] = []

    async def envoyer(self, texte: str) -> None:
        self.envoyes.append(texte)


class FausseCuration:
    def __init__(self) -> None:
        self.deltas: list[dict[str, Any]] = []

    async def traiter(self, delta: dict[str, Any]) -> None:
        self.deltas.append(delta)


class Interdire:
    async def evaluer(self, action: dict[str, Any], contexte: dict[str, Any]) -> Evaluation:
        return Evaluation(decision=DecisionApprobation.INTERDIT, motif="Interdit par le test.")

    def outil_permis(self, outil: str, agent: str, projet: str | None) -> bool:
        return True


@dataclass
class Banc:
    """Données d'un agent et de quoi monter une boucle (ou la remonter après un crash)."""

    dossier: DossierDonnees
    horloge: Horloge
    ouverts: list[Any] = field(default_factory=list)

    def kanban(self) -> KanbanSQLite:
        k = KanbanSQLite(self.dossier.agent_db(AGENT), horloge=self.horloge)
        self.ouverts.append(k)
        return k

    def journal(self) -> JournalBoucleSQLite:
        j = JournalBoucleSQLite(self.dossier.agent_db(AGENT), self.dossier.objets,
                                horloge=self.horloge)  # fmt: skip
        self.ouverts.append(j)
        return j

    def boucle(self, modele: FauxModele, **options: Any) -> BoucleAgentique:
        options.setdefault("validateur", FauxValidateur())
        options.setdefault("config", ConfigBoucle(bail_s=60))
        return BoucleAgentique(agent=AGENT, kanban=self.kanban(), journal=self.journal(),
                               generateur=modele, horloge=self.horloge, **options)  # fmt: skip

    def carte(self, titre: str = "Écrire le rapport", **champs: Any) -> str:
        champs.setdefault("niveau", "standard")
        champs.setdefault("mode_validation", ModeValidation.AUTO_EVALUATION)
        return run(self.kanban().creer(Carte(projet="Estran", titre=titre, **champs)))

    def lire(self, id_carte: str) -> Carte:
        return run(self.kanban().lire(id_carte))

    def crash(self) -> None:
        """Le processus meurt : les connexions sont perdues et le bail finit par expirer."""
        self.horloge.avancer(120)


@pytest.fixture
def banc(tmp_path: Path) -> Iterator[Banc]:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    b = Banc(dossier, Horloge())
    yield b
    for objet in b.ouverts:
        objet.fermer()


# --- Parcours nominal ------------------------------------------------------------------------


def test_boucle_complete_jusqu_au_recu(banc: Banc) -> None:
    lire = FauxOutil("lire", resultat={"lignes": 3})
    modele = FauxModele([outils(appel("lire", chemin="a.md")), finale("Rapport écrit.")])
    validateur = FauxValidateur()
    curation = FausseCuration()
    id_carte = banc.carte(criteres=["trois sections"])
    boucle = banc.boucle(modele, outils=[lire], validateur=validateur, curation=curation)

    resultat = run(boucle.executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert banc.lire(id_carte).etat is E.TERMINE
    # Préparation dans un ordre fixe : consignes, puis bloc carte avec ses critères.
    premiers = modele.recus[0]
    assert premiers[0].role == "system"
    assert "Écrire le rapport" in str(premiers[-1].contenu)
    assert "trois sections" in str(premiers[-1].contenu)
    # Le résultat d'outil revient au modèle, relié à son appel.
    retour = modele.recus[1][-1]
    assert (retour.role, retour.id_appel) == ("tool", "appel-lire-0")
    assert retour.contenu == '{"lignes": 3}'
    assert validateur.recus == [(id_carte, "Rapport écrit.")]
    # EF-KAN-08 : le reçu.
    recu = resultat.recu
    assert recu is not None
    assert (recu.tours, recu.niveau, recu.modeles) == (2, "standard", ["modele-standard"])
    assert recu.cout == pytest.approx(0.02)
    assert (recu.tokens_entree, recu.tokens_sortie) == (150, 30)
    assert [(a["outil"], a["statut"]) for a in recu.actions] == [("lire", "faite")]
    assert recu.verdict is not None and recu.verdict.valide
    journal = banc.journal()
    assert run(journal.lire_recu(resultat.boucle)) == recu
    assert run(journal.dernier_point(resultat.boucle)).etape == "cloture"  # type: ignore[union-attr]
    assert run(journal.boucle_ouverte(id_carte)) is None
    # EF-CUR-01 : en fin de boucle, le delta part au curateur (résultat, verdict, actions et
    # leurs erreurs, retours du propriétaire).
    run(boucle.attendre_curations())
    delta = curation.deltas[0]
    assert {"resultat", "verdict", "actions", "paroles_proprietaire"} <= set(delta)
    # ADR 0095 : la carte créée par le propriétaire compte parmi ses paroles, pas le résultat.
    titre = run(banc.kanban().lire(id_carte)).titre  # type: ignore[union-attr]
    assert titre in delta["paroles_proprietaire"]
    assert "Rapport écrit." not in delta["paroles_proprietaire"]
    assert (delta["resultat"], delta["boucle"], delta["projet"]) == (
        "Rapport écrit.",
        resultat.boucle,
        "Estran",
    )
    assert delta["actions"][0]["outil"] == "lire"


# EF-KAN-01 : le kanban de l'agent est la seule source de son travail : sans carte, rien.
def test_rien_a_faire(banc: Banc) -> None:
    assert run(banc.boucle(FauxModele([])).executer_une_carte()) is None


def test_routage_sans_niveau_prend_le_niveau_standard_et_le_note(banc: Banc) -> None:
    id_carte = banc.carte(niveau=None)
    modele = FauxModele([finale()])
    run(banc.boucle(modele).executer_une_carte())
    assert modele.niveaux == [Niveau.STANDARD]
    assert banc.lire(id_carte).niveau == "standard"


def test_ef_rout_08_sans_routeur_le_niveau_de_la_carte_est_suivi(banc: Banc) -> None:
    """Sans routeur, le niveau posé sur la carte par le propriétaire est suivi tel quel. Avec
    le routeur (4.4), c'est lui qui applique les forçages : voir tests/controle/test_routage."""
    banc.carte(niveau="expert")
    modele = FauxModele([finale()])
    run(banc.boucle(modele).executer_une_carte())
    assert modele.niveaux == [Niveau.EXPERT]


# --- Reprise sans action en double (EF-QUA-01, ET-BCL-01) -----------------------------------


def test_qua_01_crash_apres_une_action_faite_ne_la_refait_pas(banc: Banc) -> None:
    ecrire = FauxOutil("ecrire", risque="lecture")
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("ecrire", fichier="r.md")), Crash()])
    with pytest.raises(Crash):
        run(banc.boucle(modele, outils=[ecrire]).executer_une_carte())
    assert banc.lire(id_carte).etat is E.EN_COURS
    banc.crash()

    reprise = FauxModele([finale()])
    resultat = run(banc.boucle(reprise, outils=[ecrire]).executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert len(ecrire.executions) == 1
    # La reprise repart du dernier point : le résultat de l'outil est déjà dans le contexte.
    assert reprise.recus[0][-1].role == "tool"
    assert banc.lire(id_carte).etat is E.TERMINE


def test_qua_01_crash_entre_reponse_et_outils_rejoue_les_memes_cles(banc: Banc) -> None:
    premier = FauxOutil("lire")
    second = FauxOutil("lire2", crash=True)
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("lire", 0, x=1), appel("lire2", 1, y=2))])
    with pytest.raises(Crash):
        run(banc.boucle(modele, outils=[premier, second]).executer_une_carte())
    banc.crash()

    # « lire2 » était en cours (outil de lecture, sans vérification) : la carte attend.
    resultat = run(banc.boucle(FauxModele([]), outils=[premier, second]).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.SUSPENDUE
    assert len(premier.executions) == 1  # faite : pas refaite au rejeu
    carte = banc.lire(id_carte)
    assert carte.etat is E.EN_ATTENTE_APPROBATION
    assert "lire2" in (carte.motif or "")
    cle = cle_idempotence(resultat.boucle, 1, 1, "lire2", {"y": 2})
    assert premier.executions[0]["cle"] == cle_idempotence(resultat.boucle, 1, 0, "lire", {"x": 1})
    assert second.executions[0]["cle"] == cle


def test_et_bcl_01_action_inconnue_part_en_approbation_puis_reprend(banc: Banc) -> None:
    envoyer = FauxOutil("envoyer", crash=True)
    canal = FauxCanal()
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("envoyer", a="b"))])
    with pytest.raises(Crash):
        run(banc.boucle(modele, outils=[envoyer]).executer_une_carte())
    banc.crash()

    resultat = run(banc.boucle(FauxModele([]), outils=[envoyer], canal=canal).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.SUSPENDUE
    assert banc.lire(id_carte).etat is E.EN_ATTENTE_APPROBATION
    assert canal.envoyes and "envoyer" in canal.envoyes[0]
    actions = run(banc.journal().actions(resultat.boucle))
    assert [a.statut for a in actions] == [StatutAction.INCONNUE]

    # Le propriétaire a vérifié et remet la carte « En cours ».
    run(banc.kanban().transitionner(id_carte, E.EN_COURS, acteur=Acteur.PROPRIETAIRE))
    suite = FauxModele([finale()])
    fin = run(banc.boucle(suite, outils=[envoyer]).executer_une_carte())

    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert len(envoyer.executions) == 1  # jamais refaite automatiquement
    assert "État inconnu" in str(suite.recus[0][-1].contenu)
    assert run(banc.journal().actions(fin.boucle))[0].statut is StatutAction.ECHOUEE


def test_et_bcl_01_action_inconnue_verifiee_par_l_outil(banc: Banc) -> None:
    envoyer = OutilVerifie("envoyer", crash=True, constat="message 42 envoyé")
    banc.carte()
    with pytest.raises(Crash):
        run(banc.boucle(FauxModele([outils(appel("envoyer"))]), outils=[envoyer])
            .executer_une_carte())  # fmt: skip
    banc.crash()

    suite = FauxModele([finale()])
    fin = run(banc.boucle(suite, outils=[envoyer]).executer_une_carte())

    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert (len(envoyer.executions), envoyer.verifications) == (1, 1)
    assert suite.recus[0][-1].contenu == "message 42 envoyé"


def test_et_bcl_01_action_verifiee_non_faite_est_relancee(banc: Banc) -> None:
    envoyer = OutilVerifie("envoyer", crash=True, constat=None)
    banc.carte()
    with pytest.raises(Crash):
        run(banc.boucle(FauxModele([outils(appel("envoyer"))]), outils=[envoyer])
            .executer_une_carte())  # fmt: skip
    banc.crash()
    fin = run(banc.boucle(FauxModele([finale()]), outils=[envoyer]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert len(envoyer.executions) == 2
    assert run(banc.journal().actions(fin.boucle))[0].statut is StatutAction.FAITE


def test_qua_01_crash_pendant_la_validation_reprend_a_la_validation(banc: Banc) -> None:
    id_carte = banc.carte()

    class ValidateurQuiPlante(FauxValidateur):
        async def valider(self, carte: Carte, resultat: str) -> Verdict:
            raise Crash

    modele = FauxModele([finale("Fini.")])
    with pytest.raises(Crash):
        run(banc.boucle(modele, validateur=ValidateurQuiPlante()).executer_une_carte())
    assert banc.lire(id_carte).etat is E.EN_VALIDATION
    banc.crash()

    validateur = FauxValidateur()
    reprise = FauxModele([])  # aucun nouvel appel au modèle exécutant
    fin = run(banc.boucle(reprise, validateur=validateur).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert validateur.recus == [(id_carte, "Fini.")]
    assert banc.lire(id_carte).etat is E.TERMINE


# --- Approbation (EF-HUM-01 à 03, lot 1) -----------------------------------------------------


def test_action_sensible_attend_le_proprietaire(banc: Banc) -> None:
    publier = FauxOutil("publier", risque="ecriture")
    id_carte = banc.carte()
    modele = FauxModele([outils(appel("publier", page="x"))])
    resultat = run(banc.boucle(modele, outils=[publier]).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.SUSPENDUE
    assert publier.executions == []
    carte = banc.lire(id_carte)
    assert carte.etat is E.EN_ATTENTE_APPROBATION and carte.verrou_agent is None
    # Rien d'autre à faire tant que le propriétaire n'a pas répondu.
    assert run(banc.boucle(FauxModele([])).executer_une_carte()) is None

    run(banc.kanban().transitionner(id_carte, E.EN_COURS, acteur=Acteur.PROPRIETAIRE))
    suite = FauxModele([finale()])
    fin = run(banc.boucle(suite, outils=[publier]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert len(publier.executions) == 1
    assert fin.boucle == resultat.boucle  # même boucle, reprise après l'attente


def test_action_interdite_est_signalee_au_modele(banc: Banc) -> None:
    supprimer = FauxOutil("supprimer", risque="ecriture")
    modele = FauxModele([outils(appel("supprimer")), finale()])
    banc.carte()
    run(banc.boucle(modele, outils=[supprimer], politique=Interdire()).executer_une_carte())
    assert supprimer.executions == []
    assert "refusée" in str(modele.recus[1][-1].contenu)


def test_outil_inconnu_ou_en_erreur_est_signale_au_modele(banc: Banc) -> None:
    casse = FauxOutil("casse", resultat=RuntimeError("disque plein"))
    modele = FauxModele([outils(appel("absent"), appel("casse", 1)), finale()])
    banc.carte()
    fin = run(banc.boucle(modele, outils=[casse]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert "outil inconnu" in str(modele.recus[1][-2].contenu)
    assert "disque plein" in str(modele.recus[1][-1].contenu)


def test_politique_par_defaut() -> None:
    p = PolitiqueParDefaut()
    assert run(p.evaluer({"risque": "lecture"}, {})).decision is DecisionApprobation.AUTORISE
    assert run(p.evaluer({"categories": ["lecture"]}, {})).decision is DecisionApprobation.AUTORISE
    assert run(p.evaluer({"risque": "ecriture"}, {})).decision is DecisionApprobation.A_APPROUVER
    assert run(p.evaluer({}, {})).decision is DecisionApprobation.A_APPROUVER


# --- Messages du propriétaire (ET-BCL-03, EF-HUM-08) -----------------------------------------


def test_et_bcl_03_message_recu_pendant_un_tour_lu_au_prochain_appel(banc: Banc) -> None:
    file = FileMessagesProprietaire()
    lire = FauxOutil("lire", pendant=lambda: file.deposer("Ajoute une conclusion."))
    modele = FauxModele([outils(appel("lire")), finale()])
    banc.carte()
    run(banc.boucle(modele, outils=[lire], messages=file).executer_une_carte())
    # Pas lu au premier appel, lu au suivant, après le résultat de l'outil en cours.
    assert all("conclusion" not in str(m.contenu) for m in modele.recus[0])
    dernier = modele.recus[1][-1]
    assert dernier.role == "user"
    assert "<message_proprietaire>" in str(dernier.contenu)
    assert "Ajoute une conclusion." in str(dernier.contenu)
    assert len(lire.executions) == 1 and len(file) == 0


# --- Garde-fous (ET-BCL-04, EF-HUM-09) -------------------------------------------------------


def test_et_bcl_04_meme_appel_repete_declenche_le_coupe_circuit(banc: Banc) -> None:
    lire = FauxOutil("lire")
    canal = FauxCanal()
    modele = FauxModele([outils(appel("lire", i, f="a"), texte=f"essai {i}") for i in range(5)])
    id_carte = banc.carte()
    config = ConfigBoucle(bail_s=60, repetitions_identiques_max=3)
    fin = run(banc.boucle(modele, outils=[lire], canal=canal, config=config).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert len(lire.executions) == 2  # le 3e appel identique n'est pas exécuté
    carte = banc.lire(id_carte)
    assert carte.etat is E.BLOQUE and "Coupe-circuit" in (carte.motif or "")
    assert canal.envoyes and "bloquée" in canal.envoyes[0]
    assert fin.recu is not None and fin.recu.statut is StatutBoucle.INTERROMPUE
    assert fin.coupe_circuit  # le superviseur suspendra l'agent


def test_et_bcl_04_tours_sans_element_nouveau_declenchent_le_coupe_circuit(banc: Banc) -> None:
    lire = FauxOutil("lire", resultat="rien de neuf")
    modele = FauxModele([outils(appel("lire", i, page=i), texte="Je cherche.") for i in range(9)])
    id_carte = banc.carte()
    config = ConfigBoucle(bail_s=60, tours_sans_progres_max=2)
    fin = run(banc.boucle(modele, outils=[lire], config=config).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert len(lire.executions) == 3  # 1 tour utile puis 2 tours sans nouveauté
    assert "sans élément nouveau" in (banc.lire(id_carte).motif or "")
    assert fin.coupe_circuit


def test_et_bcl_04_les_compteurs_survivent_a_un_crash(banc: Banc) -> None:
    lire = FauxOutil("lire")
    config = ConfigBoucle(bail_s=60, repetitions_identiques_max=3)
    banc.carte()
    modele = FauxModele([outils(appel("lire", 0, f="a")), outils(appel("lire", 1, f="a")),
                         Crash()])  # fmt: skip
    with pytest.raises(Crash):
        run(banc.boucle(modele, outils=[lire], config=config).executer_une_carte())
    banc.crash()
    suite = FauxModele([outils(appel("lire", 2, f="a"))])
    fin = run(banc.boucle(suite, outils=[lire], config=config).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert len(lire.executions) == 2


def test_budget_atteint_bloque_la_carte(banc: Banc) -> None:
    id_carte = banc.carte(budget=0.05)
    modele = FauxModele([outils(appel("lire"), cout=0.06)])
    fin = run(banc.boucle(modele, outils=[FauxOutil("lire")]).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert banc.lire(id_carte).etat is E.BLOQUE
    assert "Budget" in (banc.lire(id_carte).motif or "")


def test_nombre_de_tours_maximal_passe_a_la_validation(banc: Banc) -> None:
    validateur = FauxValidateur()
    modele = FauxModele([outils(appel("lire", i, n=i), texte=f"étape {i}") for i in range(2)])
    banc.carte()
    config = ConfigBoucle(bail_s=60, tours_max=2)
    boucle = banc.boucle(modele, outils=[FauxOutil("lire")], validateur=validateur, config=config)
    fin = run(boucle.executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert validateur.recus[0][1] == "étape 1"


def test_erreur_permanente_du_modele_bloque_la_carte(banc: Banc) -> None:
    id_carte = banc.carte()
    modele = FauxModele([ErreurPermanente("contexte trop long")])
    fin = run(banc.boucle(modele).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.INTERROMPUE
    assert banc.lire(id_carte).etat is E.BLOQUE


def test_modeles_indisponibles_reportent_la_boucle(banc: Banc) -> None:
    id_carte = banc.carte()
    modele = FauxModele([ErreurModelesIndisponibles("tous en panne", [])])
    report = run(banc.boucle(modele).executer_une_carte())
    assert report is not None and report.statut is StatutBoucle.EN_COURS
    carte = banc.lire(id_carte)
    assert carte.etat is E.EN_COURS and carte.verrou_agent is None
    fin = run(banc.boucle(FauxModele([finale()])).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert fin.boucle == report.boucle


def test_bail_perdu_abandonne_la_carte_sans_y_toucher(banc: Banc) -> None:
    id_carte = banc.carte()
    boucle = banc.boucle(FauxModele([finale()]))

    async def refuser(*_: Any) -> bool:
        return False

    boucle._ordonnanceur.renouveler_bail = refuser  # type: ignore[method-assign]
    fin = run(boucle.executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.ABANDONNEE
    assert banc.lire(id_carte).etat is E.EN_COURS


# --- Validation et escalade (EF-KAN-06, EF-ROUT-05) ------------------------------------------


def test_echec_de_validation_escalade_puis_reussit(banc: Banc) -> None:
    id_carte = banc.carte()
    validateur = FauxValidateur([False, True])
    premier = FauxModele([finale("Brouillon.")])
    fin = run(banc.boucle(premier, validateur=validateur).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.ECHOUEE
    carte = banc.lire(id_carte)
    assert (carte.etat, carte.niveau, carte.nb_escalades) == (E.EN_COURS, "expert", 1)
    assert carte.verrou_agent is None

    second = FauxModele([finale("Version complète.")])
    fin2 = run(banc.boucle(second, validateur=validateur).executer_une_carte())
    assert fin2 is not None and fin2.statut is StatutBoucle.TERMINEE
    assert fin2.boucle != fin.boucle
    assert second.niveaux == [Niveau.EXPERT]
    assert "Il manque les tests." in str(second.recus[0][-1].contenu)


def test_ef_rout_06_escalades_epuisees_bloquent_et_previennent(banc: Banc) -> None:
    id_carte = banc.carte(niveau="leger")
    validateur = FauxValidateur([False, False, False])
    canal = FauxCanal()
    for attendu in ("standard", "expert"):
        fin = run(banc.boucle(FauxModele([finale("Essai.")]), validateur=validateur,
                              canal=canal).executer_une_carte())  # fmt: skip
        assert fin is not None and fin.statut is StatutBoucle.ECHOUEE
        assert banc.lire(id_carte).niveau == attendu
    assert canal.envoyes == []
    # Plafond par défaut : 2 escalades. Le troisième échec bloque et prévient le propriétaire.
    run(banc.boucle(FauxModele([finale("Essai.")]), validateur=validateur,
                    canal=canal).executer_une_carte())  # fmt: skip
    carte = banc.lire(id_carte)
    assert carte.etat is E.BLOQUE and (carte.motif or "").startswith("Escalades épuisées")
    assert len(canal.envoyes) == 1 and "bloquée" in canal.envoyes[0]


def test_validation_humaine_attend_le_proprietaire(banc: Banc) -> None:
    validateur = FauxValidateur()
    id_carte = banc.carte(mode_validation=ModeValidation.HUMAIN)
    fin = run(banc.boucle(FauxModele([finale()]), validateur=validateur).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.SUSPENDUE
    assert banc.lire(id_carte).etat is E.EN_ATTENTE_APPROBATION

    run(banc.kanban().transitionner(id_carte, E.EN_COURS, acteur=Acteur.PROPRIETAIRE))
    fin2 = run(banc.boucle(FauxModele([]), validateur=validateur).executer_une_carte())
    assert fin2 is not None and fin2.statut is StatutBoucle.TERMINEE
    assert validateur.recus == []  # c'est le propriétaire qui a validé
    assert banc.lire(id_carte).etat is E.TERMINE


@dataclass
class FauxRole:
    texte: str
    roles: list[Role] = field(default_factory=list)

    async def generer_pour_role(
        self, role: Role, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.roles.append(role)
        return ResultatAppel(reponse=ReponseModele(contenu=self.texte), modele="validation")


def test_validateur_modele_utilise_le_role_validation() -> None:
    faux = FauxRole('Voici : {"valide": true, "score": 0.9, "motif": "ok"}')
    verdict = run(ValidateurModele(faux).valider(Carte(projet="p", titre="t"), "résultat"))
    assert verdict == Verdict(valide=True, score=0.9, motif="ok")
    assert faux.roles == [Role.VALIDATION]


@pytest.mark.parametrize("texte", ["pas de json", '{"valide": "oui"}', "{cassé"])
def test_verdict_illisible_vaut_refus(texte: str) -> None:
    verdict = lire_verdict(texte)
    assert not verdict.valide and "illisible" in verdict.motif


def test_cle_idempotence_stable_et_distincte() -> None:
    a = cle_idempotence("b", 1, 0, "o", {"x": 1, "y": 2})
    assert a == cle_idempotence("b", 1, 0, "o", {"y": 2, "x": 1})
    assert a != cle_idempotence("b", 2, 0, "o", {"x": 1, "y": 2})
    assert a != cle_idempotence("b", 1, 1, "o", {"x": 1, "y": 2})


# --- Compaction (lot 2, ADR 0017) -----------------------------------------------------------


class FausseCompaction:
    """Remplace tout résultat d'outil par « [compacté] » et note le contexte reçu."""

    def __init__(self) -> None:
        self.contextes: list[dict[str, Any]] = []

    async def reduire(
        self, messages: Sequence[MessageModele], contexte: dict[str, Any]
    ) -> list[MessageModele]:
        self.contextes.append(contexte)
        return [
            m.model_copy(update={"contenu": "[compacté]"}) if m.role == "tool" else m
            for m in messages
        ]


def test_ef_cmp_compaction_apres_chaque_tour(banc: Banc) -> None:
    lire = FauxOutil("lire", resultat="contenu volumineux")
    modele = FauxModele([outils(appel("lire", chemin="a")), finale("Fini.")])
    compaction = FausseCompaction()
    id_carte = banc.carte()
    boucle = banc.boucle(modele, outils=[lire], compaction=compaction)

    resultat = run(boucle.executer_une_carte())

    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert modele.recus[1][-1].contenu == "[compacté]"
    (ctx,) = compaction.contextes
    assert (ctx["projet"], ctx["carte"], ctx["niveau"]) == ("Estran", id_carte, "standard")


def test_une_compaction_qui_leve_ne_casse_pas_la_boucle(banc: Banc) -> None:
    class Cassee:
        async def reduire(self, messages: Any, contexte: Any) -> list[MessageModele]:
            raise RuntimeError("panne")

    modele = FauxModele([outils(appel("lire", chemin="a")), finale("Fini.")])
    banc.carte()
    boucle = banc.boucle(modele, outils=[FauxOutil("lire")], compaction=Cassee())
    resultat = run(boucle.executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE


class FausseCoordination:
    def __init__(self) -> None:
        self.closes: list[tuple[str, str, str]] = []

    async def delegations(self, carte: str) -> list[dict[str, Any]]:
        return [{"requete": "r1", "destinataire": "beta", "cout": 0.5}]

    async def apres_cloture(self, carte: Carte, recu: Any, resultat: str) -> None:
        self.closes.append((carte.id, recu.boucle, resultat))


def test_coordination_avertie_a_la_cloture_et_reçu_avec_delegations(banc: Banc) -> None:
    coordination = FausseCoordination()
    id_carte = banc.carte()
    boucle = banc.boucle(FauxModele([finale("Fait.")]), coordination=coordination)
    resultat = run(boucle.executer_une_carte())
    assert resultat is not None and resultat.recu is not None
    assert resultat.recu.delegations == [{"requete": "r1", "destinataire": "beta", "cout": 0.5}]
    assert coordination.closes == [(id_carte, resultat.boucle, "Fait.")]


def test_ef_cmpt_02_descriptions_des_competences_dans_les_consignes(banc: Banc) -> None:
    async def competences() -> str:
        return "<competences>\n- publier : quand publier une version\n</competences>"

    modele = FauxModele([finale("Fini.")])
    banc.carte()
    boucle = banc.boucle(modele, competences=competences)
    run(boucle.executer_une_carte())
    systeme = modele.recus[0][0]
    assert systeme.role == "system"
    assert systeme.contenu.endswith("- publier : quand publier une version\n</competences>")


def test_des_competences_indisponibles_ne_cassent_pas_la_boucle(banc: Banc) -> None:
    async def competences() -> str:
        raise RuntimeError("commun.db verrouillée")

    modele = FauxModele([finale("Fini.")])
    banc.carte()
    resultat = run(banc.boucle(modele, competences=competences).executer_une_carte())
    assert resultat is not None and resultat.statut is StatutBoucle.TERMINEE
    assert "<competences>" not in str(modele.recus[0][0].contenu)


def test_reprise_apres_approbation_ne_recompte_pas_appel_deja_fait(banc: Banc) -> None:
    lire = FauxOutil("lire")
    publier = FauxOutil("publier", risque="ecriture")
    id_carte = banc.carte()
    config = ConfigBoucle(bail_s=60, repetitions_identiques_max=3)
    # Tour 1 : lire(f="a") (1re fois). Tour 2 : lire(f="a") déjà fait puis publier (en attente).
    modele = FauxModele(
        [
            outils(appel("lire", 0, f="a")),
            outils(appel("lire", 1, f="a"), appel("publier", 2, page="x")),
        ]
    )
    suspendue = run(banc.boucle(modele, outils=[lire, publier], config=config).executer_une_carte())
    assert suspendue is not None and suspendue.statut is StatutBoucle.SUSPENDUE
    assert len(lire.executions) == 2 and publier.executions == []

    # Reprise après approbation : lire #1 est déjà FAITE (ne doit pas être recompté),
    # puis un 3e tour avec lire(f="a") ne doit pas déclencher de faux coupe-circuit.
    run(banc.kanban().transitionner(id_carte, E.EN_COURS, acteur=Acteur.PROPRIETAIRE))
    suite = FauxModele([outils(appel("lire", 3, f="a")), finale("Terminé.")])
    fin = run(banc.boucle(suite, outils=[lire, publier], config=config).executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert not fin.coupe_circuit
    assert len(lire.executions) == 3 and len(publier.executions) == 1


def test_tours_max_recupere_dernier_texte_non_vide(banc: Banc) -> None:
    validateur = FauxValidateur()
    modele = FauxModele(
        [
            outils(appel("lire", 0, n=0), texte="Analyse utile."),
            outils(appel("lire", 1, n=1), texte=""),
        ]
    )
    banc.carte()
    config = ConfigBoucle(bail_s=60, tours_max=2)
    boucle = banc.boucle(modele, outils=[FauxOutil("lire")], validateur=validateur, config=config)
    fin = run(boucle.executer_une_carte())
    assert fin is not None and fin.statut is StatutBoucle.TERMINEE
    assert validateur.recus[0][1] == "Analyse utile."

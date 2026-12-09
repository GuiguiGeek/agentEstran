"""Recette du lot 1 : reprise par injection de pannes (étape 1.10, EF-QUA-01, ET-BCL-01).

Spécifications techniques 13.1, niveau « Reprise » : arrêt brutal à chaque étape de la boucle
puis redémarrage, et vérification qu'aucune action n'est doublée.

Le test déroule une première fois le scénario sans panne et compte chaque appel fait par la
boucle à ses dépendances (kanban, journal, modèle, outils, validateur). Puis, pour chacun de ces
points et pour deux moments (juste avant l'appel, juste après qu'il a abouti), il rejoue le
scénario sur des données neuves en tuant la boucle à cet endroit, et la remonte, sur les mêmes
fichiers, jusqu'à ce que la carte soit terminée. Invariants vérifiés :

- la carte finit « Terminé », avec un seul reçu et une seule boucle ;
- l'effet externe vérifiable (``envoyer``) a eu lieu exactement une fois ;
- l'effet non vérifiable (``publier``) n'a jamais été refait sans le propriétaire : après une
  panne au milieu, la carte attend son approbation, et il n'a eu lieu qu'une fois au plus.

Les dépendances sont les vraies implémentations SQLite ; seuls le modèle, les outils et le
validateur sont simulés, de façon déterministe et sans état (ils répondent d'après les messages
reçus), comme un vrai modèle rejoué.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Coroutine, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from estran.core.appel_modeles import ResultatAppel
from estran.core.boucle import BoucleAgentique
from estran.core.config import ConfigBoucle
from estran.interfaces.types import (
    Acteur,
    Carte,
    EtatCarte,
    MessageModele,
    ModeValidation,
    Niveau,
    ReponseModele,
    StatutBoucle,
    Verdict,
)
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.persistance import DossierDonnees, initialiser

AGENT = "principal"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class Crash(BaseException):
    """Arrêt brutal du processus : ni la boucle ni ses ``finally`` métier ne le rattrapent."""


@dataclass
class Piege:
    """Compte les points d'injection et provoque la panne au point ``cible``."""

    cible: int | None = None
    apres: bool = False
    compte: int = 0
    noms: list[str] = field(default_factory=list)

    def avant_appel(self, nom: str) -> None:
        self.compte += 1
        self.noms.append(nom)
        if self.compte == self.cible and not self.apres:
            self.cible = None
            raise Crash(nom)

    def apres_appel(self) -> None:
        if self.compte == self.cible and self.apres:
            self.cible = None
            raise Crash(self.noms[-1])


class Intercepteur:
    """Enveloppe un kanban ou un journal : chaque méthode asynchrone est un point de panne."""

    def __init__(self, cible: Any, piege: Piege, nom: str) -> None:
        self._cible = cible
        self._piege = piege
        self._nom = nom

    def __getattr__(self, attribut: str) -> Any:
        valeur = getattr(self._cible, attribut)
        if not inspect.iscoroutinefunction(valeur):
            return valeur

        async def piegee(*args: Any, **kwargs: Any) -> Any:
            self._piege.avant_appel(f"{self._nom}.{attribut}")
            resultat = await valeur(*args, **kwargs)
            self._piege.apres_appel()
            return resultat

        return piegee


@dataclass
class Monde:
    """Ce qui survit à un crash : les effets externes réellement produits."""

    envois: list[str] = field(default_factory=list)  # clés d'idempotence
    publications: list[str] = field(default_factory=list)


@dataclass
class Modele:
    """Sans état : demande les deux actions, puis conclut dès qu'il voit leurs résultats."""

    piege: Piege

    async def generer_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (), parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:  # fmt: skip
        self.piege.avant_appel("modele.generer")
        if any(m.role == "tool" for m in messages):
            reponse = ReponseModele(contenu="Rapport envoyé et publié.", tokens_entree=80,
                                    tokens_sortie=10, cout=0.01)  # fmt: skip
        else:
            appels = [
                {"id": "a0", "nom": "envoyer", "arguments": {"a": "direction"}},
                {"id": "a1", "nom": "publier", "arguments": {"page": "rapport"}},
            ]
            reponse = ReponseModele(contenu="", appels_outils=appels, tokens_entree=50,
                                    tokens_sortie=10, cout=0.01)  # fmt: skip
        self.piege.apres_appel()
        return ResultatAppel(reponse=reponse, modele="modele-standard")


@dataclass
class Envoyer:
    """Effet externe vérifiable : l'outil sait dire, par la clé, si l'envoi a eu lieu."""

    piege: Piege
    monde: Monde

    def decrire(self) -> dict[str, Any]:
        return {"nom": "envoyer", "description": "Envoie un message", "risque": "lecture",
                "parametres": {"type": "object", "properties": {}}}  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        self.piege.avant_appel("outil.envoyer")
        self.monde.envois.append(contexte["cle"])
        self.piege.apres_appel()
        return "envoyé"

    async def verifier(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> str | None:
        self.piege.avant_appel("outil.envoyer.verifier")
        constat = "déjà envoyé" if contexte["cle"] in self.monde.envois else None
        self.piege.apres_appel()
        return constat


@dataclass
class Publier:
    """Effet externe non vérifiable : seul le propriétaire peut dire s'il a eu lieu."""

    piege: Piege
    monde: Monde

    def decrire(self) -> dict[str, Any]:
        return {"nom": "publier", "description": "Publie une page", "risque": "lecture",
                "parametres": {"type": "object", "properties": {}}}  # fmt: skip

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        self.piege.avant_appel("outil.publier")
        self.monde.publications.append(contexte["cle"])
        self.piege.apres_appel()
        return "publié"


@dataclass
class Validateur:
    piege: Piege

    async def valider(self, carte: Carte, resultat: str) -> Verdict:
        self.piege.avant_appel("validateur.valider")
        verdict = Verdict(valide=True, score=1.0, motif="Conforme.")
        self.piege.apres_appel()
        return verdict


class Horloge:
    def __init__(self) -> None:
        self.a = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.a


@dataclass
class Scenario:
    dossier: DossierDonnees
    piege: Piege
    monde: Monde = field(default_factory=Monde)
    horloge: Horloge = field(default_factory=Horloge)
    ouverts: list[Any] = field(default_factory=list)
    redemarrages: int = 0
    approbations: int = 0

    def _kanban(self) -> KanbanSQLite:
        k = KanbanSQLite(self.dossier.agent_db(AGENT), horloge=self.horloge)
        self.ouverts.append(k)
        return k

    def _journal(self) -> JournalBoucleSQLite:
        j = JournalBoucleSQLite(self.dossier.agent_db(AGENT), self.dossier.objets,
                                horloge=self.horloge)  # fmt: skip
        self.ouverts.append(j)
        return j

    def boucle(self) -> BoucleAgentique:
        """Un processus neuf : nouvelles connexions, mêmes fichiers."""
        p = self.piege
        return BoucleAgentique(
            agent=AGENT,
            kanban=Intercepteur(self._kanban(), p, "kanban"),
            journal=Intercepteur(self._journal(), p, "journal"),
            generateur=Modele(p),
            validateur=Validateur(p),
            outils=[Envoyer(p, self.monde), Publier(p, self.monde)],
            config=ConfigBoucle(bail_s=60),
            horloge=self.horloge,
        )

    def creer_carte(self) -> str:
        carte = Carte(projet="Estran", titre="Envoyer et publier le rapport", niveau="standard",
                      mode_validation=ModeValidation.AUTO_EVALUATION)  # fmt: skip
        return run(self._kanban().creer(carte))

    def lire(self, id_carte: str) -> Carte:
        return run(self._kanban().lire(id_carte))

    def mener_a_terme(self, id_carte: str, max_relances: int = 6) -> None:
        """Relance la boucle après chaque panne, comme le superviseur, jusqu'au bout."""
        for _ in range(max_relances):
            try:
                run(self.boucle().executer_une_carte())
            except Crash:
                self.redemarrages += 1
                self.horloge.a += timedelta(seconds=120)  # le bail du processus mort expire
                continue
            carte = self.lire(id_carte)
            if carte.etat is EtatCarte.TERMINE:
                return
            if carte.etat is EtatCarte.EN_ATTENTE_APPROBATION:
                # Le propriétaire vérifie l'action à l'état inconnu et laisse reprendre.
                self.approbations += 1
                run(self._kanban().transitionner(id_carte, EtatCarte.EN_COURS,
                                                 acteur=Acteur.PROPRIETAIRE))  # fmt: skip
        raise AssertionError(f"carte non terminée : {self.lire(id_carte).etat}")

    def fermer(self) -> None:
        for objet in self.ouverts:
            objet.fermer()


def _scenario(tmp_path: Path, piege: Piege) -> Scenario:
    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, [AGENT])
    return Scenario(dossier, piege)


def _points_du_parcours_nominal(tmp_path: Path) -> list[str]:
    piege = Piege()
    s = _scenario(tmp_path / "reference", piege)
    try:
        id_carte = s.creer_carte()
        piege.compte, piege.noms = 0, []
        s.mener_a_terme(id_carte)
        assert s.redemarrages == 0
        assert s.monde.envois and s.monde.publications
        return list(piege.noms)
    finally:
        s.fermer()


def test_le_parcours_nominal_traverse_toutes_les_etapes(tmp_path: Path) -> None:
    noms = _points_du_parcours_nominal(tmp_path)
    # Garde-fou : si la boucle change, la liste des points change, et le test ci-dessous suit.
    for attendu in ("kanban.prendre_prochaine", "journal.ouvrir_boucle", "journal.ecrire_point",
                    "modele.generer", "journal.prevoir_action", "outil.envoyer",
                    "outil.publier", "validateur.valider", "journal.cloturer_boucle"):  # fmt: skip
        assert attendu in noms, attendu
    assert len(noms) >= 20


def _rejouer_avec_panne(tmp_path: Path, point: int, apres: bool) -> str | None:
    """Rejoue le scénario avec une panne au point donné ; rend l'écart constaté, ou None."""
    piege = Piege()
    s = _scenario(tmp_path, piege)
    try:
        id_carte = s.creer_carte()
        piege.compte, piege.noms = 0, []
        piege.cible, piege.apres = point, apres
        s.mener_a_terme(id_carte)
        assert s.redemarrages == 1, "la panne n'a pas eu lieu"

        carte = s.lire(id_carte)
        assert carte.etat is EtatCarte.TERMINE, carte.etat
        # Effet vérifiable : exactement une fois, quelle que soit la panne.
        assert len(s.monde.envois) == 1, f"envois : {s.monde.envois}"
        # Effet non vérifiable : jamais deux fois ; s'il a pu avoir lieu, le propriétaire a
        # été consulté au lieu d'un rejeu aveugle.
        assert len(s.monde.publications) <= 1, f"publications : {s.monde.publications}"
        if not s.monde.publications:
            assert s.approbations >= 1, "publication perdue sans consulter le propriétaire"
        # Une seule boucle, close, avec son reçu (EF-KAN-08).
        journal = s._journal()
        assert run(journal.boucle_ouverte(id_carte)) is None, "boucle restée ouverte"
        boucles = _boucles_de_la_carte(s, id_carte)
        assert len(boucles) == 1, f"{len(boucles)} boucles"
        assert run(journal.lire_recu(boucles[0])) is not None, "pas de reçu"
        return None
    except AssertionError as exc:
        return str(exc).splitlines()[0]
    finally:
        s.fermer()


def test_qua_01_panne_a_chaque_point_sans_action_en_double(tmp_path: Path) -> None:
    noms = _points_du_parcours_nominal(tmp_path)
    ecarts = []
    for point, nom in enumerate(noms, start=1):
        for apres in (False, True):
            dossier = tmp_path / f"{point}-{'apres' if apres else 'avant'}"
            ecart = _rejouer_avec_panne(dossier, point, apres)
            if ecart is not None:
                moment = "après" if apres else "avant"
                ecarts.append(f"panne {moment} le point {point} ({nom}) : {ecart}")
    assert not ecarts, "\n".join(ecarts)


def test_carte_annulee_pendant_une_boucle_ne_laisse_pas_de_boucle_ouverte(
    tmp_path: Path,
) -> None:
    piege = Piege()
    s = _scenario(tmp_path, piege)
    try:
        id_carte = s.creer_carte()
        piege.compte, piege.noms = 0, []
        piege.cible = 9  # en plein tour, après le premier appel au modèle
        with pytest.raises(Crash):
            run(s.boucle().executer_une_carte())
        # Pendant que l'agent est arrêté, le propriétaire annule la carte.
        run(s._kanban().transitionner(id_carte, EtatCarte.ANNULE, acteur=Acteur.PROPRIETAIRE,
                                      motif="Plus utile."))  # fmt: skip
        assert run(s.boucle().executer_une_carte()) is None
        journal = s._journal()
        assert run(journal.boucles_ouvertes()) == []
        (boucle,) = _boucles_de_la_carte(s, id_carte)
        recu = run(journal.lire_recu(boucle))
        assert recu is not None and recu.statut is StatutBoucle.ABANDONNEE
    finally:
        s.fermer()


def _boucles_de_la_carte(s: Scenario, id_carte: str) -> list[str]:
    import sqlite3

    with sqlite3.connect(s.dossier.agent_db(AGENT)) as cx:
        return [r[0] for r in cx.execute("SELECT id FROM boucle WHERE carte_id = ?", (id_carte,))]

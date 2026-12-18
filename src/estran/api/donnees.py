"""Lectures et écritures de l'API locale : état, kanban, journal, apparence.

L'API ne garde aucun état propre : elle lit ce que le superviseur publie
(``superviseur.json`` ou, dans son propre processus, son état en mémoire), le kanban de
chaque agent (``agent.db``, écritures concurrentes sûres grâce à ``BEGIN IMMEDIATE`` et aux
révisions) et les spans de ``telemetrie.db`` (déjà masqués à l'écriture, ET-SEC-02).
"""

from __future__ import annotations

import ipaddress
import json
import sqlite3
import threading
from collections.abc import Awaitable, Callable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from estran import __version__
from estran.api.authentification import GardienAcces
from estran.api.bureau import nouveau_jeton
from estran.core.config import ConfigDepotEtat
from estran.core.kanban import ETATS_FINAUX, TRANSITIONS, TRANSITIONS_DEDIEES
from estran.core.liaison import TypeMessage
from estran.interfaces.types import Acteur, Carte, EtatCarte
from estran.modules.kanban import KanbanSQLite
from estran.persistance import DossierDonnees
from estran.persistance.dossiers import verifier_nom_agent
from estran.persistance.moteur import connecter_lecture_seule
from estran.persistance.sauvegarde import PointsSauvegarde
from estran.themes.catalogue import Catalogue
from estran.themes.modele import ConfigInterface, charger_config_interface

__all__ = [
    "Commander",
    "ContexteApi",
    "carte_vers_dict",
    "projets_de_la_bible",
    "transitions_proprietaire",
]

#: Transmet une commande à un agent vivant ; faux si l'agent ne tourne pas.
Commander = Callable[[str, TypeMessage, Mapping[str, Any]], Awaitable[bool]]

LIBELLES_ETATS: Mapping[EtatCarte, str] = {
    EtatCarte.A_FAIRE: "À faire",
    EtatCarte.EN_COURS: "En cours",
    EtatCarte.EN_ATTENTE_APPROBATION: "En attente d'approbation",
    EtatCarte.EN_VALIDATION: "En validation",
    EtatCarte.TERMINE: "Terminé",
    EtatCarte.BLOQUE: "Bloqué",
    EtatCarte.ANNULE: "Annulé",
}

#: Secondes sans recherche après lesquelles l'API libère le modèle d'embedding (issue #121).
LIBERER_EMBEDDING_S = 600.0


def transitions_proprietaire(depart: EtatCarte) -> list[EtatCarte]:
    """États où le propriétaire peut envoyer une carte depuis ``depart``, dans l'ordre."""
    if depart in ETATS_FINAUX:
        return []
    return [
        arrivee
        for arrivee in EtatCarte
        if Acteur.PROPRIETAIRE in TRANSITIONS.get((depart, arrivee), frozenset())
        and (depart, arrivee) not in TRANSITIONS_DEDIEES
    ]


def carte_vers_dict(carte: Carte) -> dict[str, Any]:
    donnees = carte.model_dump(mode="json")
    donnees["transitions"] = [e.value for e in transitions_proprietaire(carte.etat)]
    return donnees


def projets_de_la_bible(base: Path) -> list[str]:
    """Projets qui ont au moins une entrée dans la bible de l'agent, par ordre alphabétique."""
    if not base.is_file():
        return []
    with closing(connecter_lecture_seule(base)) as cnx:
        try:
            lignes = cnx.execute("SELECT DISTINCT projet FROM entree_bible ORDER BY 1").fetchall()
        except sqlite3.Error:
            return []
    return [str(projet) for (projet,) in lignes]


@dataclass
class ContexteApi:
    """Ce que l'API sert : un dossier de données, et le superviseur s'il est dans le processus.

    ``etat_superviseur`` et ``commander`` ne sont fournis que lorsque l'API tourne dans le
    processus du superviseur ; sinon l'état est lu dans ``superviseur.json`` et les commandes
    aux agents sont indisponibles.
    """

    dossier: DossierDonnees
    fichier_interface: Path
    etat_superviseur: Callable[[], Mapping[str, Any]] | None = None
    commander: Commander | None = None
    #: Points de sauvegarde (EF-SAV-03, 04) ; ``None`` : fonction indisponible.
    points: Callable[[], PointsSauvegarde] | None = None
    #: Planificateur du superviseur (étape 4.6) ; absent quand l'API tourne seule.
    planification: Any | None = None
    #: Moteur d'alertes et gardien des budgets du superviseur (lot 5) ; absents quand l'API
    #: tourne seule (les alertes se lisent alors dans ``commun.db``, sans acquittement).
    alertes: Any | None = None
    budgets: Any | None = None
    #: Authentification (EF-TDB-07, ADR 0038) ; ``None`` : interface ouverte (tests, démo).
    acces: GardienAcces | None = None
    #: Création, clonage, suspension et suppression d'agents (EF-AGT-05, ADR 0036).
    gestion: Any | None = None
    #: Jeton de l'application de bureau (routes /api/bureau/*, ADR 0044), tiré à chaque
    #: démarrage et publié dans <racine>/bureau.jeton par le serveur.
    jeton_bureau: str = field(default_factory=nouveau_jeton)
    #: Jetons d'API des programmes clients (``RegistreJetonsApi``, ADR 0096) ; créé à la demande
    #: sous la racine des données.
    jetons_api: Any | None = None
    #: Arrêt propre du superviseur demandé par l'application de bureau (ADR 0044) ; absent
    #: quand l'API tourne seule.
    arreter: Callable[[], None] | None = None
    #: Section ``depot_etat`` de ``estran.yaml`` : dépôt distant (EF-VER-07, ADR 0041).
    depot_etat: ConfigDepotEtat | None = None
    #: Assistant de premier lancement (ADR 0043) ; ``None`` : considéré comme terminé.
    assistant: Any | None = None
    #: Assistant ouvert au réseau local (installation sans écran, EF-INS-09) : code à usage
    #: unique et invitations (``AccesDistant``) ; ``None`` : bouclage seul.
    distant: Any | None = None
    #: Accès depuis le téléphone par Tailscale (``AccesTelephone``, ADR 0097) ; ``None`` :
    #: indisponible (assistant ouvert au réseau, tests).
    telephone: Any | None = None
    #: Appelé quand l'assistant ouvert au réseau se termine (arrêt du serveur).
    apres_assistant: Callable[[], None] | None = None
    catalogue: Catalogue = field(default_factory=Catalogue)
    #: Moteur RAG d'un agent pour la requête d'essai (EF-RAG-12) ; par défaut, celui du
    #: dossier de données si le modèle d'embedding local est téléchargé.
    moteur_rag: Callable[[str], Any] | None = None
    #: Appel des modèles du répartiteur des demandes (ADR 0059), fourni par le superviseur ;
    #: ``None`` : lu dans la configuration à côté d'``interface.yaml``, si elle existe.
    repartition: Callable[[], Any] | None = None
    #: Dossier de la configuration (``sources.yaml``…) ; par défaut celui d'``interface.yaml``.
    dossier_config: Path | None = None
    #: Plateforme qui situe le dossier de données (ADR 0077) ; par défaut, ``PlateformeLocale``.
    plateforme: Any | None = None
    _kanbans: dict[str, KanbanSQLite] = field(default_factory=dict, repr=False)
    _magasins: dict[tuple[str, str], Any] = field(default_factory=dict, repr=False)
    #: Protège ``_kanbans`` et ``_magasins`` : ils se remplissent depuis des fils
    #: ``asyncio.to_thread``, et deux fils ne doivent pas ouvrir deux moteurs pour une base.
    _verrou_caches: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _moteurs_rag: dict[str, Any] = field(default_factory=dict, repr=False)
    _verrou_rag: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _a_fermer: list[Callable[[], None]] = field(default_factory=list, repr=False)

    def inscrire_fermeture(self, callback: Callable[[], None]) -> None:
        self._a_fermer.append(callback)

    def ouvrir_moteur_rag(self, agent: str) -> Any | None:
        """Moteur RAG de l'agent, ou ``None`` sans index ni modèle d'embedding."""
        if self.moteur_rag is not None:
            return self.moteur_rag(agent)
        if agent in self._moteurs_rag:
            return self._moteurs_rag[agent]
        with self._verrou_rag:
            if agent in self._moteurs_rag:
                return self._moteurs_rag[agent]
            base = self.dossier.dossier_agent(agent) / "rag.db"
            from estran.modules.rag.embedding import (
                E5_SMALL_INT8,
                dossier_modele,
                embedder_onnx_partage,
                modele_present,
            )

            chemin = dossier_modele(self.dossier.racine, E5_SMALL_INT8)
            if not base.is_file() or not modele_present(E5_SMALL_INT8, chemin):
                return None
            from estran.modules.rag.file_embedding import FileEmbedding
            from estran.modules.rag.pipeline import MoteurRag

            # Un seul modèle pour tous les agents, chargé à la première recherche et libéré
            # après LIBERER_EMBEDDING_S sans usage (issue #121).
            onnx = embedder_onnx_partage(chemin, liberer_apres_s=LIBERER_EMBEDDING_S)
            moteur = MoteurRag(base, FileEmbedding.pour_racine(onnx, self.dossier.racine))
            self._moteurs_rag[agent] = moteur
            return moteur

    _registre_alertes: Any | None = field(default=None, repr=False)

    def registre_alertes(self) -> Any:
        """Registre des alertes : celui du moteur, sinon une lecture de ``commun.db``."""
        if self.alertes is not None:
            return self.alertes.registre
        if self._registre_alertes is None:
            from estran.modules.controle import RegistreAlertesSQLite

            self._registre_alertes = RegistreAlertesSQLite(self.dossier.commun_db)
        return self._registre_alertes

    # --- Superviseur et agents -----------------------------------------------------------

    def etat(self) -> dict[str, Any]:
        """État du superviseur et liste des agents (connus du disque ou du superviseur)."""
        if self.etat_superviseur is not None:
            en_marche, publie = True, dict(self.etat_superviseur())
        else:
            from estran.modules.superviseur import lire_etat

            en_marche, lu = lire_etat(self.dossier)
            publie = lu or {}
        suivis: Mapping[str, Any] = publie.get("agents") or {}
        noms = sorted(set(self.dossier.agents_existants()) | set(suivis))
        agents = []
        for nom in noms:
            suivi = dict(suivis.get(nom) or {"nom": nom, "etat": "inconnu"})
            if not en_marche or publie.get("arret"):
                suivi["etat"] = "arrete" if suivi.get("etat") != "inconnu" else "inconnu"
            agents.append(suivi)
        return {
            "version": __version__,
            "superviseur": {
                "en_marche": en_marche,
                "pid": publie.get("pid"),
                "demarre_le": publie.get("demarre_le"),
                "mis_a_jour_le": publie.get("mis_a_jour_le"),
                "config": publie.get("config"),
            },
            "commandes_disponibles": self.commander is not None,
            "agents": agents,
        }

    def verifier_agent(self, nom: str) -> str:
        """Le nom, s'il désigne un agent existant ; ``KeyError`` sinon."""
        try:
            verifier_nom_agent(nom)
        except Exception as exc:
            raise KeyError(nom) from exc
        if nom not in self.dossier.agents_existants():
            raise KeyError(nom)
        return nom

    @property
    def config(self) -> Path:
        return self.dossier_config or self.fichier_interface.parent

    def magasin(self, nature: str, agent: str = "") -> Any:
        """Magasin ouvert à la demande et gardé : approbations, compétences et conversations
        (``commun.db``), bible, mémoire et journal du curateur d'un agent (``agent.db``)."""
        cle = (nature, agent)
        if (magasin := self._magasins.get(cle)) is not None:
            return magasin
        if agent:
            self.verifier_agent(agent)
        with self._verrou_caches:
            if (magasin := self._magasins.get(cle)) is None:
                magasin = self._magasins[cle] = self._ouvrir_magasin(nature, agent)
        return magasin

    def _ouvrir_magasin(self, nature: str, agent: str) -> Any:
        if nature == "approbations":
            from estran.modules.controle import RegistreApprobationsSQLite

            return RegistreApprobationsSQLite(self.dossier.commun_db)
        if nature == "competences":
            from estran.modules.competences.sqlite import CompetencesSQLite

            return CompetencesSQLite(self.dossier.commun_db)
        if nature == "conversations":
            from estran.modules.conversations import RegistreConversationsSQLite

            return RegistreConversationsSQLite(self.dossier.commun_db)
        if nature == "bible":
            from estran.modules.memoire.bible import BibleSQLite

            return BibleSQLite(self.dossier.agent_db(agent))
        if nature == "memoire":
            from estran.modules.memoire.memoire import MemoireSQLite

            return MemoireSQLite(self.dossier.agent_db(agent))
        if nature == "curation":
            from estran.modules.memoire.curation import JournalCurationSQLite

            return JournalCurationSQLite(self.dossier.agent_db(agent))
        raise ValueError(f"Magasin inconnu : {nature}")

    # --- Kanban --------------------------------------------------------------------------

    def kanban(self, agent: str) -> KanbanSQLite:
        self.verifier_agent(agent)
        if (kanban := self._kanbans.get(agent)) is not None:
            return kanban
        with self._verrou_caches:
            if (kanban := self._kanbans.get(agent)) is None:
                kanban = self._kanbans[agent] = KanbanSQLite(self.dossier.agent_db(agent))
        return kanban

    def signature_kanban(self, agent: str) -> tuple[int, str]:
        """Change dès qu'une carte est créée, modifiée ou supprimée.

        ``(nombre de cartes, dernière modification)`` : les deux se lisent sur des index
        (``ix_carte_modifie_le``), sans parcourir la table. Toute écriture ORM avance
        ``modifie_le`` (``onupdate``), donc une création compensée par une suppression dans
        le même intervalle change quand même la signature, ce que ne faisait pas la somme
        des révisions.
        """
        chemin = self.dossier.agent_db(agent)
        if not chemin.is_file():
            return (0, "")
        with closing(connecter_lecture_seule(chemin)) as cnx:
            try:
                nombre, derniere = cnx.execute(
                    "SELECT COUNT(*), MAX(modifie_le) FROM carte"
                ).fetchone()
            except sqlite3.Error:
                return (0, "")
        return (int(nombre), str(derniere or ""))

    # --- Journal -------------------------------------------------------------------------

    def journal(
        self,
        *,
        limite: int = 100,
        agent: str | None = None,
        statut: str | None = None,
    ) -> list[dict[str, Any]]:
        """Spans les plus récents d'abord (le flux en direct suit :meth:`spans_suivants`)."""
        chemin = self.dossier.telemetrie_db
        if not chemin.is_file():
            return []
        clauses, parametres = [], []
        if agent:
            clauses.append("agent = ?")
            parametres.append(agent)
        if statut:
            clauses.append("statut = ?")
            parametres.append(statut)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        requete = (
            "SELECT id_span, debut, duree_ms, statut, module, nom, agent, projet, carte, "
            f"attributs FROM span {where} ORDER BY debut DESC, id_span DESC LIMIT ?"
        )
        with closing(connecter_lecture_seule(chemin)) as cnx:
            try:
                lignes = cnx.execute(requete, [*parametres, max(1, min(limite, 1000))]).fetchall()
            except sqlite3.Error:
                return []
        return [_span_vers_dict(ligne) for ligne in lignes]

    def curseur_journal(self) -> int:
        """Position du dernier span écrit (``rowid``), point de départ de :meth:`spans_suivants`."""
        chemin = self.dossier.telemetrie_db
        if not chemin.is_file():
            return 0
        with closing(connecter_lecture_seule(chemin)) as cnx:
            try:
                (dernier,) = cnx.execute("SELECT COALESCE(MAX(rowid), 0) FROM span").fetchone()
            except sqlite3.Error:
                return 0
        return int(dernier)

    def spans_suivants(
        self, curseur: int, *, limite: int = 200
    ) -> tuple[list[dict[str, Any]], int]:
        """Spans écrits après ``curseur``, dans l'ordre d'écriture, et le nouveau curseur.

        Le curseur suit l'ordre d'insertion (``rowid``) et non ``debut`` : un span long est
        écrit à sa fin avec un ``debut`` ancien, et deux spans peuvent partager le même
        instant ; trier sur ``debut`` en perdrait. Si la table a été vidée (purge complète),
        les ``rowid`` repartent de 1 : le curseur est alors remis à zéro.
        """
        chemin = self.dossier.telemetrie_db
        if not chemin.is_file():
            return [], curseur
        with closing(connecter_lecture_seule(chemin)) as cnx:
            try:
                (dernier,) = cnx.execute("SELECT COALESCE(MAX(rowid), 0) FROM span").fetchone()
                if dernier < curseur:
                    curseur = 0
                lignes = cnx.execute(
                    "SELECT rowid, id_span, debut, duree_ms, statut, module, nom, agent, projet, "
                    "carte, attributs FROM span WHERE rowid > ? ORDER BY rowid LIMIT ?",
                    (curseur, max(1, min(limite, 1000))),
                ).fetchall()
            except sqlite3.Error:
                return [], curseur
        if not lignes:
            return [], curseur
        return [_span_vers_dict(ligne[1:]) for ligne in lignes], int(lignes[-1][0])

    # --- Apparence -----------------------------------------------------------------------

    def config_interface(self) -> ConfigInterface:
        return charger_config_interface(self.fichier_interface)

    def enregistrer_interface(self, config: ConfigInterface) -> None:
        """Écrit ``interface.yaml`` (thème inconnu refusé avant toute écriture)."""
        if config.theme != "systeme" and config.theme not in self.catalogue:
            raise ValueError(f"Thème inconnu : {config.theme}")
        entete = (
            "# yaml-language-server: $schema=./schemas/interface.schema.json\n"
            "# Apparence de l'interface, enregistrée depuis la page « Apparence ».\n"
            "# Rechargée à chaud ; les réglages d'adaptation l'emportent sur le thème.\n\n"
        )
        corps = yaml.safe_dump(config.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
        self.fichier_interface.parent.mkdir(parents=True, exist_ok=True)
        provisoire = self.fichier_interface.with_suffix(".yaml.tmp")
        provisoire.write_text(entete + corps, encoding="utf-8", newline="\n")
        provisoire.replace(self.fichier_interface)

    def themes(self) -> list[dict[str, Any]]:
        return [
            {
                "id": t.id,
                "nom": t.manifeste.nom,
                "description": t.manifeste.description,
                "mode": t.manifeste.mode.value,
            }
            for t in self.catalogue.themes()
        ]

    # --- Origine des requêtes (assistant ouvert au réseau, ADR 0043) ------------------------

    @staticmethod
    def requete_locale(request: Any) -> bool:
        """La requête vient-elle de la machine elle-même (interface de bouclage) ?"""
        client = getattr(request, "client", None)
        hote = getattr(client, "host", None)
        if not hote:
            # Client de test (pas de socket) : traité comme local.
            return True
        # Une requête relayée par un mandataire local (Tailscale Serve, ADR 0097) arrive du
        # bouclage mais sous un autre nom : elle vient d'un autre appareil.
        headers = getattr(request, "headers", None)
        if headers is not None:
            nom = str(headers.get("host", "")).lower()
            nom = nom.split("]")[0] + "]" if nom.startswith("[") else nom.rsplit(":", 1)[0]
            if nom and nom not in {"127.0.0.1", "localhost", "[::1]", "testclient"}:
                return False
        try:
            return ipaddress.ip_address(hote).is_loopback
        except ValueError:
            return hote in {"localhost", "testclient"}

    def session_valide(self, request: Any) -> bool:
        from estran.api.authentification import COOKIE

        return self.acces is None or self.acces.valider(request.cookies.get(COOKIE))

    def fermer(self) -> None:
        with self._verrou_caches:
            kanbans, magasins = list(self._kanbans.values()), list(self._magasins.values())
            self._kanbans.clear()
            self._magasins.clear()
        for kanban in kanbans:
            kanban.fermer()
        for magasin in magasins:
            fermer = getattr(magasin, "fermer", None)
            if fermer is not None:
                fermer()
        with self._verrou_rag:
            for moteur in self._moteurs_rag.values():
                base = getattr(moteur, "base", None)
                fermer = getattr(base, "fermer", None)
                if callable(fermer):
                    fermer()
            self._moteurs_rag.clear()
        for callback in reversed(self._a_fermer):
            callback()
        self._a_fermer.clear()
        if self._registre_alertes is not None:
            self._registre_alertes.fermer()
            self._registre_alertes = None


def _span_vers_dict(ligne: Any) -> dict[str, Any]:
    id_span, debut, duree, statut, module, nom, agent, projet, carte, attributs = ligne
    try:
        attrs = json.loads(attributs or "{}")
    except ValueError:
        attrs = {}
    return {
        "id": id_span,
        "debut": _iso(debut),
        "duree_ms": duree,
        "statut": statut,
        "module": module,
        "nom": nom,
        "agent": agent,
        "projet": projet,
        "carte": carte,
        "attributs": attrs if isinstance(attrs, dict) else {},
    }


def _iso(valeur: Any) -> str | None:
    if valeur is None:
        return None
    try:
        moment = datetime.fromisoformat(str(valeur))
    except ValueError:
        return str(valeur)
    # Les horodatages sont stockés en UTC, sans fuseau.
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).isoformat()

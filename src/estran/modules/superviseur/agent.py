"""Processus d'un agent : ``python -m estran agent <nom>``, lancé par le superviseur.

Assemble la boucle de l'agent avec les modules par défaut (kanban et journal SQLite,
appels de modèles via LiteLLM, validateur du rôle « validation »), relie le travailleur au
superviseur par les flux standard, puis tourne jusqu'à l'ordre d'arrêt ou jusqu'à la fin
de l'entrée standard (superviseur disparu).

La sortie standard est réservée aux messages : ``sys.stdout`` est redirigé vers la sortie
d'erreur pour qu'un ``print`` égaré ne se mélange pas au protocole.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import queue
import signal
import sys
import threading
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import IO, Any, ClassVar

from estran.core.alertes import EVENEMENTS_ALERTES
from estran.core.appel_modeles import AppelModeles, FabriqueFournisseur
from estran.core.boucle import BoucleAgentique, ProfilModele, ValidateurModele
from estran.core.budgets import ConfigBudgets, GardienBudgets, GenerateurBudgete, charger_budgets
from estran.core.compaction import ArchiveMemoire, CompacteurModele, Compaction
from estran.core.competences import CatalogueCompetences, OutilCompetence
from estran.core.config import ConfigEstran
from estran.core.coordination import Coordinateur, outils_coordination
from estran.core.curation import CurateurModele, Curation
from estran.core.evenements import bus, bus_du_processus, definir_bus, instrumenter
from estran.core.liaison import TypeMessage, decoder, encoder
from estran.core.memoire import InjecteurContexte, OutilRappel
from estran.core.multi_agents import ConfigAgents, charger_agents, dossier_profils
from estran.core.outils import CatalogueOutils, ConfigOutils, charger_config_outils
from estran.core.politique import (
    ConfigPolitique,
    ControleurIndependant,
    PolitiqueConfigurable,
    charger_politique,
)
from estran.core.proactif import ConfigProactif, RechercheProactive, charger_proactif
from estran.core.registre_modeles import ConfigModeles, Fournisseur, charger_config_modeles
from estran.core.ressources import CPU, EMBEDDING, MODELE_LOCAL
from estran.core.resume_forum import ResumeurForum
from estran.core.routage import ConfigRoutage, RouteurRegles, charger_routage, exiger_niveaux
from estran.core.sous_agents import LanceurSousAgents, OutilSousAgent
from estran.core.travailleur import TravailleurAgent
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.modeles import Compacteur, Curateur
from estran.interfaces.outils import BacASable
from estran.interfaces.rag import Embedder
from estran.interfaces.stockage import (
    Bible,
    Competences,
    JournalBoucle,
    JournalCuration,
    Kanban,
    Memoire,
    RegistreApprobations,
    RegistreConsommation,
    SessionsProactives,
)
from estran.interfaces.types import Evenement, MessageModele
from estran.modules.bac_a_sable import creer_bac_a_sable
from estran.modules.bus import BusSQLite
from estran.modules.bus.coordination import RegistreCoordinationSQLite
from estran.modules.canaux import CanalSecours, assembler_canal
from estran.modules.competences import CompetencesSQLite
from estran.modules.controle import RegistreApprobationsSQLite, RegistreConsommationSQLite
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.modules.modeles.fournisseur_litellm import secret_depuis_environnement
from estran.modules.modeles.passerelle import fabrique_modeles
from estran.modules.outils import RessourcesOutils, SourceRag, construire_catalogue
from estran.modules.outils.mcp import ConnexionMcp, demarrer_serveurs_mcp
from estran.modules.plateforme import detecter_systeme
from estran.modules.proactif import SessionsProactivesSQLite
from estran.modules.ressources import FileRessourcesSQLite
from estran.modules.superviseur.sous_agent import LanceurProcessus, commande_sous_agent
from estran.persistance import DossierDonnees

#: Messages en attente d'écriture au-delà desquels les spans sont écartés (jamais les
#: battements : ils passent par un emplacement réservé).
TAILLE_FILE_SORTIE = 10_000

#: Événements transmis au superviseur même quand la télémétrie est coupée.
EVENEMENTS_ESSENTIELS = frozenset({"boucle.recu"}) | EVENEMENTS_ALERTES


class SortieLiaison:
    """Écrit les messages pour le superviseur depuis un fil dédié : jamais bloquant."""

    def __init__(self, flux: IO[bytes]) -> None:
        self._flux = flux
        self._file: queue.Queue[bytes | None] = queue.Queue(maxsize=TAILLE_FILE_SORTIE)
        self._prioritaire: queue.Queue[bytes] = queue.Queue()
        self.ecartes = 0
        self._fil = threading.Thread(target=self._ecrire, name="estran-liaison", daemon=True)
        self._fil.start()

    def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
        ligne = encoder(type_, **champs)
        evenement = type_ is TypeMessage.EVENEMENT
        if not evenement:
            self._prioritaire.put(ligne)
            ligne = b""  # simple réveil du fil d'écriture
        try:
            self._file.put_nowait(ligne)
        except queue.Full:
            if evenement:
                self.ecartes += 1

    def fermer(self, delai_s: float = 5.0) -> None:
        with contextlib.suppress(queue.Full):
            self._file.put(None, timeout=delai_s)
        self._fil.join(delai_s)

    def _ecrire(self) -> None:
        while True:
            ligne = self._file.get()
            try:
                while not self._prioritaire.empty():
                    self._flux.write(self._prioritaire.get_nowait())
                if ligne:
                    self._flux.write(ligne)
                self._flux.flush()
            except (OSError, ValueError):
                return  # superviseur disparu : la fin de l'entrée standard arrêtera l'agent
            if ligne is None:
                return


class PuitsLiaison:
    """Transmet la télémétrie de l'agent au superviseur, qui l'écrit dans telemetrie.db."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(self, sortie: SortieLiaison, seulement: frozenset[str] | None = None) -> None:
        self._sortie = sortie
        self._seulement = seulement

    def recevoir(self, evenement: Evenement) -> None:
        if self._seulement is not None and evenement.nom not in self._seulement:
            return
        self._sortie.envoyer(TypeMessage.EVENEMENT, evenement=evenement.model_dump(mode="json"))

    async def vider(self) -> None:
        return None


def lire_commandes(
    descripteur: int,
    boucle: asyncio.AbstractEventLoop,
    commande: Callable[[dict[str, Any]], None],
    fin: Callable[[], None],
) -> threading.Thread:
    """Lit les commandes dans un fil (portable : Windows n'a pas de lecture asynchrone de
    l'entrée standard) et les remet à la boucle d'événements.

    Lecture brute du descripteur (``os.read``) : un fil resté bloqué sur un ``sys.stdin``
    tamponné empêcherait l'interpréteur de se terminer proprement.
    """

    def remettre(ligne: bytes) -> None:
        message = decoder(ligne)
        if message is not None:
            boucle.call_soon_threadsafe(commande, message)

    def lire() -> None:
        reste = b""
        try:
            while bloc := os.read(descripteur, 65536):
                *lignes, reste = (reste + bloc).split(b"\n")
                for ligne in lignes:
                    remettre(ligne)
        except (OSError, RuntimeError):
            pass
        with contextlib.suppress(RuntimeError):  # boucle déjà fermée
            if reste:
                remettre(reste)
            boucle.call_soon_threadsafe(fin)

    fil = threading.Thread(target=lire, name="estran-commandes", daemon=True)
    fil.start()
    return fil


@dataclass
class FichiersConfig:
    estran: Path
    modeles: Path
    roles: Path
    #: Fichiers du contrôle (lot 4), relus à chaud ; absents, valeurs par défaut.
    politique: Path = Path("config/politique.yaml")
    budgets: Path = Path("config/budgets.yaml")
    routage: Path = Path("config/routage.yaml")
    #: Profils, salons et garde-fous du bus (lot 6), relus à chaud ; absent, défauts.
    agents: Path = Path("config/agents.yaml")
    #: Déclencheurs (étape 4.6) : lus par le seul superviseur, qui les relit lui-même.
    planification: Path = Path("config/planification.yaml")
    #: ``interface.yaml`` ; par défaut à côté de ``estran.yaml``.
    interface: Path | None = None
    #: Outils, dossiers autorisés, bac à sable et serveurs MCP (étape 4.5) ; relu à chaud
    #: sauf les serveurs MCP (lancés au démarrage de l'agent).
    outils: Path = Path("config/outils.yaml")
    #: Recherche proactive (étape 4.7), relue à chaud ; absente, aucun thème.
    proactif: Path = Path("config/proactif.yaml")
    #: Règles d'alerte (lot 5, ADR 0035) : lues par le seul superviseur, qui les relit.
    alertes: Path = Path("config/alertes.yaml")

    @property
    def fichier_interface(self) -> Path:
        return self.interface or self.estran.parent / "interface.yaml"

    def charger_modeles(self) -> ConfigModeles:
        return charger_config_modeles(self.modeles, self.roles)

    def charger_politique(self) -> ConfigPolitique:
        return charger_politique(self.politique)

    def charger_budgets(self) -> ConfigBudgets:
        return charger_budgets(self.budgets)

    def charger_outils(self) -> ConfigOutils:
        return charger_config_outils(self.outils)

    def charger_proactif(self) -> ConfigProactif:
        return charger_proactif(self.proactif)

    def charger_routage(self) -> ConfigRoutage:
        return charger_routage(self.routage)

    def charger_agents(self) -> ConfigAgents:
        return charger_agents(self.agents)

    def a_chaud(self) -> tuple[Path, ...]:
        """Fichiers relus à chaud (ET-CFG-02)."""
        return (
            self.modeles, self.roles, self.politique, self.budgets, self.routage, self.agents,
            dossier_profils(self.agents), self.outils, self.proactif,
        )  # fmt: skip

    def valider(self) -> None:
        """Valide en entier tout ce qui est relu à chaud ; lève à la première erreur."""
        self.charger_modeles()
        self.charger_politique()
        self.charger_budgets()
        self.charger_outils()
        self.charger_routage()
        self.charger_agents()
        self.charger_proactif()


@dataclass
class AgentAssemble:
    """La boucle d'un agent et ce qu'il faut fermer à la fin."""

    boucle: BoucleAgentique
    appel: AppelModeles
    a_fermer: list[Callable[[], None]] = field(default_factory=list)
    politique: PolitiqueConfigurable | None = None
    budgets: GardienBudgets | None = None
    routeur: RouteurRegles | None = None
    kanban: KanbanSQLite | None = None
    #: Configuration des outils en vigueur, remplacée au rechargement.
    outils: BoiteConfigOutils | None = None
    #: Coordination avec les autres agents (lot 6) et sa configuration relue à chaud.
    coordinateur: Coordinateur | None = None
    config_agents: list[ConfigAgents] = field(default_factory=list)
    #: Recherche proactive (étape 4.7, ADR 0033).
    proactif: RechercheProactive | None = None
    #: Résumés périodiques des salons du forum (EF-FOR-05, ADR 0029).
    resumeur: ResumeurForum | None = None
    #: Fabrique partagée du moteur RAG de l'agent (EF-RAG-03).
    rag: Callable[[], Any] | None = None

    def fermer(self) -> None:
        for f in reversed(self.a_fermer):
            with contextlib.suppress(Exception):
                f()


def assembler(
    agent: str,
    dossier: DossierDonnees,
    config: ConfigEstran,
    config_modeles: ConfigModeles,
    config_politique: ConfigPolitique | None = None,
    config_budgets: ConfigBudgets | None = None,
    config_routage: ConfigRoutage | None = None,
    config_agents: ConfigAgents | None = None,
    config_outils: ConfigOutils | None = None,
    bacs_disponibles: list[str] | None = None,
    config_proactif: ConfigProactif | None = None,
    lanceur_sous_agents: LanceurSousAgents | None = None,
    fabrique: FabriqueFournisseur | None = None,
) -> AgentAssemble:
    """Boucle de l'agent avec les modules par défaut, instrumentés (ET-OBS-01).

    Mémoire et compaction (lot 2) : bloc projet injecté, outil ``rappel``, curateur de fin de
    boucle, compétences (descriptions dans les consignes, outil ``competence``) et compaction
    du contexte, avec les appels de modèles comptés dans les budgets.

    Contrôle (lot 4) : chaque appel de modèle est comptabilisé dans ``commun.db`` et soumis
    aux plafonds ; les actions passent par la politique configurable et le contrôleur
    indépendant ; les demandes d'approbation vont au registre partagé et au canal.

    Outils (étape 4.5) : catalogue des outils de base et des plugins, bac à sable du meilleur
    mécanisme disponible (``bacs_disponibles`` : détection faite si absent). Les outils MCP
    s'ajoutent au démarrage, dans la boucle d'événements (:func:`demarrer_mcp`).

    Sous-agents (lot 6, ADR 0029) : avec ``lanceur_sous_agents``, l'outil ``sous_agent``
    confie des missions courtes à des processus enfants à contexte neuf.

    ``fabrique`` remplace les fournisseurs réels : le jeu de tâches de référence s'en sert
    pour rejouer l'agent complet avec des modèles simulés, sans clé ni coût (EF-QUA-06).
    """
    routage = config_routage or ConfigRoutage()
    # Niveaux de roles.yaml (EF-ROUT-01) : routage.yaml ne peut citer que ceux-là.
    exiger_niveaux(routage, config_modeles.roles.ordre_niveaux)
    base = dossier.agent_db(agent)
    dossier_agent = dossier.dossier_agent(agent)
    # Multi-agents (lot 6) : bus, délégations et kanban partagé dans commun.db.
    agents_actuels = [config_agents or ConfigAgents()]
    # Ressources partagées de la machine (EF-AGT-04, ADR 0040) : modèle local, CPU, embedding.
    files = FileRessourcesSQLite(dossier.commun_db, lambda: agents_actuels[0])

    def tour(ressource: str) -> Callable[[], AbstractAsyncContextManager[None]]:
        return lambda: files.utiliser(ressource, agent)

    # Un seul EmbedderONNX et un seul MoteurRag partagés dans le processus (mémoire + caches).
    onnx = _embedder(dossier)
    embedder_partage: Embedder | None = None
    if onnx is not None:
        from estran.modules.rag.file_embedding import FileEmbedding

        embedder_partage = FileEmbedding.pour_racine(onnx, dossier.racine, tour(EMBEDDING))

    moteur_rag: list[Any] = []
    ouvrir_rag: Callable[[], SourceRag] | None = None
    if embedder_partage is not None:
        base_rag = dossier_agent / "rag.db"

        def _ouvrir_rag() -> SourceRag:
            if not moteur_rag:
                from estran.modules.rag.pipeline import MoteurRag

                if onnx is not None and hasattr(onnx, "charger"):
                    onnx.charger()
                moteur_rag.append(MoteurRag(base_rag, embedder_partage))
            return moteur_rag[0]  # type: ignore[no-any-return]

        ouvrir_rag = _ouvrir_rag

    kanban_reel = KanbanSQLite(
        base,
        niveaux=config_modeles.roles.ordre_niveaux,
        plafond_escalades=routage.plafond_escalades,
    )
    journal_reel = JournalBoucleSQLite(base, dossier.objets)
    try:  # anciens points de reprise, d'avant la rétention (ADR 0079)
        retires = journal_reel.elaguer_points()
        if retires:
            logging.getLogger("estran.agent").info(
                "%d ancien(s) point(s) de reprise retiré(s).", retires
            )
    except Exception as exc:  # l'élagage ne doit jamais empêcher l'agent de démarrer
        logging.getLogger("estran.agent").warning(
            "Élagage des points de reprise impossible : %s", exc
        )
    memoire_reelle = MemoireSQLite(base, embedder=embedder_partage)
    bible_reelle = BibleSQLite(base)
    curation_reelle = JournalCurationSQLite(base)
    memoire = instrumenter(memoire_reelle, Memoire)
    bible = instrumenter(bible_reelle, Bible)
    competences_reelles = CompetencesSQLite(dossier.commun_db)
    competences = instrumenter(competences_reelles, Competences)
    approbations = RegistreApprobationsSQLite(dossier.commun_db)
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    # Passerelle partagée si le superviseur en a lancé une, sinon LiteLLM ici (ADR 0052).
    appel = AppelModeles(config_modeles, fabrique or fabrique_modeles())
    canaux = assembler_canal(config.canaux)
    canal = CanalSecours(canaux) if canaux else None
    budgets = GardienBudgets(
        config_budgets or ConfigBudgets(),
        instrumenter(consommation, RegistreConsommation),
        notifier=canal.envoyer if canal is not None else None,
    )
    generateur = GenerateurBudgete(appel, budgets, agent)

    appel.tour = lambda entree: (
        files.utiliser(MODELE_LOCAL, agent)
        if entree.fournisseur is Fournisseur.COMPATIBLE_OPENAI
        else None
    )

    async def lire_resultat_carte(id_carte: str) -> str | None:
        def _lire() -> str | None:
            from sqlalchemy import select

            from estran.interfaces.types import Recu
            from estran.persistance.schema.agent import Boucle

            with journal_reel._sessions() as session:
                empreinte = session.scalar(
                    select(Boucle.recu)
                    .where(Boucle.carte_id == id_carte, Boucle.recu.is_not(None))
                    .order_by(Boucle.id.desc())
                    .limit(1)
                )
                donnees = journal_reel._lire_json(empreinte)
                return None if donnees is None else (Recu.model_validate(donnees).resultat or None)

        return await asyncio.to_thread(_lire)

    bus_agent = BusSQLite(dossier.commun_db, agent, lambda: agents_actuels[0])
    registre_coordination = RegistreCoordinationSQLite(dossier.commun_db)
    coordinateur = Coordinateur(
        agent, bus_agent, registre_coordination, instrumenter(kanban_reel, Kanban),
        lambda: agents_actuels[0], bible=bible, budgets=budgets, bail_s=config.boucle.bail_s,
        lire_resultat=lire_resultat_carte,
    )  # fmt: skip
    generateur.imputation = coordinateur.imputation
    politique = PolitiqueConfigurable(
        config_politique or ConfigPolitique(), ControleurIndependant(generateur, agent)
    )

    routeur = RouteurRegles(
        routage, generateur, agent, niveaux=lambda: appel.config.roles.ordre_niveaux
    )

    def delai_approbation() -> timedelta:
        return timedelta(minutes=politique.config.expiration_approbation_minutes)

    curation = Curation(
        instrumenter(CurateurModele(generateur, agent), Curateur),
        memoire,
        bible,
        instrumenter(curation_reelle, JournalCuration),
        config.memoire,
        agent=agent,
        competences=competences,
    )
    archive = ArchiveMemoire(memoire)

    async def compter(messages: Sequence[MessageModele], ctx: dict[str, Any]) -> tuple[int, int]:
        niveau = str(ctx.get("niveau") or routeur.config.niveau_par_defaut)
        return await appel.compter_pour_niveau(niveau, messages, agent)

    compaction = Compaction(
        instrumenter(CompacteurModele(generateur, archive, agent=agent), Compacteur),
        archive,
        config.compaction,
        compteur=compter,
    )

    boite_outils = BoiteConfigOutils(config_outils or ConfigOutils())
    systeme = detecter_systeme()
    bac = creer_bac_a_sable(
        boite_outils.config.bac_a_sable, dossier_agent, systeme, bacs_disponibles
    )
    kanban = instrumenter(kanban_reel, Kanban)
    ressources = RessourcesOutils(
        agent=agent,
        dossier_agent=dossier_agent,
        config=boite_outils.lire,
        systeme=systeme,
        bac=instrumenter(bac, BacASable),
        kanban=kanban,
        canal=canal,
        rag=ouvrir_rag,
        file_cpu=tour(CPU),
        lire_secret=secret_depuis_environnement,
    )
    boucles: list[BoucleAgentique] = []
    supplementaires = [
        OutilRappel(memoire, bible),
        OutilCompetence(competences, agent),
        *outils_coordination(coordinateur, bus_agent),
    ]
    if lanceur_sous_agents is not None:
        supplementaires.append(
            OutilSousAgent(
                agent,
                lanceur_sous_agents,
                lambda: agents_actuels[0],
                lambda: boucles[0].noms_outils() if boucles else [],
                kanban=kanban,
                budgets=budgets,
                imputation=coordinateur.imputation,
            )
        )
    catalogue = construire_catalogue(ressources, supplementaires)

    boucle = BoucleAgentique(
        agent=agent,
        kanban=kanban,
        journal=instrumenter(journal_reel, JournalBoucle),
        generateur=generateur,
        validateur=ValidateurModele(generateur, agent),
        outils=catalogue.outils(),
        config=config.boucle,
        curation=curation,
        compaction=compaction,
        contexte_projet=InjecteurContexte(memoire, bible, config.memoire),
        competences=CatalogueCompetences(
            competences, agent, budget_tokens=config.competences.budget_descriptions_tokens
        ),
        politique=politique,
        canal=canal,
        budgets=budgets,
        approbations=instrumenter(approbations, RegistreApprobations),
        delai_approbation=delai_approbation,
        routeur=routeur,
        coordination=coordinateur,
        profil_modele=lambda niveau, force: profil_modele(appel.config, agent, niveau, force),
    )
    boucles.append(boucle)
    resumeur = ResumeurForum(
        agent, bus_agent, generateur, dossier.racine, lambda: agents_actuels[0],
        indexer=_indexeur_forum_depuis(ouvrir_rag),
        bloque=lambda: budgets.motif_blocage(agent, None),
    )  # fmt: skip
    # Recherche proactive en lecture seule quand aucune carte n'attend (étape 4.7).
    sessions_reelles = SessionsProactivesSQLite(base)
    proactif = RechercheProactive(
        agent=agent, kanban=kanban, sessions=instrumenter(sessions_reelles, SessionsProactives),
        generateur=generateur, outils=boucle.outils_inscrits, config=config_proactif,
        politique=politique, budgets=budgets,
    )  # fmt: skip
    return AgentAssemble(
        boucle, appel,
        [kanban_reel.fermer, journal_reel.fermer, approbations.fermer, consommation.fermer,
         memoire_reelle.fermer, bible_reelle.fermer, curation_reelle.fermer,
         competences_reelles.fermer, bus_agent.fermer, registre_coordination.fermer, files.fermer,
         sessions_reelles.fermer,
         lambda: moteur_rag[0].base.fermer() if moteur_rag else None],
        politique, budgets, routeur, kanban_reel, boite_outils, coordinateur, agents_actuels,
        proactif, resumeur, ouvrir_rag,
    )  # fmt: skip


@dataclass
class BoiteConfigOutils:
    """Configuration des outils lue par les outils à chaque appel ; remplacée à chaud."""

    config: ConfigOutils

    def lire(self) -> ConfigOutils:
        return self.config


def _source_rag(
    dossier: DossierDonnees,
    agent: str,
    file: Callable[[], AbstractAsyncContextManager[Any]] | None = None,
) -> Callable[[], SourceRag] | None:
    """Moteur RAG de l'agent, ouvert au premier appel, si un index et le modèle existent."""
    base_rag = dossier.dossier_agent(agent) / "rag.db"
    if not base_rag.is_file() or _embedder(dossier) is None:
        return None
    moteur: list[SourceRag] = []

    def ouvrir() -> SourceRag:
        if not moteur:
            from estran.modules.rag.embedding import E5_SMALL_INT8, EmbedderONNX, dossier_modele
            from estran.modules.rag.file_embedding import FileEmbedding
            from estran.modules.rag.pipeline import MoteurRag

            onnx = EmbedderONNX(dossier_modele(dossier.racine, E5_SMALL_INT8))
            onnx.charger()
            embedder = FileEmbedding.pour_racine(onnx, dossier.racine, file)
            moteur.append(MoteurRag(base_rag, embedder))
        return moteur[0]

    return ouvrir


def surveillance_sources(
    dossier: DossierDonnees,
    agent: str,
    dossier_config: Path,
    file: Callable[[], AbstractAsyncContextManager[Any]] | None = None,
    *,
    ouvrir_rag: Callable[[], Any] | None = None,
) -> Any:
    """Surveillance des sources RAG de l'agent (EF-RAG-03) si l'embedding local est là."""
    from estran.modules.rag.surveillance import SurveillanceSources

    if ouvrir_rag is not None:
        return SurveillanceSources(
            agent, dossier.dossier_agent(agent), dossier_config, ouvrir_rag,
            lire_secret=secret_depuis_environnement,
        )  # fmt: skip
    if _embedder(dossier) is None:
        return None
    moteur: list[Any] = []

    def ouvrir() -> Any:
        if not moteur:
            from estran.modules.rag.embedding import E5_SMALL_INT8, EmbedderONNX, dossier_modele
            from estran.modules.rag.file_embedding import FileEmbedding
            from estran.modules.rag.pipeline import MoteurRag

            onnx = EmbedderONNX(dossier_modele(dossier.racine, E5_SMALL_INT8))
            onnx.charger()
            embedder = FileEmbedding.pour_racine(onnx, dossier.racine, file)
            moteur.append(MoteurRag(dossier.dossier_agent(agent) / "rag.db", embedder))
        return moteur[0]

    return SurveillanceSources(
        agent, dossier.dossier_agent(agent), dossier_config, ouvrir,
        lire_secret=secret_depuis_environnement,
    )  # fmt: skip


def _indexeur_forum_depuis(
    ouvrir_rag: Callable[[], Any] | None,
) -> Callable[[str, Path], Awaitable[None]] | None:
    """Indexe les résumés du forum via la fabrique partagée du moteur RAG."""
    if ouvrir_rag is None:
        return None

    async def indexer(nom: str, chemin: Path) -> None:
        from estran.modules.rag.connecteurs import ConnecteurDossier

        await ouvrir_rag().indexer(nom, ConnecteurDossier(chemin, exclure=("*.tmp",)))

    return indexer


def _indexeur_forum(
    dossier: DossierDonnees,
    agent: str,
    file: Callable[[], AbstractAsyncContextManager[Any]] | None = None,
) -> Callable[[str, Path], Awaitable[None]] | None:
    """Indexe les résumés du forum dans le RAG de l'agent si l'embedding local est là."""
    if _embedder(dossier) is None:
        return None
    moteur: list[Any] = []

    async def indexer(nom: str, chemin: Path) -> None:
        from estran.modules.rag.connecteurs import ConnecteurDossier

        if not moteur:
            from estran.modules.rag.embedding import E5_SMALL_INT8, EmbedderONNX, dossier_modele
            from estran.modules.rag.file_embedding import FileEmbedding
            from estran.modules.rag.pipeline import MoteurRag

            onnx = EmbedderONNX(dossier_modele(dossier.racine, E5_SMALL_INT8))
            onnx.charger()
            embedder = FileEmbedding.pour_racine(onnx, dossier.racine, file)
            moteur.append(MoteurRag(dossier.dossier_agent(agent) / "rag.db", embedder))
        await moteur[0].indexer(nom, ConnecteurDossier(chemin, exclure=("*.tmp",)))

    return indexer


def profil_modele(
    config: ConfigModeles, agent: str, niveau: str, force: str | None = None
) -> ProfilModele | None:
    """Profil du premier modèle essayé pour le niveau, ou du modèle forcé (ADR 0075)."""
    try:
        if force:
            entree = config.registre.obtenir(force)
        else:
            modeles = config.modeles_pour_niveau(niveau, agent)
            if not modeles:
                return None
            entree = modeles[0]
    except ErreurConfiguration:
        return None
    return ProfilModele(entree.profil_effectif.value, entree.consignes)


async def demarrer_mcp(
    assemble: AgentAssemble, lire_secret: Callable[[str], str | None] = secret_depuis_environnement
) -> list[ConnexionMcp]:
    """Lance les serveurs MCP et donne leurs outils exposés à la boucle (EF-OUT-04)."""
    if assemble.outils is None or not assemble.outils.config.mcp:
        return []
    connexions, outils, erreurs = await demarrer_serveurs_mcp(
        assemble.outils.config.mcp, lire_secret
    )
    for serveur, erreur in erreurs.items():
        print(f"Serveur MCP {serveur} : {erreur}", file=sys.stderr)
    catalogue = CatalogueOutils(detecter_systeme())
    for outil in outils:
        catalogue.ajouter(outil, str(outil.decrire().get("origine") or "mcp"))
    assemble.boucle.inscrire_outils(catalogue.outils())
    return connexions


def _embedder(dossier: DossierDonnees) -> Embedder | None:
    """Embedding local du RAG s'il est téléchargé ; sinon recherche plein texte seule."""
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        EmbedderONNX,
        dossier_modele,
        modele_present,
    )

    chemin = dossier_modele(dossier.racine, E5_SMALL_INT8)
    if not modele_present(E5_SMALL_INT8, chemin):
        return None
    return EmbedderONNX(chemin)


def executer_agent(
    agent: str, dossier: DossierDonnees, config: ConfigEstran, fichiers: FichiersConfig
) -> int:
    """Point d'entrée du processus d'agent ; rend le code de sortie."""
    flux_sortie = sys.stdout.buffer
    entree = sys.stdin.fileno()
    sys.stdout = sys.stderr  # la sortie standard n'appartient qu'au protocole
    sortie = SortieLiaison(flux_sortie)
    ancien_bus = definir_bus(bus_du_processus(config.telemetrie))
    # Sans télémétrie, la fin de carte est quand même transmise : le superviseur en fait un
    # point de sauvegarde automatique (EF-SAV-02).
    bus().brancher(PuitsLiaison(sortie, None if config.telemetrie.actif else EVENEMENTS_ESSENTIELS))
    try:
        assemble = assembler(
            agent, dossier, config, fichiers.charger_modeles(), fichiers.charger_politique(),
            fichiers.charger_budgets(), fichiers.charger_routage(),
            config_outils=fichiers.charger_outils(), config_agents=fichiers.charger_agents(),
            config_proactif=fichiers.charger_proactif(),
            lanceur_sous_agents=LanceurProcessus(
                commande_sous_agent(dossier.racine, fichiers), dossier
            ),
        )  # fmt: skip
    except Exception as exc:
        print(f"Agent {agent} : assemblage impossible : {exc}", file=sys.stderr)
        sortie.fermer()
        definir_bus(ancien_bus)
        return 1

    async def recharger() -> None:
        # Validée en entier avant d'être appliquée ; une erreur laisse l'ancienne active.
        modeles = fichiers.charger_modeles()
        politique = fichiers.charger_politique()
        budgets = fichiers.charger_budgets()
        routage = fichiers.charger_routage()
        agents = fichiers.charger_agents()
        outils = fichiers.charger_outils()
        proactif = fichiers.charger_proactif()
        exiger_niveaux(routage, modeles.roles.ordre_niveaux)
        if assemble.proactif is not None:
            assemble.proactif.remplacer_config(proactif)
        if assemble.outils is not None:
            assemble.outils.config = outils
        assemble.appel.remplacer_config(modeles)
        if assemble.config_agents:
            assemble.config_agents[0] = agents
        if assemble.politique is not None:
            assemble.politique.remplacer_config(politique)
        if assemble.budgets is not None:
            assemble.budgets.remplacer_config(budgets)
        if assemble.routeur is not None:
            assemble.routeur.remplacer_config(routage)
        if assemble.kanban is not None:
            assemble.kanban.definir_plafond_escalades(routage.plafond_escalades)
            assemble.kanban.definir_niveaux(modeles.roles.ordre_niveaux)

    async def principal() -> None:
        travailleur = TravailleurAgent(
            assemble.boucle, sortie.envoyer, config.superviseur, recharger=recharger,
            simultanees=config.boucle.boucles_simultanees, proactif=assemble.proactif,
        )  # fmt: skip
        boucle = asyncio.get_running_loop()
        lire_commandes(entree, boucle, travailleur.commande, travailleur.arreter)
        _ignorer_interruptions()
        connexions = await demarrer_mcp(assemble)
        arret = asyncio.Event()
        coordination: asyncio.Task[None] | None = None
        resumes: asyncio.Task[None] | None = None
        sources: asyncio.Task[None] | None = None
        surveillance = surveillance_sources(
            dossier, agent, fichiers.estran.parent, ouvrir_rag=assemble.rag
        )
        if surveillance is not None:
            sources = asyncio.create_task(
                surveillance.executer(arret), name="estran-surveillance-sources"
            )
        if assemble.resumeur is not None:
            resumes = asyncio.create_task(
                assemble.resumeur.executer(arret), name="estran-resumes-forum"
            )
        if assemble.coordinateur is not None:
            await assemble.coordinateur.charger_imputations()
            assemble.coordinateur.definir_reveil(travailleur.reveiller)
            coordination = asyncio.create_task(
                assemble.coordinateur.executer(arret), name="estran-coordination"
            )
        try:
            await travailleur.executer()
        finally:
            arret.set()
            for tache in (coordination, resumes, sources):
                if tache is not None:
                    with contextlib.suppress(Exception):
                        await tache
            for connexion in connexions:
                await connexion.arreter()

    try:
        asyncio.run(principal())
    finally:
        assemble.fermer()
        sortie.fermer()
        definir_bus(ancien_bus)
    return 0


def _ignorer_interruptions() -> None:
    """Ctrl+C vise le superviseur : c'est lui qui demande à l'agent de s'arrêter."""
    with contextlib.suppress(ValueError, OSError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)

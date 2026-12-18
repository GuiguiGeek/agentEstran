"""Service ``estran superviseur`` : assemblage et cycle de vie du processus superviseur.

- un seul superviseur par dossier de données (verrou du système, libéré même après un
  crash) ;
- bases migrées au démarrage, puis un processus par agent présent dans ``agents/`` ;
- télémétrie des agents reçue par la liaison et écrite dans ``telemetrie.db`` ;
- état publié dans ``<racine>/superviseur.json`` (``estran superviseur --etat``), journal
  dans ``<racine>/journaux/superviseur.log`` et la table ``journal`` (ADR 0054) ;
- planification (étape 4.6) : déclencheurs de ``planification.yaml``, file d'entrée et,
  si activé, serveur local des webhooks ;
- API locale et interface web servies dans le même processus (``api.actif``, étape 1.8),
  adresse publiée dans ``<racine>/interface.json`` ;
- monitoring (lot 5) : relevés de la machine toutes les 10 s dans ``telemetrie.db`` et
  moteur d'alertes de ``alertes.yaml``, branché sur le bus (ADR 0034, 0035) ;
- arrêt propre sur SIGTERM ou Ctrl+C (ET-ARC-03) ; SIGHUP relit la configuration à chaud
  sous Linux et macOS.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from estran.api import NOM_ADRESSE, ContexteApi, ServeurApi, creer_application, ouvrir_socket
from estran.api.authentification import gardien_pour
from estran.api.demandes import generateur_depuis_config
from estran.api.telephone import preparer_telephone
from estran.api.vues import recus_carte
from estran.core.alertes import ConfigAlertes, MoteurAlertes, charger_alertes
from estran.core.budgets import ConfigBudgets, GardienBudgets
from estran.core.config import ConfigEstran
from estran.core.controle import CentreControle
from estran.core.evenements import bus, bus_du_processus, definir_bus
from estran.core.liaison import TypeMessage
from estran.core.planification import (
    ConfigPlanification,
    Planificateur,
    charger_planification,
)
from estran.core.superviseur import Superviseur
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.assistant.service import Assistant
from estran.modules.bus import synchroniser_annuaire
from estran.modules.canaux import assembler_canal, lire_secret
from estran.modules.coffre import coffre_du_processus
from estran.modules.competences import CompetencesSQLite, semer_competences_livrees
from estran.modules.controle import RegistreApprobationsSQLite, RegistreConsommationSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.planification import (
    IssuesGitHub,
    RegistrePlanificationSQLite,
    ServeurWebhooks,
)
from estran.modules.plateforme import PlateformeLocale
from estran.modules.superviseur.agent import FichiersConfig
from estran.modules.superviseur.alertes import SondesSuperviseur, assembler_alertes
from estran.modules.superviseur.gestion import GestionAgents
from estran.modules.superviseur.passerelle import GardienPasserelle
from estran.modules.superviseur.points_auto import PointsAutomatiques
from estran.modules.superviseur.processus import LanceurLocal
from estran.modules.superviseur.synchro import SynchronisationAutomatique
from estran.modules.superviseur.verrou import VerrouOccupe, VerrouSuperviseur
from estran.modules.superviseur.verrous_instance import LanceurVerrouille, VerrousInstance
from estran.modules.telemetrie import PuitsOTLP, PuitsSQLite, ReleveurMachine
from estran.modules.telemetrie.journal import Journalisation, configurer_journalisation
from estran.modules.telemetrie.otlp import en_tetes
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import IdentiteMachine, PointsSauvegarde
from estran.persistance.sauvegarde.points import FICHIER_ECHEC

journal = logging.getLogger("estran.superviseur")

NOM_ETAT = "superviseur.json"
NOM_VERROU = "superviseur.lock"
#: Journal texte du superviseur, relatif à la racine des données (ADR 0054).
NOM_JOURNAL = "journaux/superviseur.log"


@dataclass(frozen=True)
class Lancement:
    """Tout ce qu'il faut pour lancer le superviseur et ses agents."""

    dossier: DossierDonnees
    config: ConfigEstran
    fichiers: FichiersConfig
    fichier_env: Path | None = None


def chemin_etat(dossier: DossierDonnees) -> Path:
    return dossier.racine / NOM_ETAT


def ecrire_etat(chemin: Path, etat: Mapping[str, Any]) -> None:
    """Écriture atomique : un lecteur ne voit jamais un fichier à moitié écrit."""
    provisoire = chemin.with_suffix(".json.tmp")
    provisoire.write_text(
        json.dumps(etat, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    provisoire.replace(chemin)


def lire_etat(dossier: DossierDonnees) -> tuple[bool, dict[str, Any] | None]:
    """Le superviseur tourne-t-il, et son dernier état publié."""
    en_marche = False
    verrou = VerrouSuperviseur(dossier.racine / NOM_VERROU)
    if dossier.racine.is_dir():
        try:
            verrou.acquerir()
        except VerrouOccupe:
            en_marche = True
        else:
            verrou.liberer()
    try:
        etat = json.loads(chemin_etat(dossier).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        etat = None
    return en_marche, etat if isinstance(etat, dict) else None


def commande_agent(lancement: Lancement, agent: str) -> list[str]:
    """``python -m estran agent <nom>`` avec les mêmes fichiers que le superviseur."""
    f = lancement.fichiers
    commande = [
        sys.executable, "-m", "estran", "agent", agent,
        "--racine", str(lancement.dossier.racine.resolve()),
        "--fichier", str(f.estran.resolve()),
        "--modeles", str(f.modeles.resolve()),
        "--roles", str(f.roles.resolve()),
        "--politique", str(f.politique.resolve()),
        "--budgets", str(f.budgets.resolve()),
        "--outils", str(f.outils.resolve()),
        "--routage", str(f.routage.resolve()),
        "--agents", str(f.agents.resolve()),
        "--proactif", str(f.proactif.resolve()),
    ]  # fmt: skip
    if lancement.fichier_env is not None:
        commande += ["--env", str(lancement.fichier_env.resolve())]
    return commande


def configurer_journal(dossier: DossierDonnees, config: ConfigEstran) -> Journalisation:
    """Console, ``journaux/superviseur.log`` et table ``journal`` (purgée par le superviseur)."""
    return configurer_journalisation(
        dossier.racine, config.journal, "superviseur", purger=True,
        nom_fichier=Path(NOM_JOURNAL).name,
    )  # fmt: skip


def executer_superviseur(lancement: Lancement) -> int:
    dossier = lancement.dossier
    initialiser(dossier, [])
    verrou = VerrouSuperviseur(dossier.racine / NOM_VERROU)
    try:
        verrou.acquerir()
    except VerrouOccupe as exc:
        # Code 0 : le service ne doit pas relancer en boucle un doublon.
        print(exc, file=sys.stderr)
        return 0
    journalisation = configurer_journal(dossier, lancement.config)
    ancien_bus = definir_bus(bus_du_processus(lancement.config.telemetrie))
    puits: PuitsSQLite | None = None
    if lancement.config.telemetrie.actif:
        puits = PuitsSQLite(dossier.telemetrie_db, lancement.config.telemetrie)
        bus().brancher(puits)
    export: PuitsOTLP | None = None
    if lancement.config.telemetrie.otlp.actif:
        otlp = lancement.config.telemetrie.otlp
        entetes = en_tetes(lire_secret(otlp.secret_entetes) if otlp.secret_entetes else None)
        export = PuitsOTLP(otlp, entetes=entetes)
        bus().brancher(export)
        journal.info("Export OTLP vers %s", otlp.url)
    agents = dossier.agents_existants()
    if not agents:
        journal.warning(
            "Aucun agent dans %s : en créer un avec « estran agents creer NOM ».",
            dossier.agents,
        )
    journal.info("Superviseur démarré (PID %s), agents : %s", os.getpid(), ", ".join(agents))
    try:
        asyncio.run(_superviser(lancement, agents))
    finally:
        with contextlib.suppress(Exception):
            asyncio.run(bus().vider())
        if puits is not None:
            puits.fermer()
        if export is not None:
            export.fermer()
        definir_bus(ancien_bus)
        verrou.liberer()
        journal.info("Superviseur arrêté.")
        journalisation.fermer()
    return 0


async def _superviser(lancement: Lancement, agents: Sequence[str]) -> None:
    fichiers = lancement.fichiers
    gestion = GestionAgents(lancement.dossier, fichiers.agents)
    #: Agents qui tournent, liste partagée avec le centre de contrôle et le planificateur.
    courants: list[str] = gestion.voulus()[0]
    dernier: list[tuple[tuple[str, ...], tuple[str, ...]] | None] = [None]

    def valider_config() -> None:
        """Valide tout ce qui est relu à chaud, puis reporte les profils dans l'annuaire."""
        fichiers.valider()
        synchroniser_annuaire(lancement.dossier.commun_db, fichiers.charger_agents(), courants)

    def agents_voulus() -> tuple[list[str], dict[str, str]]:
        """Agents à faire tourner (EF-AGT-05) ; l'annuaire suit leurs changements."""
        voulus, suspendus = gestion.voulus()
        cle = (tuple(voulus), tuple(sorted(suspendus)))
        if cle != dernier[0]:
            dernier[0] = cle
            courants[:] = voulus
            with contextlib.suppress(Exception):  # configuration invalide : signalée ailleurs
                synchroniser_annuaire(
                    lancement.dossier.commun_db, fichiers.charger_agents(), voulus
                )
        return voulus, suspendus

    try:
        valider_config()
    except ErreurConfiguration as exc:
        journal.error("%s", exc)
    await _semer_competences(lancement.dossier)
    # Verrous d'instance (ET-SAV-05, EF-MIG-05) : un agent ne tourne que sur une machine.
    depot_etat = lancement.dossier.depot_etat(lancement.config)
    verrous_instance = VerrousInstance(
        depot_etat, IdentiteMachine.charger(lancement.dossier.racine)
    )
    superviseur = Superviseur(
        agents,
        LanceurVerrouille(
            LanceurLocal(lambda agent: commande_agent(lancement, agent)), verrous_instance
        ),
        lancement.config.superviseur,
        pid=os.getpid(),
        fichiers_a_chaud=fichiers.a_chaud(),
        valider_config=valider_config,
        fichiers_redemarrage=(fichiers.estran,),
        publier=lambda etat: ecrire_etat(chemin_etat(lancement.dossier), etat),
        agents_voulus=agents_voulus,
    )
    _brancher_signaux(superviseur)
    controle = assembler_controle(lancement, courants, superviseur)
    arret = asyncio.Event()
    # Passerelle des modèles (ADR 0052) : préparée avant le lancement des agents, qui
    # héritent de son adresse et de son jeton ; arrêtée après eux.
    arret_passerelle = asyncio.Event()
    tache_passerelle = None
    if lancement.config.superviseur.passerelle_modeles:
        passerelle = GardienPasserelle(
            lancement.dossier.racine,
            lancement.config.superviseur,
            lancement.fichier_env,
            journal=lancement.config.journal,
        )
        passerelle.preparer()
        tache_passerelle = asyncio.create_task(
            passerelle.executer(arret_passerelle), name="estran-passerelle"
        )
    taches = [
        asyncio.create_task(controle.centre.executer(arret), name="estran-controle"),
        asyncio.create_task(controle.planificateur.executer(arret), name="estran-planification"),
    ]
    if controle.releveur is not None:
        taches.append(asyncio.create_task(controle.releveur.executer(arret), name="estran-machine"))
    bus().brancher(controle.alertes)
    taches.append(asyncio.create_task(controle.alertes.executer(arret), name="estran-alertes"))
    # Points de sauvegarde automatiques (EF-SAV-02, ET-CFG-03) : fin de carte, configuration
    # rechargée, et périodiques. Branchés sur le bus, qui reçoit les événements des agents.
    points_auto = PointsAutomatiques(
        lambda: PointsSauvegarde(
            lancement.dossier,
            lancement.dossier.depot_etat(lancement.config),
            dossier_config=lancement.fichiers.estran.parent,
        ),
        lancement.config.sauvegardes,
    )
    bus().brancher(points_auto)
    tache_points = asyncio.create_task(points_auto.executer(arret), name="estran-points")
    taches.append(asyncio.create_task(verrous_instance.executer(arret), name="estran-verrous"))
    # Envoi vers le dépôt distant à la fréquence choisie (EF-VER-07, ADR 0041).
    synchro = SynchronisationAutomatique(
        lancement.dossier.racine, depot_etat, lancement.config.depot_etat, coffre_du_processus
    )
    taches.append(asyncio.create_task(synchro.executer(arret), name="estran-synchro"))
    serveur = _serveur_api(lancement, superviseur, controle, gestion)
    tache_api = None
    if serveur is not None:
        tache_api = asyncio.create_task(serveur.servir(), name="estran-api")
        journal.info("Interface web : %s", serveur.url)
    try:
        if controle.webhooks is not None:
            try:
                await controle.webhooks.demarrer()
                journal.info(
                    "Webhooks reçus sur http://%s:%s/webhooks/<declencheur>",
                    controle.webhooks.hote, controle.webhooks.port,
                )  # fmt: skip
            except OSError as exc:
                journal.error("Serveur des webhooks impossible à démarrer : %s", exc)
        await superviseur.executer()
    finally:
        if serveur is not None and tache_api is not None:
            serveur.arreter()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(tache_api, timeout=5)
        arret.set()
        bus().debrancher(points_auto)
        bus().debrancher(controle.alertes)
        for tache in taches:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await tache
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asyncio.wait_for(tache_points, timeout=60)
        if controle.webhooks is not None:
            await controle.webhooks.fermer()
        await controle.fermer()
        await asyncio.to_thread(verrous_instance.liberer_tous)
        arret_passerelle.set()
        if tache_passerelle is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(tache_passerelle, timeout=15)


async def _semer_competences(dossier: DossierDonnees) -> None:
    """Compétences livrées avec Estran, ajoutées si absentes (ADR 0075)."""
    magasin = CompetencesSQLite(dossier.commun_db)
    try:
        ajoutees = await semer_competences_livrees(magasin)
        if ajoutees:
            journal.info("Compétences livrées ajoutées : %s", ", ".join(ajoutees))
    except Exception as exc:  # une compétence livrée ne doit pas empêcher le démarrage
        journal.warning("Compétences livrées non ajoutées : %s", exc)
    finally:
        magasin.fermer()


def _serveur_api(
    lancement: Lancement,
    superviseur: Superviseur,
    controle: Controle | None = None,
    gestion: GestionAgents | None = None,
) -> ServeurApi | None:
    """Le serveur de l'interface, ou ``None`` s'il est désactivé ou ne peut pas démarrer.

    Un problème d'interface (port, adresse refusée) est journalisé mais n'empêche jamais
    la supervision des agents.
    """
    api = lancement.config.api
    if not api.actif:
        return None
    try:
        sock = ouvrir_socket(api.hote, api.port)
    except (ErreurConfiguration, OSError) as exc:
        journal.error("Interface web non démarrée : %s", exc)
        return None

    async def commander(agent: str, type_: TypeMessage, champs: Mapping[str, Any]) -> bool:
        return await superviseur.commander(agent, type_, **champs)

    def points() -> PointsSauvegarde:
        return PointsSauvegarde(
            lancement.dossier,
            lancement.dossier.depot_etat(lancement.config),
            dossier_config=lancement.fichiers.estran.parent,
        )

    assistant = Assistant(
        lancement.dossier.racine,
        lancement.fichiers.estran.parent,
        gestion=(lambda: gestion) if gestion is not None else None,
        points=points,
    )
    from estran.core.multi_agents import charger_agents
    from estran.modules.ressources import FileRessourcesSQLite

    files_repartition = FileRessourcesSQLite(
        lancement.dossier.commun_db, lambda: charger_agents(lancement.fichiers.agents)
    )
    contexte = ContexteApi(
        lancement.dossier,
        lancement.fichiers.fichier_interface,
        etat_superviseur=superviseur.etat.vers_dict,
        commander=commander,
        points=points,
        planification=controle.planificateur if controle is not None else None,
        alertes=controle.alertes if controle is not None else None,
        budgets=controle.budgets if controle is not None else None,
        acces=gardien_pour(api, lancement.dossier.racine),
        telephone=preparer_telephone(
            lancement.dossier.racine, api.telephone_comptes, sock.getsockname()[1]
        ),
        gestion=gestion,
        arreter=superviseur.arreter,
        depot_etat=lancement.config.depot_etat,
        assistant=assistant,
        dossier_config=lancement.fichiers.estran.parent,
        repartition=lambda: generateur_depuis_config(
            lancement.fichiers.charger_modeles,
            lancement.dossier.commun_db,
            lancement.fichiers.agents,
            files=files_repartition,
        ),
    )
    contexte.inscrire_fermeture(files_repartition.fermer)
    serveur = ServeurApi(
        creer_application(contexte),
        sock,
        capter_signaux=False,
        fichier_adresse=lancement.dossier.racine / NOM_ADRESSE,
        jeton_bureau=contexte.jeton_bureau,
    )
    if not assistant.termine:
        journal.warning(
            "Premier lancement : terminez la configuration dans l'assistant, %s "
            "(sans écran : « estran assistant --reseau »).",
            serveur.url,
        )
    return serveur


@dataclass
class Controle:
    """Centre de contrôle du superviseur et ce qu'il faut fermer à la fin."""

    centre: CentreControle
    a_fermer: list[Callable[[], Any]]
    planificateur: Planificateur
    alertes: MoteurAlertes
    budgets: GardienBudgets
    webhooks: ServeurWebhooks | None = None
    releveur: ReleveurMachine | None = None

    async def fermer(self) -> None:
        for f in reversed(self.a_fermer):
            with contextlib.suppress(Exception):
                resultat = f()
                if asyncio.iscoroutine(resultat):
                    await resultat


def _fermer_kanbans(kanbans: Mapping[str, KanbanSQLite]) -> None:
    for k in kanbans.values():
        k.fermer()


def assembler_controle(
    lancement: Lancement, agents: Sequence[str], superviseur: Superviseur
) -> Controle:
    """Canaux en réception, approbations, budgets et commandes du propriétaire (lot 4)."""
    dossier = lancement.dossier
    kanbans: dict[str, KanbanSQLite] = {}

    def kanban(agent: str) -> KanbanSQLite:
        if agent not in kanbans:
            kanbans[agent] = KanbanSQLite(dossier.agent_db(agent))
        return kanbans[agent]

    approbations = RegistreApprobationsSQLite(dossier.commun_db)
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    fichiers = lancement.fichiers
    try:
        config_budgets = fichiers.charger_budgets()
    except ErreurConfiguration as exc:
        journal.error("%s", exc)
        config_budgets = ConfigBudgets()
    gardien = GardienBudgets(config_budgets, consommation)
    canaux = assembler_canal(lancement.config.canaux)
    if not canaux:
        journal.warning(
            "Aucun canal actif (canaux: dans estran.yaml) : approbations par la CLI seulement."
        )

    def recharger() -> None:
        gardien.remplacer_config(fichiers.charger_budgets())

    centre = CentreControle(
        pilote=superviseur, agents=agents, kanban=kanban, approbations=approbations,
        canaux=canaux, budgets=gardien, recharger=recharger,
    )  # fmt: skip
    planificateur, registre = assembler_planification(
        lancement, agents, superviseur, kanban, gardien, centre
    )
    centre.planification = planificateur
    webhooks = None
    config_webhooks = planificateur.config.webhooks
    if config_webhooks.actif:
        webhooks = ServeurWebhooks(
            planificateur.recevoir_webhook, hote=config_webhooks.hote,
            port=config_webhooks.port, taille_max=config_webhooks.taille_max_ko * 1024,
        )  # fmt: skip
    a_fermer: list[Callable[[], Any]] = [approbations.fermer, consommation.fermer]
    a_fermer += [registre.fermer, lambda: _fermer_kanbans(kanbans)]
    a_fermer += [c.fermer for c in canaux if hasattr(c, "fermer")]
    releveur, moteur, registre_alertes = assembler_monitoring(
        lancement, superviseur, approbations, centre
    )
    a_fermer += [registre_alertes.fermer]
    if releveur is not None:
        a_fermer.append(releveur.fermer)
    return Controle(
        centre, a_fermer, planificateur, moteur, gardien, webhooks=webhooks, releveur=releveur
    )


def assembler_monitoring(
    lancement: Lancement, superviseur: Superviseur, approbations: RegistreApprobationsSQLite,
    centre: CentreControle,
) -> tuple[ReleveurMachine | None, MoteurAlertes, Any]:  # fmt: skip
    """Relevés de la machine (ADR 0034) et moteur d'alertes (ADR 0035)."""
    dossier = lancement.dossier
    telemetrie = lancement.config.telemetrie
    releveur = None
    if telemetrie.machine_intervalle_s is not None:
        plateforme = PlateformeLocale()
        releveur = ReleveurMachine(
            dossier.telemetrie_db,
            lambda: plateforme.mesurer_machine(dossier.racine),
            intervalle_s=telemetrie.machine_intervalle_s,
            retention_jours=telemetrie.retention_spans_jours,
        )
    try:
        config = charger_alertes(lancement.fichiers.alertes)
    except ErreurConfiguration as exc:
        journal.error("%s", exc)
        config = ConfigAlertes()
    sondes = SondesSuperviseur(
        superviseur.etats_agents, dossier.telemetrie_db, approbations, releveur,
        dossier.racine / FICHIER_ECHEC,
    )  # fmt: skip
    moteur, registre = assembler_alertes(
        lancement.fichiers.alertes, dossier.commun_db, sondes, centre.alerter, config=config
    )
    return releveur, moteur, registre


def assembler_planification(
    lancement: Lancement, agents: Sequence[str], superviseur: Superviseur,
    kanban: Callable[[str], KanbanSQLite], gardien: GardienBudgets, centre: CentreControle,
) -> tuple[Planificateur, RegistrePlanificationSQLite]:  # fmt: skip
    """Planificateur des déclencheurs (étape 4.6), relu à chaud quand le fichier change."""
    chemin = lancement.fichiers.planification
    try:
        config = charger_planification(chemin)
    except ErreurConfiguration as exc:
        journal.error("%s", exc)
        config = ConfigPlanification()
    signature: list[tuple[int, int] | None] = [_signature(chemin)]

    def recharger() -> ConfigPlanification | None:
        actuelle = _signature(chemin)
        if actuelle == signature[0]:
            return None
        signature[0] = actuelle
        return charger_planification(chemin)  # une erreur garde l'ancienne configuration

    async def reveiller(agent: str) -> bool:
        return await superviseur.commander(agent, TypeMessage.REVEILLER)

    async def lire_resultat(agent: str, carte: str) -> str | None:
        """Livrable du dernier reçu de la carte (ADR 0057), pour l'issue GitHub (ADR 0071)."""
        recus = await asyncio.to_thread(recus_carte, lancement.dossier, agent, carte)
        for boucle in recus:
            recu = boucle.get("recu") or {}
            if recu.get("resultat"):
                return str(recu["resultat"])
        return None

    registre = RegistrePlanificationSQLite(lancement.dossier.commun_db)
    planificateur = Planificateur(
        config, registre, kanban, agents=agents, budgets=gardien, reveiller=reveiller,
        notifier=centre.notifier, lire_secret=lire_secret,
        base=chemin.resolve().parent.parent, recharger=recharger,
        issues=IssuesGitHub(), lire_resultat=lire_resultat,
    )  # fmt: skip
    return planificateur, registre


def _signature(chemin: Path) -> tuple[int, int] | None:
    try:
        infos = chemin.stat()
    except OSError:
        return None
    return (infos.st_mtime_ns, infos.st_size)


def _brancher_signaux(superviseur: Superviseur) -> None:
    boucle = asyncio.get_running_loop()

    taches: set[asyncio.Task[bool]] = set()

    def recharger() -> None:
        tache = boucle.create_task(superviseur.recharger())
        taches.add(tache)
        tache.add_done_callback(taches.discard)

    if sys.platform != "win32":
        boucle.add_signal_handler(signal.SIGTERM, superviseur.arreter)
        boucle.add_signal_handler(signal.SIGINT, superviseur.arreter)
        boucle.add_signal_handler(signal.SIGHUP, recharger)
        return

    def arreter(_signal: int, _cadre: Any) -> None:
        boucle.call_soon_threadsafe(superviseur.arreter)

    for nom in ("SIGINT", "SIGTERM", "SIGBREAK"):
        numero = getattr(signal, nom, None)
        if numero is not None:
            with contextlib.suppress(ValueError, OSError):
                signal.signal(numero, arreter)

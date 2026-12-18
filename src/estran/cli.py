"""Interface en ligne de commande : ``estran``.

Commandes du squelette :
  estran --version
  estran config verifier [--fichier estran.yaml]
  estran config schema
  estran plateforme
  estran modules
  estran theme lister
  estran theme verifier <id | dossier> [--corriger]
  estran theme compiler [--config config/interface.yaml] [--sortie fichier.css]
  estran theme apercu --sortie galerie.html
  estran theme schema
  estran demarrage installer|desinstaller|etat [--mode utilisateur|systeme] [--simuler]
  estran donnees initialiser [--racine DOSSIER] [--agent NOM]...
  estran donnees etat [--racine DOSSIER]
  estran modeles verifier | lister | tester <nom> | schema {modeles,roles}
  estran sauvegarde creer [--nom NOM] [--complet]
  estran sauvegarde lister
  estran sauvegarde comparer <point> <point>
  estran sauvegarde restaurer <point> [--agent NOM]... [--avec-config] [--oui]
  estran sauvegarde verrous
  estran depot relier URL [--frequence F] [--sans-chiffrement] | etat | synchroniser | delier | cle
  estran migration cloner SOURCE | analyser | importer [--chemin A=N]... | exporter --sortie Z
  estran migration reprendre AGENT
  estran superviseur [--etat]
  estran agent <nom>   (lancé par le superviseur)
  estran bureau preparer | exporter --dossier D   (application de bureau)
  estran interface [--racine DOSSIER] [--port N] [--ouvrir] [--mot-de-passe]
  estran journaux afficher|niveaux|niveau|fichiers  (journaux de débogage, ADR 0054)
  estran epopees lister|creer|dependance|rattacher [--agent NOM]  (ADR 0093)
  estran assistant [--reseau] [--port N] [--ouvrir] [--reprendre]
  estran telephone etat|connecter|activer|retirer [--port N]  (Tailscale, ADR 0097)
  estran rag modele telecharger | etat [--racine DOSSIER]
  estran rag indexer --agent NOM (--dossier CHEMIN | --depot URL | --web URL) [--nom SOURCE]
  estran rag chercher "requête" --agent NOM [-k 5] [--contexte]
  estran rag evaluer questions.yaml --agent NOM
  estran rag reconstruire [--agent NOM | --tous]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from estran import __version__
from estran.cli_alertes import ajouter_analyseur as ajouter_analyseur_alertes
from estran.cli_bureau import ajouter_analyseur as ajouter_analyseur_bureau
from estran.cli_competences import ajouter_commandes as ajouter_commandes_competences
from estran.cli_competences import executer as executer_competences
from estran.cli_controle import ajouter_analyseur as ajouter_analyseur_controle
from estran.cli_emplacement import ajouter_options as ajouter_options_emplacement
from estran.cli_emplacement import avant_lancement, code_de_sortie, commande_emplacement
from estran.cli_epopees import ajouter_analyseur as ajouter_analyseur_epopees
from estran.cli_journaux import ajouter_analyseur as ajouter_analyseur_journaux
from estran.cli_memoire import ajouter_commandes
from estran.cli_memoire import executer as executer_memoire
from estran.cli_migration import ajouter_analyseurs as ajouter_analyseurs_migration
from estran.cli_multi_agents import ajouter_analyseurs as ajouter_analyseurs_multi_agents
from estran.cli_outils import ajouter_analyseur as ajouter_analyseur_outils
from estran.cli_planification import ajouter_analyseur as ajouter_analyseur_planification
from estran.cli_proactif import ajouter_analyseur as ajouter_analyseur_proactif
from estran.cli_processus import ajouter_options as ajouter_options_processus
from estran.cli_processus import executer as executer_processus
from estran.core.chargeur import lister_modules
from estran.core.config import charger_config, schema_json
from estran.core.registre_modeles import (
    ConfigModeles,
    charger_config_modeles,
    schema_registre,
    schema_roles,
)
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurEstran,
    ErreurPermanente,
    ErreurTemporaire,
)
from estran.interfaces.types import Niveau
from estran.modules.coffre import installer_coffre
from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme.demarrage import (
    appliquer,
    executable_windows_sans_console,
)
from estran.persistance import DossierDonnees, EtatMigration, etats, initialiser, resoudre_racine
from estran.persistance.migration import sauvegarde_avant_migration
from estran.persistance.sauvegarde import (
    DonneesAbsentes,
    ErreurDepot,
    ErreurRestauration,
    PointEnCours,
    PointsSauvegarde,
    Restauration,
    SecretsDetectes,
    verrous,
)
from estran.themes.apercu import generer_apercu
from estran.themes.catalogue import Catalogue, ErreurTheme, charger_theme
from estran.themes.compilateur import compiler_css
from estran.themes.modele import charger_config_interface, schema_interface
from estran.themes.validateur import corriger, verifier

#: Sous-commande lancée par le démarrage automatique : le superviseur (étape 1.6).
SOUS_COMMANDE_SERVICE = "superviseur"


def commande_par_defaut(systeme: str) -> list[str]:
    """Commande lancée au démarrage : l'interpréteur courant, donc le bon environnement."""
    executable = sys.executable
    if systeme == "windows":
        executable = executable_windows_sans_console(executable)
    return [executable, "-m", "estran", SOUS_COMMANDE_SERVICE]


def _forcer_utf8() -> None:
    """UTF-8 partout, y compris sous Windows (ET-PLT-03)."""
    for flux in (sys.stdout, sys.stderr):
        reconfigurer = getattr(flux, "reconfigure", None)
        if reconfigurer is not None:
            reconfigurer(encoding="utf-8")


def _analyseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="estran", description="Agent harnais autonome Estran.")
    p.add_argument("--version", action="version", version=f"estran {__version__}")
    sous = p.add_subparsers(dest="commande")

    config = sous.add_parser("config", help="Configuration")
    sous_config = config.add_subparsers(dest="action", required=True)
    verifier = sous_config.add_parser("verifier", help="Valider estran.yaml")
    verifier.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    verifier.add_argument("--env", type=Path, default=Path(".env"))
    sous_config.add_parser("schema", help="Afficher le schéma JSON de estran.yaml")

    sous.add_parser("plateforme", help="Afficher la plateforme détectée")
    sous.add_parser("modules", help="Lister les modules et plugins installés")

    theme = sous.add_parser("theme", help="Thèmes de l'interface")
    sous_theme = theme.add_subparsers(dest="action", required=True)
    sous_theme.add_parser("lister", help="Lister les thèmes disponibles")
    t_verifier = sous_theme.add_parser("verifier", help="Contrôler l'accessibilité d'un thème")
    t_verifier.add_argument("theme", help="Identifiant d'un thème, ou chemin de son dossier")
    t_verifier.add_argument(
        "--corriger", action="store_true", help="Afficher aussi le résultat après correction"
    )
    t_compiler = sous_theme.add_parser("compiler", help="Produire les propriétés CSS")
    t_compiler.add_argument("--config", type=Path, default=Path("config/interface.yaml"))
    t_compiler.add_argument("--sortie", type=Path, help="Fichier CSS (sinon sortie standard)")
    t_apercu = sous_theme.add_parser("apercu", help="Générer la galerie HTML des thèmes")
    t_apercu.add_argument("--sortie", type=Path, required=True)
    sous_theme.add_parser("schema", help="Afficher le schéma JSON de interface.yaml")

    demarrage = sous.add_parser(
        "demarrage", help="Démarrage automatique avec la machine (EF-PLT-03)"
    )
    sous_demarrage = demarrage.add_subparsers(dest="action", required=True)
    for nom, aide in (
        ("installer", "Lancer Estran au démarrage et le relancer après un crash"),
        ("desinstaller", "Retirer le démarrage automatique"),
        ("etat", "Indiquer si le démarrage automatique est en place"),
    ):
        action = sous_demarrage.add_parser(nom, help=aide)
        action.add_argument(
            "--mode",
            choices=("utilisateur", "systeme"),
            default="utilisateur",
            help="systeme : service systemd système (Linux, Raspberry Pi), demande sudo",
        )
        if nom != "etat":
            action.add_argument(
                "--simuler",
                action="store_true",
                help="Afficher les fichiers et commandes sans rien modifier",
            )
        if nom == "installer":
            action.add_argument(
                "commande_service",
                nargs=argparse.REMAINDER,
                help="Commande à lancer, après « -- » (défaut : python -m estran superviseur)",
            )

    donnees = sous.add_parser("donnees", help="Bases de données et dossier de données")
    sous_donnees = donnees.add_subparsers(dest="action", required=True)
    init = sous_donnees.add_parser(
        "initialiser", help="Créer le dossier de données et migrer toutes les bases"
    )
    init.add_argument("--agent", action="append", default=[], help="Agent à créer (répétable)")
    etat = sous_donnees.add_parser("etat", help="Révision de schéma de chaque base")
    for commande in (init, etat):
        commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
        commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    ajouter_options_emplacement(sous_donnees)

    sauvegarde = sous.add_parser(
        "sauvegarde", help="Points de sauvegarde du dépôt d'état (exporter, restaurer)"
    )
    sous_sauvegarde = sauvegarde.add_subparsers(dest="action", required=True)
    s_creer = sous_sauvegarde.add_parser("creer", help="Créer un point de sauvegarde nommé")
    s_creer.add_argument("--nom", default="manuel", help="Nom du point (défaut : manuel)")
    s_creer.add_argument(
        "--complet", action="store_true", help="Tout réexporter au lieu de l'incrémental"
    )
    s_lister = sous_sauvegarde.add_parser("lister", help="Lister les points de sauvegarde")
    s_comparer = sous_sauvegarde.add_parser("comparer", help="Comparer deux points")
    s_comparer.add_argument("avant", help="Étiquette ou commit du premier point")
    s_comparer.add_argument("apres", help="Étiquette ou commit du second point")
    s_restaurer = sous_sauvegarde.add_parser(
        "restaurer", help="Remettre l'installation dans l'état d'un point"
    )
    s_restaurer.add_argument("point", help="Étiquette (sauvegarde/…) ou commit du point")
    s_restaurer.add_argument(
        "--agent", action="append", default=None, help="Ne restaurer que cet agent (répétable)"
    )
    s_restaurer.add_argument(
        "--avec-config", action="store_true", help="Restaurer aussi les fichiers de config/"
    )
    s_restaurer.add_argument("--oui", action="store_true", help="Ne pas demander confirmation")
    s_verrous = sous_sauvegarde.add_parser("verrous", help="Verrous d'instance des agents")
    for commande in (s_creer, s_lister, s_comparer, s_restaurer, s_verrous):
        commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
        commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))

    modeles = sous.add_parser("modeles", help="Registre de modèles")
    modeles.add_argument("--modeles", type=Path, default=Path("config/modeles.yaml"))
    modeles.add_argument("--roles", type=Path, default=Path("config/roles.yaml"))
    modeles.add_argument("--env", type=Path, default=Path(".env"))
    sous_modeles = modeles.add_subparsers(dest="action", required=True)
    sous_modeles.add_parser("verifier", help="Valider modeles.yaml et roles.yaml")
    sous_modeles.add_parser("lister", help="Lister les modèles et leurs affectations")
    tester = sous_modeles.add_parser(
        "tester", help="Tester un modèle : connexion, tokens, latence, capacités"
    )
    tester.add_argument("nom", help="Nom du modèle dans le registre")
    schema = sous_modeles.add_parser("schema", help="Afficher un schéma JSON")
    schema.add_argument("fichier", choices=["modeles", "roles"])

    superviseur = sous.add_parser(
        SOUS_COMMANDE_SERVICE,
        help="Lancer les agents, les surveiller et les relancer (service, étape 1.6)",
    )
    superviseur.add_argument(
        "--etat", action="store_true", help="Afficher l'état du superviseur et des agents"
    )
    agent = sous.add_parser("agent", help="Processus d'un agent (lancé par le superviseur)")
    agent.add_argument("nom", help="Nom de l'agent")
    sous_agent = sous.add_parser(
        "sous-agent",
        help="Processus d'un sous-agent éphémère (lancé par un agent ; mission sur stdin)",
    )
    sous_agent.add_argument("nom", help="Nom de l'agent parent")
    for commande in (superviseur, agent, sous_agent):
        ajouter_options_processus(commande)
    superviseur.add_argument(
        "--planification", type=Path, default=Path("config/planification.yaml")
    )
    superviseur.add_argument("--alertes", type=Path, default=Path("config/alertes.yaml"))
    interface = sous.add_parser(
        "interface",
        help="Servir l'interface web seule (sans le superviseur, donc sans commandes aux agents)",
    )
    interface.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    interface.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    interface.add_argument("--interface", type=Path, help="interface.yaml (sinon à côté)")
    interface.add_argument("--hote", help="Adresse d'écoute (bouclage uniquement)")
    interface.add_argument("--port", type=int, help="Port préféré (sinon config)")
    interface.add_argument("--ouvrir", action="store_true", help="Ouvrir le navigateur")
    interface.add_argument(
        "--mot-de-passe",
        action="store_true",
        help="Créer ou changer le mot de passe de l'interface, puis quitter",
    )
    assistant = sous.add_parser(
        "assistant",
        help="Assistant de premier lancement dans le navigateur (aussi depuis le réseau local)",
    )
    assistant.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    assistant.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    assistant.add_argument("--interface", type=Path, help="interface.yaml (sinon à côté)")
    assistant.add_argument(
        "--reseau",
        action="store_true",
        help="Installation sans écran : ouvrir l'assistant au réseau local, protégé par un code "
        "à usage unique, jusqu'à la fin de la configuration",
    )
    assistant.add_argument("--hote", help="Adresse d'écoute (avec --reseau : 0.0.0.0 par défaut)")
    assistant.add_argument("--port", type=int, help="Port préféré (sinon config)")
    assistant.add_argument("--ouvrir", action="store_true", help="Ouvrir le navigateur")
    assistant.add_argument(
        "--reprendre", action="store_true", help="Rouvrir l'assistant déjà terminé"
    )
    from estran.cli_telephone import ajouter_parseur as ajouter_parseur_telephone

    ajouter_parseur_telephone(sous)
    rag = sous.add_parser("rag", help="RAG : modèle d'embedding et index")
    sous_rag = rag.add_subparsers(dest="objet", required=True)
    rag_modele = sous_rag.add_parser("modele", help="Modèle d'embedding local")
    rag_modele.add_argument("action", choices=["telecharger", "etat"])
    rag_modele.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    rag_modele.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    rag_indexer = sous_rag.add_parser("indexer", help="Indexer un dossier ou un dépôt Git")
    origine = rag_indexer.add_mutually_exclusive_group(required=True)
    origine.add_argument("--dossier", type=Path, help="Dossier local à indexer")
    origine.add_argument("--depot", help="URL ou chemin d'un dépôt Git")
    origine.add_argument("--web", action="append", help="Page de départ d'un site (répétable)")
    origine.add_argument(
        "--email", help="Serveur IMAP lu en lecture seule (imaps://hote[:port]), EF-RAG-02"
    )
    rag_indexer.add_argument("--utilisateur", help="E-mail : identifiant IMAP")
    rag_indexer.add_argument(
        "--secret", help="E-mail : nom du secret du mot de passe dans le coffre"
    )
    rag_indexer.add_argument(
        "--boite", action="append", help="E-mail : boîte à lire (répétable, défaut INBOX)"
    )
    rag_indexer.add_argument("--jours", type=int, default=365, help="E-mail : fenêtre en jours")
    rag_indexer.add_argument("--profondeur", type=int, default=2, help="Profondeur des liens")
    rag_indexer.add_argument("--pages-max", type=int, default=200, help="Pages au plus")
    rag_indexer.add_argument("--branche", help="Branche du dépôt (sinon celle par défaut)")
    rag_indexer.add_argument("--nom", help="Nom de la source (sinon le nom du dossier)")
    rag_chercher = sous_rag.add_parser("chercher", help="Chercher dans les sources indexées")
    rag_chercher.add_argument("requete")
    rag_chercher.add_argument("-k", type=int, default=5, help="Nombre de résultats")
    rag_chercher.add_argument("--source", help="Limiter à une source")
    rag_chercher.add_argument(
        "--contexte", action="store_true", help="Afficher le contexte balisé pour un modèle"
    )
    rag_evaluer = sous_rag.add_parser("evaluer", help="Mesurer le rappel@k (questions YAML)")
    rag_evaluer.add_argument("questions", type=Path)
    rag_reconstruire = sous_rag.add_parser(
        "reconstruire",
        help="Revectoriser la mémoire et réindexer les sources déclarées (après migration)",
    )
    rag_reconstruire.add_argument("--tous", action="store_true", help="Tous les agents")
    rag_retirer = sous_rag.add_parser(
        "retirer", help="Retirer une source : toutes ses portions et sa déclaration (EF-RAG-10)"
    )
    rag_retirer.add_argument("nom", help="Nom de la source")
    rag_sources = sous_rag.add_parser("sources", help="Sources déclarées et indexées")
    for commande in (rag_indexer, rag_chercher, rag_evaluer, rag_reconstruire, rag_retirer,
                     rag_sources):  # fmt: skip
        commande.add_argument("--agent", default="principal", help="Agent propriétaire")
        commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
        commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    ajouter_commandes(sous)
    ajouter_commandes_competences(sous)
    compaction = sous.add_parser("compaction", help="Compaction du contexte (lot 2)")
    sous_compaction = compaction.add_subparsers(dest="action", required=True)
    c_evaluer = sous_compaction.add_parser(
        "evaluer", help="Mesurer la perte d'information après compaction (scénarios YAML)"
    )
    c_evaluer.add_argument("scenarios", type=Path)
    c_evaluer.add_argument(
        "--sans-modele", action="store_true",
        help="Micro-compaction et troncature seulement, sans mesure d'exactitude",
    )  # fmt: skip
    c_evaluer.add_argument(
        "--niveau", default=Niveau.STANDARD.value,
        help="Niveau de roles.yaml du modèle qui répond aux questions",
    )  # fmt: skip
    c_evaluer.add_argument("--json", action="store_true", help="Rapport complet en JSON")
    c_evaluer.add_argument("--modeles", type=Path, default=Path("config/modeles.yaml"))
    c_evaluer.add_argument("--roles", type=Path, default=Path("config/roles.yaml"))
    c_evaluer.add_argument("--env", type=Path, default=Path(".env"))
    taches = sous.add_parser("taches", help="Jeu de tâches de référence (EF-QUA-06)")
    sous_taches = taches.add_subparsers(dest="action", required=True)
    t_evaluer = sous_taches.add_parser(
        "evaluer", help="Rejouer le jeu : qualité, coût et latence, comparés à une référence"
    )
    t_evaluer.add_argument("jeu", type=Path, help="Jeu YAML (evals/taches/taches-estran.yaml)")
    t_evaluer.add_argument(
        "--reel", action="store_true",
        help="Modèles configurés, avec les clés du coffre (sinon modèles simulés, gratuit)",
    )  # fmt: skip
    t_evaluer.add_argument(
        "--config",
        type=Path,
        default=Path("config"),
        help="Dossier de configuration (modèles, rôles, routage, politique)",
    )
    t_evaluer.add_argument(
        "--tache", action="append", default=[], help="Ne rejouer que cette tâche (répétable)"
    )
    t_evaluer.add_argument(
        "--reference", type=Path, help="Rapport JSON d'un passage précédent, à comparer"
    )
    t_evaluer.add_argument("--sortie", type=Path, help="Écrire le rapport JSON ici")
    t_evaluer.add_argument("--json", action="store_true", help="Rapport complet en JSON")
    t_evaluer.add_argument("--env", type=Path, default=Path(".env"))  # fmt: skip
    ajouter_analyseur_controle(sous)
    ajouter_analyseur_outils(sous)
    ajouter_analyseur_planification(sous)
    ajouter_analyseur_proactif(sous)
    ajouter_analyseurs_multi_agents(sous)
    ajouter_analyseur_alertes(sous)
    ajouter_analyseur_epopees(sous)
    ajouter_analyseur_journaux(sous)
    ajouter_analyseur_bureau(sous)
    ajouter_analyseurs_migration(sous)
    return p


def _sous_commandes() -> set[str]:
    """Sous-commandes de premier niveau déclarées dans l'analyseur."""
    for action in _analyseur()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def _demarrage(args: argparse.Namespace) -> int:
    plateforme = PlateformeLocale(mode_demarrage=args.mode)
    try:
        if args.action == "etat":
            installe = plateforme.demarrage_auto_installe()
            print("Démarrage automatique : " + ("installé" if installe else "non installé"))
            return 0 if installe else 3
        if args.action == "installer":
            commande = [a for a in args.commande_service if a != "--"]
            if not commande:
                if SOUS_COMMANDE_SERVICE not in _sous_commandes() and not args.simuler:
                    print(
                        f"La commande « estran {SOUS_COMMANDE_SERVICE} » n'existe pas encore "
                        "(étape 1.6 du plan). Préciser la commande à lancer après « -- ».",
                        file=sys.stderr,
                    )
                    return 2
                commande = commande_par_defaut(plateforme.nom)
            plan = plateforme.plan_installation_demarrage(commande)
        else:
            plan = plateforme.plan_retrait_demarrage()
        if args.simuler:
            print("Simulation : rien n'est modifié.\n")
            print(plan.decrire())
            return 0
        for ligne in appliquer(plan):
            print(ligne)
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1
    fait = "installé" if args.action == "installer" else "retiré"
    print(f"Démarrage automatique {fait} ({plan.methode}).")
    for remarque in plan.remarques:
        print(f"À savoir : {remarque}")
    return 0


def _commande_superviseur(args: argparse.Namespace) -> int:
    if args.commande in ("agent", "sous-agent"):
        return executer_processus(args)
    from estran.modules.superviseur import (
        FichiersConfig,
        Lancement,
        executer_superviseur,
        lire_etat,
    )

    try:
        config = charger_config(args.fichier, fichier_env=args.env)
        racine = args.racine or resoudre_racine(config, PlateformeLocale())
        dossier = DossierDonnees(racine)
        installer_coffre(dossier.racine)
        fichiers = FichiersConfig(
            args.fichier, args.modeles, args.roles, args.politique, args.budgets,
            args.routage, args.agents,
            getattr(args, "planification", Path("config/planification.yaml")),
            outils=args.outils, proactif=args.proactif,
            alertes=getattr(args, "alertes", Path("config/alertes.yaml")),
        )  # fmt: skip
        if args.etat:
            en_marche, etat = lire_etat(dossier)
            print("Superviseur : " + ("en marche" if en_marche else "arrêté"))
            if etat is not None:
                print(json.dumps(etat, indent=2, ensure_ascii=False))
            return 0 if en_marche else 3
        fichier_env = args.env if args.env.is_file() else None
        return executer_superviseur(Lancement(dossier, config, fichiers, fichier_env))
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1


def _commande_interface(args: argparse.Namespace) -> int:
    import webbrowser

    from estran.api import (
        NOM_ADRESSE,
        ContexteApi,
        ServeurApi,
        creer_application,
        ouvrir_socket,
    )
    from estran.api.authentification import (
        LONGUEUR_MIN,
        MotDePasseFaible,
        definir_mot_de_passe,
        gardien_pour,
    )

    if getattr(args, "mot_de_passe", False):
        import getpass

        try:
            config = charger_config(args.fichier)
            racine = args.racine or resoudre_racine(config, PlateformeLocale())
        except ErreurConfiguration as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"Nouveau mot de passe de l'interface ({LONGUEUR_MIN} caractères au moins).")
        mot = getpass.getpass("Mot de passe : ")
        if mot != getpass.getpass("Confirmation : "):
            print("Les deux saisies diffèrent.", file=sys.stderr)
            return 1
        try:
            definir_mot_de_passe(racine, mot)
        except MotDePasseFaible as exc:
            print(f"Mot de passe trop faible : {exc}", file=sys.stderr)
            return 1
        print("Mot de passe enregistré ; les sessions ouvertes sont fermées.")
        return 0

    from estran.api.acces_distant import AccesDistant, hotes_de_la_machine
    from estran.api.telephone import preparer_telephone
    from estran.modules.assistant.machine import adresses_reseau
    from estran.modules.assistant.service import Assistant
    from estran.modules.superviseur.gestion import GestionAgents

    mode_assistant = args.commande == "assistant"
    reseau = mode_assistant and args.reseau
    try:
        config = charger_config(args.fichier)
        dossier = DossierDonnees(args.racine or resoudre_racine(config, PlateformeLocale()))
        initialiser(dossier, [])
        installer_coffre(dossier.racine)
    except (ErreurConfiguration, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    dossier_config = args.fichier.parent

    def points() -> PointsSauvegarde:
        return PointsSauvegarde(dossier, dossier.depot_etat(config), dossier_config=dossier_config)

    assistant = Assistant(
        dossier.racine,
        dossier_config,
        gestion=lambda: GestionAgents(dossier, dossier_config / "agents.yaml"),
        points=points,
    )
    if mode_assistant:
        if args.reprendre:
            assistant.reprendre()
        elif assistant.termine:
            print("L'assistant de premier lancement est déjà terminé ; « --reprendre » le rouvre.")
            return 0
    distant = None
    try:
        hote = args.hote or ("0.0.0.0" if reseau else config.api.hote)
        sock = ouvrir_socket(hote, args.port or config.api.port, reseau=reseau)
        if reseau:
            distant = AccesDistant(
                hotes_de_la_machine(adresses_reseau()), annoncer=lambda t: print(t, flush=True)
            )
    except (ErreurConfiguration, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    fichier_interface = args.interface or dossier_config / "interface.yaml"
    contexte = ContexteApi(
        dossier,
        fichier_interface,
        points=points,
        dossier_config=dossier_config,
        acces=gardien_pour(config.api, dossier.racine),
        depot_etat=config.depot_etat,
        assistant=assistant,
        distant=distant,
        # Pas d'accès par Tailscale pendant l'assistant ouvert au réseau local (ADR 0097).
        telephone=None
        if reseau
        else preparer_telephone(
            dossier.racine, config.api.telephone_comptes, sock.getsockname()[1]
        ),
    )
    serveur = ServeurApi(
        creer_application(contexte),
        sock,
        fichier_adresse=dossier.racine / NOM_ADRESSE,
        jeton_bureau=contexte.jeton_bureau,
    )
    contexte.apres_assistant = serveur.arreter if reseau else None
    if reseau:
        port = sock.getsockname()[1]
        print("Assistant de premier lancement ouvert au réseau local. Depuis un autre appareil :")
        for adresse in adresses_reseau():
            print(f"  http://{f'[{adresse}]' if ':' in adresse else adresse}:{port}/")
        print("Le code ci-dessus est demandé à l'ouverture. Sans HTTPS : réseau de confiance "
              "seulement. Le serveur s'arrête à la fin de l'assistant (Ctrl+C pour arrêter).",
              flush=True)  # fmt: skip
    else:
        print(f"Interface Estran : {serveur.url}  (Ctrl+C pour arrêter)")
        if not assistant.termine:
            print("Premier lancement : l'assistant de configuration s'ouvre à cette adresse.")
    if args.ouvrir:
        webbrowser.open(serveur.url)
    from estran.modules.telemetrie.journal import configurer_journalisation

    journalisation = configurer_journalisation(
        dossier.racine, config.journal, "assistant" if mode_assistant else "interface"
    )
    try:
        asyncio.run(serveur.servir())
    except KeyboardInterrupt:
        pass
    finally:
        contexte.fermer()
        journalisation.fermer()
    return 0


def _dossier_donnees(args: argparse.Namespace) -> DossierDonnees:
    if args.racine is not None:
        return DossierDonnees(args.racine)
    config = charger_config(args.fichier)
    return DossierDonnees(resoudre_racine(config, PlateformeLocale()))


def _service_points(args: argparse.Namespace) -> PointsSauvegarde:
    config = charger_config(args.fichier)
    if args.racine is not None:
        dossier = DossierDonnees(args.racine)
    else:
        dossier = DossierDonnees(resoudre_racine(config, PlateformeLocale()))
    return PointsSauvegarde(dossier, dossier.depot_etat(config), dossier_config=args.fichier.parent)


def _confirmer(question: str) -> bool:
    try:
        return input(f"{question} [o/N] ").strip().lower() in {"o", "oui", "y", "yes"}
    except EOFError:
        return False


def _commande_sauvegarde(args: argparse.Namespace) -> int:
    try:
        points = _service_points(args)
        if args.action == "creer":
            r = points.creer(args.nom, complet=args.complet)
            print(f"Point « {r.nom} » créé : {r.etiquette} ({r.commit[:12]})")
            print(r.resume)
            print(
                f"Pause des agents : {r.duree_pause_ms:.0f} ms ; total : "
                f"{r.duree_totale_ms:.0f} ms ; export {'complet' if r.complet else 'incrémental'}."
            )
            if r.objets_manquants:
                print(
                    f"Attention : {len(r.objets_manquants)} objet(s) introuvable(s) "
                    "dans le magasin, non sauvegardé(s)."
                )
        elif args.action == "lister":
            liste = points.lister()
            if not liste:
                print("Aucun point de sauvegarde.")
            for p in liste:
                origine = f"\t{p.agent}" + (f"/{p.carte}" if p.carte else "") if p.agent else ""
                print(
                    f"{p.cree_le:%Y-%m-%d %H:%M:%S}\t{p.type}\t{p.etiquette or '(inachevé)'}"
                    f"{origine}\t{p.resume}"
                )
        elif args.action == "comparer":
            changements = points.comparer(args.avant, args.apres)
            if not changements:
                print("Aucune différence de données entre ces deux points.")
            for c in changements:
                print(f"{c.type}\t{c.chemin}")
        elif args.action == "restaurer":
            return _restaurer(points, args)
        else:
            infos = verrous(points.chemin_depot)
            if not infos:
                print("Aucun verrou d'instance.")
            for info in infos:
                etat = "périmé" if info.perime() else "actif"
                ici = " (cette machine)" if info.machine_id == points.machine.id else ""
                print(
                    f"{info.agent}\t{info.machine_nom}{ici}\t{etat}\t"
                    f"échéance {info.echeance:%Y-%m-%d %H:%M} UTC"
                )
    except (
        ErreurConfiguration,
        ErreurDepot,
        ErreurRestauration,
        SecretsDetectes,
        PointEnCours,
        DonneesAbsentes,
    ) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _commande_rag(args: argparse.Namespace) -> int:
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        dossier_modele,
        modele_present,
        telecharger_modele,
    )

    if args.objet == "reconstruire":
        return _commande_rag_reconstruire(args)
    if args.objet in {"indexer", "chercher", "evaluer", "retirer", "sources"}:
        return _commande_rag_index(args)
    try:
        dossier = dossier_modele(_dossier_donnees(args).racine, E5_SMALL_INT8)
        if args.action == "etat":
            present = modele_present(E5_SMALL_INT8, dossier)
            print(f"{E5_SMALL_INT8.identifiant}\t{'présent' if present else 'absent'}\t{dossier}")
            return 0 if present else 1
        dernier = [-1]

        def progression(fichier: str, recu: int, total: int) -> None:
            pourcent = recu * 100 // max(total, 1)
            if pourcent // 10 != dernier[0]:
                dernier[0] = pourcent // 10
                print(f"{fichier} : {pourcent} %", flush=True)

        telecharger_modele(E5_SMALL_INT8, dossier, progression=progression)
    except (ErreurConfiguration, ErreurPermanente, ErreurTemporaire) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Modèle {E5_SMALL_INT8.identifiant} prêt et vérifié dans {dossier}")
    return 0


def _inscrire_source(args: argparse.Namespace, nom: str) -> None:
    """Retient la source dans config/sources.yaml pour la reconstruire après migration."""
    from estran.modules.rag.sources import Source, inscrire

    if args.web:
        source = Source(
            agent=args.agent, nom=nom, type="web", cible=list(args.web),
            profondeur=args.profondeur, pages_max=args.pages_max,
        )  # fmt: skip
    elif args.email:
        source = Source(
            agent=args.agent, nom=nom, type="email", cible=args.email,
            utilisateur=args.utilisateur, secret=args.secret, boites=args.boite,
            jours=args.jours,
        )  # fmt: skip
    elif args.dossier is not None:
        source = Source(
            agent=args.agent, nom=nom, type="dossier", cible=str(args.dossier.resolve())
        )
    else:
        source = Source(
            agent=args.agent, nom=nom, type="depot", cible=args.depot, branche=args.branche
        )
    try:
        inscrire(args.fichier.parent, source)
    except OSError as exc:  # configuration en lecture seule : l'index reste utilisable
        print(f"Source non inscrite dans sources.yaml : {exc}", file=sys.stderr)


def _commande_rag_reconstruire(args: argparse.Namespace) -> int:
    from estran.modules.rag.sources import reconstruire

    try:
        donnees = _dossier_donnees(args)
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1
    bilan = asyncio.run(
        reconstruire(
            donnees.racine,
            args.fichier.parent,
            donnees.agents_existants(),
            agent=None if args.tous else args.agent,
            signaler=lambda texte: print(texte, flush=True),
        )
    )
    for agent, nombre in bilan.souvenirs.items():
        print(f"{agent} : {nombre} souvenir(s) revectorisé(s)")
    for cle, texte in bilan.sources.items():
        print(f"{cle} : {texte}")
    for erreur in bilan.erreurs:
        print(f"Erreur : {erreur}", file=sys.stderr)
    return 1 if bilan.erreurs else 0


def _commande_rag_index(args: argparse.Namespace) -> int:
    from estran.modules.rag.connecteurs import ConnecteurDepotGit, ConnecteurDossier
    from estran.modules.rag.embedding import EmbedderONNX, dossier_modele
    from estran.modules.rag.file_embedding import FileEmbedding
    from estran.modules.rag.pipeline import MoteurRag
    from estran.modules.rag.web import ConnecteurWeb

    try:
        donnees = _dossier_donnees(args)
        dossier_agent = donnees.dossier_agent(args.agent)
        onnx = EmbedderONNX(dossier_modele(donnees.racine))
        onnx.charger()
        # File partagée : un seul agent de la machine vectorise des documents à la fois.
        embedder = FileEmbedding.pour_racine(onnx, donnees.racine)
        moteur = MoteurRag(dossier_agent / "rag.db", embedder)
        if args.objet == "retirer":
            from estran.modules.rag.sources import retirer

            nombre = asyncio.run(moteur.retirer_source(args.nom))
            declaree = retirer(args.fichier.parent, args.agent, args.nom)
            print(
                f"Source « {args.nom} » retirée : {nombre} portions supprimées"
                + ("" if declaree else " (elle n'était pas déclarée dans sources.yaml)")
                + "."
            )
            return 0
        if args.objet == "sources":
            from estran.modules.rag.sources import charger

            indexees = moteur.sources()
            for source in charger(args.fichier.parent).sources:
                if source.agent != args.agent:
                    continue
                stats = indexees.pop(source.nom, {})
                print(
                    f"{source.nom:20} {source.type:8} toutes les {source.intervalle} min ; "
                    f"{stats.get('portions', 0)} portions ; "
                    f"dernier passage {stats.get('passage') or 'jamais'}"
                )
            for nom, stats in indexees.items():
                print(f"{nom:20} (non déclarée) {stats['portions']} portions")
            return 0
        if args.objet == "indexer":
            connecteur: Any
            if args.email:
                from estran.modules.rag.sources import Source, connecteur_pour

                if not (args.utilisateur and args.secret):
                    print("--email demande --utilisateur et --secret.", file=sys.stderr)
                    return 2
                nom = args.nom or f"email-{args.utilisateur}"
                connecteur = connecteur_pour(
                    Source(
                        agent=args.agent,
                        nom=nom,
                        type="email",
                        cible=args.email,
                        utilisateur=args.utilisateur,
                        secret=args.secret,
                        boites=args.boite,
                        jours=args.jours,
                    ),
                    dossier_agent,
                )
            elif args.web:
                connecteur = ConnecteurWeb(
                    args.web, profondeur_max=args.profondeur, pages_max=args.pages_max
                )
                nom = args.nom or next(iter(connecteur.domaines))
            elif args.dossier is not None:
                connecteur = ConnecteurDossier(args.dossier)
                nom = args.nom or args.dossier.resolve().name
            else:
                nom = args.nom or Path(args.depot.rstrip("/")).stem
                copie = dossier_agent / "sources" / nom
                connecteur = ConnecteurDepotGit(args.depot, copie, args.branche)
            bilan = asyncio.run(moteur.indexer(nom, connecteur))
            _inscrire_source(args, nom)
            print(
                f"Source « {nom} » : {bilan.documents} documents changés, "
                f"{bilan.portions_nouvelles} portions indexées, "
                f"{bilan.portions_inchangees} inchangées, "
                f"{bilan.portions_supprimees} supprimées, {bilan.doublons} doublons."
            )
            for chemin in bilan.ignores:
                print(f"Ignoré (illisible ou binaire) : {chemin}")
            return 0
        if args.objet == "evaluer":
            from estran.modules.rag.evaluation import charger_jeu, evaluer

            jeu = charger_jeu(args.questions)
            rapport = asyncio.run(evaluer(moteur, jeu.questions, jeu.k))
            for q in rapport.questions:
                manque = f" ; manquants : {', '.join(q.manquants)}" if q.manquants else ""
                print(f"{q.rappel:.2f}  {q.question}{manque}")
            print(
                f"Rappel@{rapport.k} : {rapport.rappel:.3f} sur {len(rapport.questions)} questions"
            )
            return 0
        if args.contexte:
            print(asyncio.run(moteur.contexte(args.requete, k=args.k)))
            return 0
        resultats = asyncio.run(moteur.rechercher(args.requete, args.k, source=args.source))
        for rang, r in enumerate(resultats, start=1):
            emplacement = " > ".join(r.portion.titres)
            print(f"{rang}. {r.portion.source}/{r.portion.chemin}  {emplacement}")
            print(f"   score {r.score:.4f} ; niveaux : {', '.join(r.niveaux)}")
            extrait = " ".join(r.portion.texte.split())[:200]
            print(f"   {extrait}")
        if not resultats:
            print("Aucun résultat.")
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _restaurer(points: PointsSauvegarde, args: argparse.Namespace) -> int:
    restauration = Restauration(points)
    apercu = restauration.apercu(args.point, args.agent)
    print(
        f"Point {apercu.commit[:12]} du {apercu.cree_le} (machine {apercu.machine}), "
        f"agents : {', '.join(apercu.agents) or 'aucun'}."
    )
    if apercu.actions_faites_depuis:
        print(
            "Ces actions externes ont été faites depuis ce point ; la restauration ne les "
            "annule pas :"
        )
        for a in apercu.actions_faites_depuis:
            print(f"  - {a.agent} : {a.outil} ({a.id})")
    if apercu.actions_a_verifier:
        print(
            "Ces actions étaient en cours ou d'issue inconnue dans ce point ; elles seront "
            "présentées avant reprise :"
        )
        for a in apercu.actions_a_verifier:
            print(f"  - {a.agent} : {a.outil} ({a.statut}, {a.id})")
    if not args.oui and not _confirmer("Restaurer ce point ? L'état actuel sera sauvegardé."):
        print("Restauration annulée.")
        return 1
    rapport = restauration.restaurer(args.point, agents=args.agent, avec_config=args.avec_config)
    for controle in rapport.controles:
        print(f"✓ {controle}")
    if rapport.point_avant is not None:
        print(f"État précédent sauvegardé : {rapport.point_avant.etiquette}")
    print(f"Anciennes bases mises de côté dans {rapport.anciennes_donnees}")
    print(f"Restauration terminée ({rapport.objets_restaures} objet(s) remis au magasin).")
    if rapport.actions_a_verifier:
        print(f"{len(rapport.actions_a_verifier)} action(s) à vérifier avant reprise.")
    print("Les index RAG seront reconstruits au prochain démarrage.")
    return 0


def _afficher_etats(liste: list[EtatMigration]) -> None:
    for e in liste:
        statut = "à jour" if e.a_jour else "en retard"
        print(f"{e.base.value}\t{e.actuelle or '-'}\t{statut}\t{e.chemin}")


def _commande_theme(args: argparse.Namespace) -> int:
    if args.action == "schema":
        print(json.dumps(schema_interface(), indent=2, ensure_ascii=False))
        return 0
    try:
        chemin = Path(args.theme) if args.action == "verifier" else None
        extra = [chemin.parent] if chemin is not None and chemin.is_dir() else []
        catalogue = Catalogue(extra)
        if args.action == "lister":
            for t in catalogue.themes():
                genre = "pop culture" if t.manifeste.pop_culture else "base"
                print(f"{t.id}\t{t.manifeste.mode}\t{genre}\t{t.manifeste.nom}")
            return 0
        if args.action == "verifier":
            identifiant = charger_theme(chemin).id if extra and chemin else args.theme
            theme = catalogue.theme(identifiant)
            corriges, rapport = corriger(theme.jetons, theme.manifeste.decorations)
            print(f"Thème {identifiant} : {rapport.texte()}")
            if args.corriger and not rapport.conforme:
                apres = verifier(corriges, theme.manifeste.decorations)
                print(f"Après correction automatique : {apres.texte()}")
            return 0 if rapport.conforme else 1
        if args.action == "compiler":
            config = charger_config_interface(args.config)
            css = compiler_css(catalogue, config)
            if args.sortie:
                args.sortie.write_text(css, encoding="utf-8", newline="\n")
                print(f"Feuille écrite : {args.sortie}")
            else:
                print(css, end="")
            return 0
        if args.action == "apercu":
            args.sortie.write_text(generer_apercu(catalogue), encoding="utf-8", newline="\n")
            print(f"Galerie écrite : {args.sortie}")
            return 0
    except (ErreurTheme, ErreurConfiguration) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 2


def _commande_modeles(args: argparse.Namespace) -> int:
    if args.action == "schema":
        contenu = schema_registre() if args.fichier == "modeles" else schema_roles()
        print(json.dumps(contenu, indent=2, ensure_ascii=False))
        return 0
    try:
        config = charger_config_modeles(args.modeles, args.roles)
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.action == "verifier":
        print(f"Registre valide : {len(config.registre.modeles)} modèles ({args.modeles}).")
        print(f"Affectations valides : {args.roles}.")
        return 0
    if args.action == "lister":
        _lister_modeles(config)
        return 0
    return _tester_modele(config, args.nom, args.env)


def _evaluer_compaction(args: argparse.Namespace) -> int:
    """``estran compaction evaluer`` : perte après compaction (étape 2.7, ADR 0031)."""
    import asyncio

    from estran.modules.evaluation import charger_scenarios, evaluer_perte

    try:
        jeu = charger_scenarios(args.scenarios)
    except (OSError, ValueError) as exc:
        print(f"Scénarios illisibles : {exc}", file=sys.stderr)
        return 1
    niveau = str(args.niveau)
    appel = None
    if not args.sans_modele:
        from estran.core.appel_modeles import AppelModeles
        from estran.modules.modeles import FournisseurLiteLLM

        if args.env.is_file():
            load_dotenv(args.env, override=False)
        try:
            appel = AppelModeles(charger_config_modeles(args.modeles, args.roles),
                                 FournisseurLiteLLM)  # fmt: skip
        except ErreurConfiguration as exc:
            print(exc, file=sys.stderr)
            return 1
    rapport = asyncio.run(
        evaluer_perte(jeu, compacteur_modele=appel, repondeur=appel, niveau=niveau)
    )
    if args.json:
        print(json.dumps(rapport.vers_dict(), indent=2, ensure_ascii=False, default=str))
    else:
        for s in rapport.scenarios:
            ligne = (
                f"{s.nom}\t{s.tokens_avant} → {s.tokens_apres} tokens\t"
                f"rétention {s.retention_contexte:.0%}\trappel {s.retention_rappel:.0%}"
            )
            if s.exactitude_avant is not None and s.exactitude_apres is not None:
                ligne += f"\texactitude {s.exactitude_avant:.0%} → {s.exactitude_apres:.0%}"
            print(ligne)
        print(
            f"Réduction {rapport.reduction:.0%}, rétention dans le contexte "
            f"{rapport.retention_contexte:.0%} (min {rapport.retention_min:.0%}), "
            f"retrouvable par rappel {rapport.retention_rappel:.0%}"
        )
        if rapport.perte is not None:
            print(f"Perte d'exactitude {rapport.perte:.0%} (max {rapport.perte_max:.0%})")
        print("Réussi." if rapport.reussi else "Échec : perte au-delà des seuils.")
    return 0 if rapport.reussi else 1


def _evaluer_taches(args: argparse.Namespace) -> int:
    """``estran taches evaluer`` : jeu de tâches de référence (EF-QUA-06, ADR 0051)."""
    import asyncio

    from pydantic import ValidationError

    from estran.modules.evaluation.taches import (
        RapportTaches,
        charger_jeu_taches,
        comparer,
        evaluer_taches,
    )

    try:
        jeu = charger_jeu_taches(args.jeu)
        reference = (
            RapportTaches.depuis_dict(json.loads(args.reference.read_text(encoding="utf-8")))
            if args.reference else None
        )  # fmt: skip
    except (OSError, ValueError, ValidationError, KeyError, TypeError) as exc:
        print(f"Jeu ou référence illisible : {exc}", file=sys.stderr)
        return 1
    inconnues = set(args.tache) - {t.nom for t in jeu.taches}
    if inconnues:
        print(f"Tâches inconnues : {', '.join(sorted(inconnues))}", file=sys.stderr)
        return 1
    if args.reel and args.env.is_file():
        load_dotenv(args.env, override=False)
    try:
        rapport = asyncio.run(
            evaluer_taches(jeu, args.config, reel=args.reel, seulement=args.tache)
        )
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.sortie:
        args.sortie.parent.mkdir(parents=True, exist_ok=True)
        args.sortie.write_text(
            json.dumps(rapport.vers_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    regressions = []
    if args.json:
        print(json.dumps(rapport.vers_dict(), indent=2, ensure_ascii=False))
    else:
        for t in rapport.taches:
            etat = "réussie" if t.reussie else f"ÉCHEC ({t.etat or 'erreur'})"
            print(f"{t.nom}\t{etat}\tqualité {t.qualite:.0%}\t{t.cout:.4f} $\t"
                  f"{t.duree_s:.1f} s\t{t.niveau or '-'}")  # fmt: skip
            for v in t.verifications:
                if not v["ok"]:
                    print(f"    ✗ {v['description']} : {v['detail']}")
            if t.erreur:
                print(f"    {t.erreur}")
        print(
            f"Mode {rapport.mode} : réussite {rapport.reussite:.0%}, qualité "
            f"{rapport.qualite:.0%}, coût {rapport.cout:.4f} $, latence médiane "
            f"{rapport.latence_mediane_s:.1f} s"
        )
    if reference is not None:
        if args.tache:
            reference.taches = [t for t in reference.taches if t.nom in args.tache]
        changements, ecarts = comparer(reference, rapport, jeu.tolerances)
        regressions = [e for e in ecarts if e.regression]
        print("Changé depuis la référence : " + (", ".join(changements) or "rien"),
              file=sys.stderr if args.json else sys.stdout)  # fmt: skip
        for e in regressions:
            print(f"Régression {e.tache} : {e.mesure} {e.avant:g} → {e.apres:g}",
                  file=sys.stderr if args.json else sys.stdout)  # fmt: skip
    return 0 if rapport.reussite == 1.0 and not regressions else 1


def _lister_modeles(config: ConfigModeles) -> None:
    for m in config.registre.modeles:
        capacites = ", ".join(sorted(c.value for c in m.capacites)) or "aucune"
        repli = f", repli {m.repli}" if m.repli else ""
        print(
            f"{m.nom}\t{m.fournisseur.value}/{m.identifiant}\tfenêtre {m.fenetre}"
            f"\tprix {m.prix.entree:g}/{m.prix.sortie:g} $ par Mtok\t{capacites}{repli}"
        )
    print()
    affectations: dict[str, Any] = config.roles.model_dump(mode="json")
    print(json.dumps(affectations, indent=2, ensure_ascii=False))


def _tester_modele(config: ConfigModeles, nom: str, fichier_env: Path) -> int:
    from estran.modules.modeles import FournisseurLiteLLM, tester_modele

    if fichier_env.is_file():
        load_dotenv(fichier_env, override=False)
    try:
        entree = config.registre.obtenir(nom)
    except ErreurConfiguration as exc:
        print(f"{exc} Modèles connus : {', '.join(config.registre.noms())}.", file=sys.stderr)
        return 1
    print(f"Test de « {nom} » ({entree.fournisseur.value}, {entree.identifiant})…")
    rapport = asyncio.run(tester_modele(entree, FournisseurLiteLLM(entree)))
    symboles = {"ok": "[OK]", "echec": "[ÉCHEC]", "non_verifie": "[NON VÉRIFIÉ]"}
    for etape in rapport.etapes:
        duree = f" en {etape.duree_ms} ms" if etape.duree_ms is not None else ""
        print(f"{symboles[etape.statut]} {etape.nom}{duree} : {etape.detail}")
    print("Modèle utilisable." if rapport.reussi else "Modèle inutilisable en l'état.")
    return 0 if rapport.reussi else 1


def main(argv: list[str] | None = None) -> int:
    _forcer_utf8()
    from estran.certificats import utiliser_magasin_systeme

    utiliser_magasin_systeme()
    args = _analyseur().parse_args(argv)

    if args.commande == "config" and args.action == "verifier":
        try:
            config = charger_config(args.fichier, fichier_env=args.env)
        except ErreurConfiguration as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"Configuration valide : {args.fichier}")
        print(json.dumps(config.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    if args.commande == "config" and args.action == "schema":
        print(json.dumps(schema_json(), indent=2, ensure_ascii=False))
        return 0
    if args.commande == "plateforme":
        plateforme = PlateformeLocale()
        infos = plateforme.detecter_materiel() | {
            "dossier_donnees": str(plateforme.dossier_donnees())
        }
        print(json.dumps(infos, indent=2, ensure_ascii=False))
        return 0
    if args.commande == "theme":
        return _commande_theme(args)
    if args.commande == "donnees" and args.action == "emplacement":
        return commande_emplacement(args)
    if args.commande == "donnees":
        try:
            dossier = _dossier_donnees(args)
            if args.action == "initialiser":
                # Avant de migrer une base existante : point de sauvegarde Git (EF-SAV-02),
                # copie à chaud en repli.
                config = charger_config(args.fichier)
                points = PointsSauvegarde(
                    dossier, dossier.depot_etat(config), dossier_config=args.fichier.parent
                )
                repli = sauvegarde_avant_migration(dossier.sauvegardes_avant_migration)
                crochet = points.crochet_avant_migration(repli)
                _afficher_etats(initialiser(dossier, args.agent, avant=crochet))
                print(f"Données prêtes dans {dossier.racine}")
            else:
                _afficher_etats(etats(dossier))
        except ErreurConfiguration as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.commande == "modeles":
        return _commande_modeles(args)
    if args.commande == "sauvegarde":
        return _commande_sauvegarde(args)
    if args.commande == "rag":
        return _commande_rag(args)
    if args.commande in ("memoire", "bible"):
        return executer_memoire(args, _dossier_donnees)
    if args.commande == "compaction":
        return _evaluer_compaction(args)
    if args.commande == "taches":
        return _evaluer_taches(args)
    if args.commande == "competences":
        return executer_competences(args, _dossier_donnees)
    if args.commande == "controle":
        from estran.cli_controle import commande_controle

        return commande_controle(args)
    if args.commande == "outils":
        from estran.cli_outils import commande_outils

        return commande_outils(args)
    if args.commande == "planification":
        from estran.cli_planification import commande_planification

        return commande_planification(args)
    if args.commande == "proactif":
        from estran.cli_proactif import commande_proactif

        return commande_proactif(args)
    if args.commande == "bureau":
        from estran.cli_bureau import commande_bureau

        return commande_bureau(args)
    if args.commande in ("depot", "migration"):
        from estran.cli_migration import commande_depot, commande_migration

        return commande_depot(args) if args.commande == "depot" else commande_migration(args)
    if args.commande == "telephone":
        from estran.cli_telephone import commande_telephone

        return commande_telephone(args)
    if args.commande == "journaux":
        from estran.cli_journaux import commande_journaux

        return commande_journaux(args)
    if args.commande == "alertes":
        from estran.cli_alertes import commande_alertes

        return commande_alertes(args)
    if args.commande == "epopees":
        from estran.cli_epopees import commande_epopees

        return commande_epopees(args)
    if args.commande in ("agents", "forum"):
        from estran.cli_multi_agents import commande_agents, commande_forum

        return commande_agents(args) if args.commande == "agents" else commande_forum(args)
    if args.commande == "modules":
        for module in lister_modules():
            print(f"{module.nom}\t{module.cible}")
        return 0

    if args.commande == "demarrage":
        return _demarrage(args)
    if args.commande in {"interface", "assistant", SOUS_COMMANDE_SERVICE}:
        # Avant d'ouvrir la moindre base : déplacement des données demandé (ADR 0077).
        avant_lancement()
        if args.commande == SOUS_COMMANDE_SERVICE:
            return code_de_sortie(_commande_superviseur(args))
        return code_de_sortie(_commande_interface(args))
    if args.commande in ("agent", "sous-agent"):
        return _commande_superviseur(args)

    _analyseur().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

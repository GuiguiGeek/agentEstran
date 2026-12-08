"""Interface en ligne de commande : ``estran``.

Commandes du squelette :
  estran --version
  estran config verifier [--fichier estran.yaml]
  estran config schema
  estran plateforme
  estran modules
  estran demarrage installer|desinstaller|etat [--mode utilisateur|systeme] [--simuler]
  estran donnees initialiser [--racine DOSSIER] [--agent NOM]...
  estran donnees etat [--racine DOSSIER]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from estran import __version__
from estran.core.chargeur import lister_modules
from estran.core.config import charger_config, schema_json
from estran.interfaces.erreurs import ErreurConfiguration, ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme.demarrage import (
    appliquer,
    executable_windows_sans_console,
)
from estran.persistance import DossierDonnees, EtatMigration, etats, initialiser, resoudre_racine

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


def _dossier_donnees(args: argparse.Namespace) -> DossierDonnees:
    if args.racine is not None:
        return DossierDonnees(args.racine)
    config = charger_config(args.fichier)
    return DossierDonnees(resoudre_racine(config, PlateformeLocale()))


def _afficher_etats(liste: list[EtatMigration]) -> None:
    for e in liste:
        statut = "à jour" if e.a_jour else "en retard"
        print(f"{e.base.value}\t{e.actuelle or '-'}\t{statut}\t{e.chemin}")


def main(argv: list[str] | None = None) -> int:
    _forcer_utf8()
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
    if args.commande == "donnees":
        try:
            dossier = _dossier_donnees(args)
            if args.action == "initialiser":
                _afficher_etats(initialiser(dossier, args.agent))
                print(f"Données prêtes dans {dossier.racine}")
            else:
                _afficher_etats(etats(dossier))
        except ErreurConfiguration as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.commande == "modules":
        for module in lister_modules():
            print(f"{module.nom}\t{module.cible}")
        return 0

    if args.commande == "demarrage":
        return _demarrage(args)

    _analyseur().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

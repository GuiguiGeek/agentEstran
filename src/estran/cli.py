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
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, EtatMigration, etats, initialiser, resoudre_racine
from estran.themes.apercu import generer_apercu
from estran.themes.catalogue import Catalogue, ErreurTheme, charger_theme
from estran.themes.compilateur import compiler_css
from estran.themes.modele import charger_config_interface, schema_interface
from estran.themes.validateur import corriger, verifier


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


def _dossier_donnees(args: argparse.Namespace) -> DossierDonnees:
    if args.racine is not None:
        return DossierDonnees(args.racine)
    config = charger_config(args.fichier)
    return DossierDonnees(resoudre_racine(config, PlateformeLocale()))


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
    if args.commande == "theme":
        return _commande_theme(args)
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

    _analyseur().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

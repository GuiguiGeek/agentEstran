"""Interface en ligne de commande : ``estran``.

Commandes du squelette :
  estran --version
  estran config verifier [--fichier estran.yaml]
  estran config schema
  estran plateforme
  estran modules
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

    _analyseur().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

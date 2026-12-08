"""Interface en ligne de commande : ``estran``.

Commandes du squelette :
  estran --version
  estran config verifier [--fichier estran.yaml]
  estran config schema
  estran plateforme
  estran modules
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
    return p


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
    if args.commande == "modules":
        for module in lister_modules():
            print(f"{module.nom}\t{module.cible}")
        return 0

    _analyseur().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

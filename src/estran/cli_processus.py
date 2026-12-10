"""Entrée légère des processus ``estran agent`` et ``estran sous-agent`` (ADR 0052).

Le superviseur lance chaque agent par ``python -m estran agent <nom>``. Passer par la CLI
complète importerait toutes les commandes (sauvegardes, dulwich, Alembic, thèmes…) dans
chaque agent ; ``estran/__main__.py`` vient donc ici directement pour ces deux commandes,
avec les mêmes options.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

COMMANDES = ("agent", "sous-agent")


def ajouter_options(commande: argparse.ArgumentParser) -> None:
    """Options communes au superviseur, aux agents et aux sous-agents."""
    commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    commande.add_argument("--modeles", type=Path, default=Path("config/modeles.yaml"))
    commande.add_argument("--roles", type=Path, default=Path("config/roles.yaml"))
    commande.add_argument("--politique", type=Path, default=Path("config/politique.yaml"))
    commande.add_argument("--budgets", type=Path, default=Path("config/budgets.yaml"))
    commande.add_argument("--outils", type=Path, default=Path("config/outils.yaml"))
    commande.add_argument("--routage", type=Path, default=Path("config/routage.yaml"))
    commande.add_argument("--agents", type=Path, default=Path("config/agents.yaml"))
    commande.add_argument("--proactif", type=Path, default=Path("config/proactif.yaml"))
    commande.add_argument("--env", type=Path, default=Path(".env"))


def executer(args: argparse.Namespace) -> int:
    """Lance l'agent ou le sous-agent décrit par ``args`` ; rend le code de sortie."""
    from estran.core.config import charger_config
    from estran.interfaces.erreurs import ErreurConfiguration
    from estran.modules.coffre import installer_coffre
    from estran.modules.plateforme import PlateformeLocale
    from estran.modules.superviseur.agent import FichiersConfig
    from estran.persistance import DossierDonnees, resoudre_racine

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
        if args.commande == "agent":
            from estran.modules.superviseur.agent import executer_agent

            return executer_agent(args.nom, dossier, config, fichiers)
        from estran.modules.superviseur.sous_agent import executer_sous_agent

        return executer_sous_agent(args.nom, dossier, config, fichiers)
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1


def main(arguments: Sequence[str]) -> int:
    analyseur = argparse.ArgumentParser(prog="estran")
    sous = analyseur.add_subparsers(dest="commande", required=True)
    agent = sous.add_parser("agent")
    agent.add_argument("nom")
    sous_agent = sous.add_parser("sous-agent")
    sous_agent.add_argument("nom")
    for commande in (agent, sous_agent):
        ajouter_options(commande)
    return executer(analyseur.parse_args(arguments))

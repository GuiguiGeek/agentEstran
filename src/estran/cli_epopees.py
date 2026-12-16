"""Commande ``estran epopees`` : épopées du kanban d'un agent (issue #139, ADR 0093).

- ``lister [--projet P] [--json]`` : épopées, statut calculé et avancement ;
- ``creer <projet> <titre> [--description D] [--requiert ID]...`` ;
- ``dependance <epopee> <requise> [--retirer]`` ;
- ``rattacher <carte> <epopee | aucune>`` : range une carte dans une épopée.

Le statut d'une épopée n'est jamais saisi : il découle de ses cartes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from estran.core.config import charger_config
from estran.interfaces.erreurs import ErreurEstran
from estran.interfaces.types import Epopee, StatutEpopee
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["LIBELLES_STATUTS", "ajouter_analyseur", "commande_epopees"]

LIBELLES_STATUTS = {
    StatutEpopee.A_FAIRE: "à faire",
    StatutEpopee.EN_COURS: "en cours",
    StatutEpopee.BLOQUE: "bloquée",
    StatutEpopee.TERMINE: "terminée",
}


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("epopees", help="Épopées du kanban (statut calculé des cartes)")
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    p.add_argument("--env", type=Path, default=Path(".env"))
    p.add_argument("--agent", default="principal", help="Agent dont c'est le kanban")
    actions = p.add_subparsers(dest="action", required=True)
    lister = actions.add_parser("lister", help="Épopées, statut et avancement")
    lister.add_argument("--projet")
    lister.add_argument("--json", action="store_true", help="Sortie JSON")
    creer = actions.add_parser("creer", help="Nouvelle épopée")
    creer.add_argument("projet")
    creer.add_argument("titre")
    creer.add_argument("--description", default="")
    creer.add_argument("--requiert", action="append", default=[], help="Épopée requise")
    dep = actions.add_parser("dependance", help="L'épopée attend une autre épopée")
    dep.add_argument("epopee")
    dep.add_argument("requise")
    dep.add_argument("--retirer", action="store_true")
    rattacher = actions.add_parser("rattacher", help="Ranger une carte dans une épopée")
    rattacher.add_argument("carte")
    rattacher.add_argument("epopee", help="Identifiant, ou « aucune » pour détacher")


def barre(epopee: Epopee, largeur: int = 20) -> str:
    plein = round(largeur * epopee.avancement)
    return "█" * plein + "░" * (largeur - plein)


async def _executer(dossier: DossierDonnees, args: argparse.Namespace) -> int:
    from estran.modules.kanban import KanbanSQLite

    kanban = KanbanSQLite(dossier.agent_db(args.agent))
    try:
        if args.action == "lister":
            epopees = await kanban.lister_epopees(args.projet)
            if args.json:
                print(json.dumps([e.model_dump(mode="json") for e in epopees], indent=2,
                                 ensure_ascii=False))  # fmt: skip
                return 0
            if not epopees:
                print("Aucune épopée.")
            for e in epopees:
                print(
                    f"{e.id}  {barre(e)} {e.terminees}/{e.total}  {LIBELLES_STATUTS[e.statut]}"
                    f"  [{e.projet}] {e.titre}"
                )
                if e.dependances:
                    print(f"    attend : {', '.join(e.dependances)}")
            return 0
        if args.action == "creer":
            id_epopee = await kanban.creer_epopee(
                Epopee(
                    projet=args.projet,
                    titre=args.titre,
                    description=args.description,
                    dependances=args.requiert,
                )
            )
            print(id_epopee)
            return 0
        if args.action == "dependance":
            if args.retirer:
                await kanban.retirer_dependance_epopee(args.epopee, args.requise)
            else:
                await kanban.ajouter_dependance_epopee(args.epopee, args.requise)
            return 0
        epopee = None if args.epopee == "aucune" else args.epopee
        carte = await kanban.modifier(args.carte, {"epopee": epopee})
        print(f"« {carte.titre} » : {'détachée' if epopee is None else f'épopée {epopee}'}.")
        return 0
    finally:
        kanban.fermer()


def commande_epopees(args: argparse.Namespace) -> int:
    try:
        estran = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
        dossier = DossierDonnees(args.racine or resoudre_racine(estran, PlateformeLocale()))
        initialiser(dossier, [args.agent])
        return asyncio.run(_executer(dossier, args))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1

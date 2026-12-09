"""Commande ``estran proactif`` : recherche proactive en lecture seule (étape 4.7, ADR 0033).

- ``verifier`` : valide ``proactif.yaml`` et affiche, par agent, les thèmes qu'il explorera ;
- ``sessions [--agent NOM] [--json]`` : dernières sessions, coût du jour et rapports ;
- ``schema`` : schéma JSON publié (ET-CFG-01).

Les propositions d'une session sont des cartes « Bloqué » du kanban de l'agent : on les
accepte en les débloquant, on les refuse en les annulant (commandes du kanban, interface).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from estran.core.budgets import Periode, debut_periode
from estran.core.config import charger_config
from estran.core.multi_agents import charger_agents
from estran.core.proactif import ConfigProactif, charger_proactif
from estran.interfaces.erreurs import ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["ajouter_analyseur", "commande_proactif"]


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("proactif", help="Recherche proactive en lecture seule")
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    p.add_argument("--proactif", type=Path, default=Path("config/proactif.yaml"))
    p.add_argument("--agents", type=Path, default=Path("config/agents.yaml"))
    p.add_argument("--env", type=Path, default=Path(".env"))
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider proactif.yaml et lister les thèmes par agent")
    sessions = actions.add_parser("sessions", help="Dernières sessions et coût du jour")
    sessions.add_argument("--agent", default="principal", help="Agent (défaut : principal)")
    sessions.add_argument("--limite", type=int, default=20)
    sessions.add_argument("--json", action="store_true", help="Sortie JSON (pour l'interface)")
    actions.add_parser("schema", help="Afficher le schéma JSON de proactif.yaml")


def _verifier(config: ConfigProactif, chemin: Path, agents: list[str]) -> int:
    etat = "actif" if config.actif else "désactivé"
    print(f"Recherche proactive valide : {chemin} ({etat})")
    plafond = config.budget_quotidien
    print(f"  budget quotidien par agent : {plafond.cout if plafond.cout is not None else '∞'}"
          f" ; {config.tours_max} tours ; une session au plus toutes les "
          f"{config.intervalle_minutes} min")  # fmt: skip
    for agent in dict.fromkeys([*agents, *config.agents]):
        themes = config.themes(agent)
        if not themes:
            print(f"  {agent} : aucun thème (pas de session)")
            continue
        print(f"  {agent} : {len(themes)} thème(s)")
        for projet, theme in themes:
            print(f"    - [{projet}] {theme.sujet}")
    return 0


def commande_proactif(args: argparse.Namespace) -> int:
    try:
        if args.action == "schema":
            schema = ConfigProactif.model_json_schema(by_alias=True)
            print(json.dumps(schema, indent=2, ensure_ascii=False))
            return 0
        config = charger_proactif(args.proactif)
        if args.action == "verifier":
            agents = ["principal", *charger_agents(args.agents).agents]
            return _verifier(config, args.proactif, agents)
        estran = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
        dossier = DossierDonnees(args.racine or resoudre_racine(estran, PlateformeLocale()))
        initialiser(dossier, [args.agent])
        return asyncio.run(_sessions(dossier, config, args))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1


async def _sessions(
    dossier: DossierDonnees, config: ConfigProactif, args: argparse.Namespace
) -> int:
    from estran.modules.proactif import SessionsProactivesSQLite

    sessions = SessionsProactivesSQLite(dossier.agent_db(args.agent))
    try:
        debut = debut_periode(Periode.JOUR, datetime.now(UTC))
        assert debut is not None
        cout, tokens = await sessions.totaux(depuis=debut)
        liste = await sessions.lister(limite=args.limite)
    finally:
        sessions.fermer()
    plafond = config.plafond_agent(args.agent)
    if args.json:
        print(json.dumps(
            {"agent": args.agent, "jour": {"cout": cout, "tokens": tokens,
                                           "plafond": plafond.model_dump()},
             "sessions": [s.model_dump(mode="json") for s in liste]},
            indent=2, ensure_ascii=False,
        ))  # fmt: skip
        return 0
    limite = f" sur {plafond.cout:.4f}" if plafond.cout is not None else ""
    print(f"Agent {args.agent} : coût proactif du jour {cout:.4f}{limite} ({tokens} tokens).")
    if not liste:
        print("Aucune session.")
        return 0
    for s in liste:
        quand = s.debut.astimezone() if s.debut else None
        horodatage = f"{quand:%Y-%m-%d %H:%M}" if quand else "?"
        print(f"{horodatage} [{s.projet}] {s.theme} : {s.statut.value} ({s.motif})")
        print(f"  tours {s.tours}, coût {s.cout:.4f}, rapport {s.carte_rapport or '—'}, "
              f"propositions {len(s.propositions)}")  # fmt: skip
    return 0

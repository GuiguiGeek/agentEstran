"""Commande ``estran controle`` : politique, budgets, routage, approbations et canaux (lot 4).

- ``verifier`` : valide ``politique.yaml`` et ``budgets.yaml`` ;
- ``schema politique|budgets`` : schéma JSON publié (ET-CFG-01) ;
- ``commande "/approuver <demande>"`` : toute commande du propriétaire (EF-HUM-07), comme
  depuis Telegram, sans canal ; utile quand Telegram n'est pas configuré ;
- ``journal`` : vérifie la chaîne d'empreintes du journal des approbations (ET-SEC-09) ;
- ``tester-canal`` : envoie un message d'essai par les canaux actifs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from estran.core.budgets import ConfigBudgets, GardienBudgets, charger_budgets
from estran.core.config import charger_config
from estran.core.controle import CentreControle
from estran.core.liaison import TypeMessage
from estran.core.politique import ConfigPolitique, charger_politique
from estran.core.routage import ConfigRoutage, RouteurRegles, charger_routage
from estran.interfaces.erreurs import ErreurEstran
from estran.interfaces.types import Carte, MessageEntrant
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["ajouter_analyseur", "commande_controle"]


def ajouter_analyseur(sous: Any) -> None:
    controle = sous.add_parser("controle", help="Politique, budgets, approbations et canaux")
    controle.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    controle.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    controle.add_argument("--politique", type=Path, default=Path("config/politique.yaml"))
    controle.add_argument("--budgets", type=Path, default=Path("config/budgets.yaml"))
    controle.add_argument("--routage", type=Path, default=Path("config/routage.yaml"))
    controle.add_argument("--env", type=Path, default=Path(".env"))
    actions = controle.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider politique.yaml, budgets.yaml et routage.yaml")
    schema = actions.add_parser("schema", help="Afficher un schéma JSON")
    schema.add_argument("fichier", choices=["politique", "budgets", "routage"])
    router = actions.add_parser("router", help="Montrer comment une carte serait routée")
    router.add_argument("titre")
    router.add_argument("--description", default="")
    router.add_argument("--projet", default="essai")
    router.add_argument("--agent", default="principal")
    commande = actions.add_parser(
        "commande", help="Exécuter une commande du propriétaire (/aide pour la liste)"
    )
    commande.add_argument("texte", nargs="+", help="Par exemple : /approuver 01J…")
    actions.add_parser("journal", help="Vérifier le journal chaîné des approbations")
    actions.add_parser("tester-canal", help="Envoyer un message d'essai par les canaux actifs")


class _PiloteHorsLigne:
    """Pilote de la CLI : les agents ne sont joignables que par le superviseur."""

    def __init__(self, etat: Mapping[str, Any] | None) -> None:
        self._etat = etat or {}

    async def commander(self, agent: str, type_: TypeMessage, **champs: Any) -> bool:
        return False

    def arreter(self) -> None:
        print("Arrêt : utiliser « estran demarrage » ou arrêter le service.", file=sys.stderr)

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]:
        agents = self._etat.get("agents", {})
        return agents if isinstance(agents, dict) else {}


def commande_controle(args: argparse.Namespace) -> int:
    try:
        if args.action == "verifier":
            politique = charger_politique(args.politique)
            budgets = charger_budgets(args.budgets)
            routage = charger_routage(args.routage)
            roles = args.routage.parent / "roles.yaml"
            if roles.is_file():
                from estran.core.registre_modeles import ConfigRoles
                from estran.core.routage import exiger_niveaux
                from estran.core.yaml_source import lire_yaml, valider

                exiger_niveaux(routage, valider(lire_yaml(roles), ConfigRoles).ordre_niveaux)
            print(f"Politique valide : {args.politique}")
            print(f"Budgets valides : {args.budgets}")
            print(f"Routage valide : {args.routage}")
            print(json.dumps(
                {"politique": politique.model_dump(mode="json"),
                 "budgets": budgets.model_dump(mode="json", by_alias=True),
                 "routage": routage.model_dump(mode="json")},
                indent=2, ensure_ascii=False,
            ))  # fmt: skip
            return 0
        if args.action == "router":
            return _router(args)
        if args.action == "schema":
            modeles: dict[str, type[BaseModel]] = {
                "politique": ConfigPolitique, "budgets": ConfigBudgets, "routage": ConfigRoutage,
            }  # fmt: skip
            modele = modeles[args.fichier]
            schema = modele.model_json_schema(by_alias=True)
            print(json.dumps(schema, indent=2, ensure_ascii=False))
            return 0
        config = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
        racine = args.racine or resoudre_racine(config, PlateformeLocale())
        dossier = DossierDonnees(racine)
        if args.action == "tester-canal":
            return asyncio.run(_tester_canal(config))
        initialiser(dossier, [])
        if args.action == "journal":
            return asyncio.run(_journal(dossier))
        return asyncio.run(_commande(dossier, args, " ".join(args.texte)))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1


def _router(args: argparse.Namespace) -> int:
    """Décision par forçage et règles seulement (sans appel au modèle de classement)."""
    config = charger_routage(args.routage).model_copy(update={"classement_par_modele": False})
    carte = Carte(projet=args.projet, titre=args.titre, description=args.description)
    decision = asyncio.run(RouteurRegles(config, None, args.agent).classer(carte))
    print(json.dumps(decision.model_dump(mode="json"), indent=2, ensure_ascii=False))
    if decision.decideur == "defaut":
        print("Aucune règle ne tranche : le modèle de classement décidera.")
    return 0


async def _journal(dossier: DossierDonnees) -> int:
    from estran.modules.controle import RegistreApprobationsSQLite

    registre = RegistreApprobationsSQLite(dossier.commun_db)
    try:
        anomalies = await registre.verifier_journal()
    finally:
        registre.fermer()
    if anomalies:
        print("Journal des approbations altéré :", file=sys.stderr)
        for anomalie in anomalies:
            print(f"  - {anomalie}", file=sys.stderr)
        return 1
    print("Journal des approbations intact.")
    return 0


async def _tester_canal(config: Any) -> int:
    from estran.modules.canaux import assembler_canal

    canaux = assembler_canal(config.canaux)
    if not canaux:
        print("Aucun canal actif ou configuré (canaux: dans estran.yaml).", file=sys.stderr)
        return 1
    code = 0
    for canal in canaux:
        try:
            await canal.envoyer("Estran : message d'essai, le canal fonctionne.")
            print(f"{canal.nom} : envoyé")
        except Exception as exc:
            print(f"{canal.nom} : échec ({exc})", file=sys.stderr)
            code = 1
        fermer = getattr(canal, "fermer", None)
        if fermer is not None:
            await fermer()
    return code


async def _commande(dossier: DossierDonnees, args: argparse.Namespace, texte: str) -> int:
    from estran.modules.controle import RegistreApprobationsSQLite, RegistreConsommationSQLite
    from estran.modules.kanban import KanbanSQLite
    from estran.modules.superviseur.service import lire_etat

    _, etat = lire_etat(dossier)
    agents = dossier.agents_existants()
    kanbans: dict[str, KanbanSQLite] = {}

    def kanban(agent: str) -> KanbanSQLite:
        if agent not in kanbans:
            kanbans[agent] = KanbanSQLite(dossier.agent_db(agent))
        return kanbans[agent]

    approbations = RegistreApprobationsSQLite(dossier.commun_db)
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    centre = CentreControle(
        pilote=_PiloteHorsLigne(etat), agents=agents, kanban=kanban,
        approbations=approbations,
        budgets=GardienBudgets(charger_budgets(args.budgets), consommation),
    )  # fmt: skip
    try:
        reponse = await centre.traiter(MessageEntrant(canal="cli", auteur="cli", texte=texte))
    finally:
        approbations.fermer()
        consommation.fermer()
        for k in kanbans.values():
            k.fermer()
    print(reponse)
    return 1 if reponse.startswith(("Impossible", "Commande inconnue", "Usage")) else 0

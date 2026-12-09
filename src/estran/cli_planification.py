"""Commande ``estran planification`` : déclencheurs et tâches planifiées (étape 4.6).

- ``verifier`` : valide ``planification.yaml`` et affiche les prochaines échéances ;
- ``lister`` : déclencheurs, prochaines échéances et coût mensuel estimé (EF-BUD-05) ;
- ``declencher <nom> [--donnees JSON]`` : dépose un événement manuel dans la file d'entrée ;
  le superviseur crée la carte à son prochain tour ;
- ``signer <nom> <fichier>`` : signature HMAC à joindre à un webhook (essais avec curl) ;
- ``schema`` : schéma JSON publié (ET-CFG-01).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from estran.core.budgets import GardienBudgets, charger_budgets
from estran.core.config import charger_config
from estran.core.cron import fuseau
from estran.core.planification import (
    ConfigPlanification,
    Declencheur,
    Planificateur,
    TypeDeclencheur,
    charger_planification,
    signature_webhook,
)
from estran.interfaces.erreurs import ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["ajouter_analyseur", "commande_planification"]


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("planification", help="Déclencheurs, tâches planifiées et leur coût")
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    p.add_argument("--planification", type=Path, default=Path("config/planification.yaml"))
    p.add_argument("--budgets", type=Path, default=Path("config/budgets.yaml"))
    p.add_argument("--env", type=Path, default=Path(".env"))
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider planification.yaml")
    lister = actions.add_parser("lister", help="Déclencheurs, échéances et coût mensuel estimé")
    lister.add_argument("--json", action="store_true", help="Sortie JSON (pour l'interface)")
    declencher = actions.add_parser("declencher", help="Déposer un événement manuel")
    declencher.add_argument("nom", help="Nom du déclencheur")
    declencher.add_argument("--donnees", default="{}", help="Objet JSON joint à la carte")
    signer = actions.add_parser("signer", help="Signer le corps d'un webhook (essais)")
    signer.add_argument("nom", help="Nom du déclencheur webhook")
    signer.add_argument("corps", type=Path, help="Fichier du corps à envoyer")
    actions.add_parser("schema", help="Afficher le schéma JSON de planification.yaml")


def _prochaine(declencheur: Declencheur, maintenant: datetime) -> datetime | None:
    if not declencheur.actif:
        return None
    if declencheur.type is TypeDeclencheur.CRON:
        return declencheur.expression().suivante(maintenant, fuseau(declencheur.fuseau))
    if declencheur.type is TypeDeclencheur.INTERVALLE:
        return maintenant + declencheur.periode()
    return None


def _verifier(config: ConfigPlanification, chemin: Path) -> int:
    print(f"Planification valide : {chemin} ({len(config.declencheurs)} déclencheurs)")
    maintenant = datetime.now(UTC)
    for nom, d in config.declencheurs.items():
        prochaine = _prochaine(d, maintenant)
        quand = f", prochaine {prochaine.astimezone():%Y-%m-%d %H:%M}" if prochaine else ""
        actif = "" if d.actif else " (inactif)"
        print(f"  {nom}{actif} : {d.type} → {d.agent}, projet {d.carte.projet}{quand}")
    if config.webhooks.actif:
        print(f"Webhooks : http://{config.webhooks.hote}:{config.webhooks.port}/webhooks/<nom>")
    return 0


def commande_planification(args: argparse.Namespace) -> int:
    try:
        if args.action == "schema":
            schema = ConfigPlanification.model_json_schema(by_alias=True)
            print(json.dumps(schema, indent=2, ensure_ascii=False))
            return 0
        config = charger_planification(args.planification)
        if args.action == "verifier":
            return _verifier(config, args.planification)
        if args.action == "signer":
            from estran.modules.canaux import lire_secret

            d = config.declencheurs.get(args.nom)
            if d is None or d.type is not TypeDeclencheur.WEBHOOK:
                print(f"Aucun webhook nommé {args.nom}.", file=sys.stderr)
                return 1
            secret = lire_secret(d.secret or "")
            if not secret:
                print(f"Secret {d.secret} introuvable (variable d'environnement "
                      f"{(d.secret or '').upper()}).", file=sys.stderr)  # fmt: skip
                return 1
            print(signature_webhook(secret, args.corps.read_bytes()))
            return 0
        estran = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
        dossier = DossierDonnees(args.racine or resoudre_racine(estran, PlateformeLocale()))
        initialiser(dossier, [])
        return asyncio.run(_avec_registre(dossier, config, args))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1


async def _avec_registre(
    dossier: DossierDonnees, config: ConfigPlanification, args: argparse.Namespace
) -> int:
    from estran.modules.controle import RegistreConsommationSQLite
    from estran.modules.kanban import KanbanSQLite
    from estran.modules.planification import RegistrePlanificationSQLite

    registre = RegistrePlanificationSQLite(dossier.commun_db)
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    kanbans: dict[str, KanbanSQLite] = {}

    def kanban(agent: str) -> KanbanSQLite:
        if agent not in kanbans:
            kanbans[agent] = KanbanSQLite(dossier.agent_db(agent))
        return kanbans[agent]

    planificateur = Planificateur(
        config, registre, kanban,
        budgets=GardienBudgets(charger_budgets(args.budgets), consommation),
    )  # fmt: skip
    try:
        if args.action == "declencher":
            donnees = json.loads(args.donnees)
            if not isinstance(donnees, dict):
                print("--donnees : un objet JSON est attendu.", file=sys.stderr)
                return 1
            entree = await planificateur.deposer(args.nom, "manuel", donnees)
            print(f"Événement {entree.id} déposé : le superviseur crée la carte à son "
                  "prochain tour.")  # fmt: skip
            return 0
        return await _lister(planificateur, registre, config, json_=args.json)
    finally:
        registre.fermer()
        consommation.fermer()
        for k in kanbans.values():
            k.fermer()


async def _lister(planificateur: Planificateur, registre: Any, config: ConfigPlanification,
                  *, json_: bool) -> int:  # fmt: skip
    maintenant = datetime.now(UTC)
    lignes: list[dict[str, Any]] = []
    for nom, d in config.declencheurs.items():
        etat = await registre.lire_etat(nom)
        prochaine = etat.prochaine if etat is not None and etat.prochaine else None
        prochaine = prochaine or _prochaine(d, maintenant)
        estimation = await planificateur.estimer(nom)
        lignes.append({
            "nom": nom, "type": d.type.value, "agent": d.agent, "projet": d.carte.projet,
            "actif": d.actif, "prochaine": prochaine.isoformat() if prochaine else None,
            "derniere": etat.derniere.isoformat() if etat and etat.derniere else None,
            "declenchements": etat.nb_declenchements if etat else 0,
            "ignores": etat.nb_ignores if etat else 0,
            "estimation": estimation.vers_dict(), "_texte": estimation.decrire(),
        })  # fmt: skip
    if json_:
        for ligne in lignes:
            ligne.pop("_texte")
        print(json.dumps(lignes, indent=2, ensure_ascii=False))
        return 0
    if not lignes:
        print("Aucun déclencheur (config/planification.yaml).")
        return 0
    total = 0.0
    for ligne in lignes:
        actif = "" if ligne["actif"] else " (inactif)"
        print(f"{ligne['nom']}{actif} : {ligne['type']} → {ligne['agent']}, "
              f"projet {ligne['projet']}")  # fmt: skip
        if ligne["prochaine"]:
            quand = datetime.fromisoformat(ligne["prochaine"]).astimezone()
            print(f"  prochaine : {quand:%Y-%m-%d %H:%M}")
        print(f"  cartes créées : {ligne['declenchements']}, écartées : {ligne['ignores']}")
        print(f"  coût : {ligne['_texte']}")
        total += ligne["estimation"]["cout_mois"] or 0.0
    print(f"Total estimé : ≈ {total:.2f} par mois.")
    return 0

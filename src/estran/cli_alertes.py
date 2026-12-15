"""Commande ``estran alertes`` : règles d'alerte et historique (lot 5, ADR 0035).

- ``verifier`` : valide ``alertes.yaml`` et résume les règles, canaux et plages de silence ;
- ``lister [--toutes] [--json]`` : alertes ouvertes (ou l'historique) de ``commun.db`` ;
- ``schema`` : schéma JSON publié (ET-CFG-01).

L'acquittement se fait depuis l'interface (page « Alertes »), servie par le superviseur.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from estran.core.alertes import ConfigAlertes, charger_alertes, en_silence
from estran.core.config import charger_config
from estran.interfaces.erreurs import ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["ajouter_analyseur", "commande_alertes"]

NOMS_REGLES = {
    "budget": "budget à 80 % et 100 %",
    "erreurs": "taux d'erreur anormal",
    "sans_progres": "boucle sans progrès",
    "module_muet": "agent muet",
    "disque": "disque presque plein",
    "fournisseur": "fournisseur de modèles indisponible",
    "approbation": "approbation en attente",
    "sauvegarde": "point de sauvegarde en échec",
}


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("alertes", help="Règles d'alerte et alertes du superviseur")
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    p.add_argument("--alertes", type=Path, default=Path("config/alertes.yaml"))
    p.add_argument("--env", type=Path, default=Path(".env"))
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider alertes.yaml et résumer les règles")
    lister = actions.add_parser("lister", help="Alertes ouvertes (ou toutes avec --toutes)")
    lister.add_argument("--toutes", action="store_true", help="Historique complet récent")
    lister.add_argument("--limite", type=int, default=50)
    lister.add_argument("--json", action="store_true", help="Sortie JSON")
    actions.add_parser("schema", help="Afficher le schéma JSON de alertes.yaml")


def _verifier(config: ConfigAlertes, chemin: Path) -> int:
    print(f"Règles d'alerte valides : {chemin} ({'actives' if config.actif else 'coupées'})")
    for nom, libelle in NOMS_REGLES.items():
        regle = config.regles.regle(nom)
        if not regle.actif:
            print(f"  {libelle} : désactivée")
            continue
        canaux = (
            "tous les canaux" if regle.canaux is None
            else "interface seulement" if not regle.canaux
            else " puis ".join(regle.canaux)
        )  # fmt: skip
        rappel = f", rappel toutes les {regle.rappel_minutes:g} min" if regle.rappel_minutes else ""
        print(f"  {libelle} : {regle.gravite.value}, {canaux}{rappel}")
    for plage in config.silence:
        jours = f" ({', '.join(plage.jours)})" if plage.jours else ""
        print(f"  silence de {plage.debut} à {plage.fin}{jours}")
    if en_silence(config, datetime.now(UTC)):
        print("  plage de silence en cours")
    return 0


async def _lister(dossier: DossierDonnees, args: argparse.Namespace) -> int:
    from estran.modules.controle import RegistreAlertesSQLite

    registre = RegistreAlertesSQLite(dossier.commun_db)
    try:
        alertes = (
            await registre.historique(limite=args.limite) if args.toutes
            else await registre.actives()
        )  # fmt: skip
    finally:
        registre.fermer()
    if args.json:
        print(json.dumps([a.model_dump(mode="json") for a in alertes], indent=2,
                         ensure_ascii=False))  # fmt: skip
        return 0
    if not alertes:
        print("Aucune alerte ouverte." if not args.toutes else "Aucune alerte.")
        return 0
    for a in alertes:
        etat = "résolue" if a.resolue_le else "acquittée" if a.acquittee_le else "ouverte"
        ouverte = a.ouverte_le.astimezone().strftime("%d/%m %H:%M") if a.ouverte_le else "?"
        print(f"[{a.gravite.value}] {ouverte} {a.titre} ({etat}, {a.occurrences} constat(s))")
        if a.detail:
            print(f"    {a.detail}")
    return 0


def commande_alertes(args: argparse.Namespace) -> int:
    try:
        if args.action == "schema":
            print(json.dumps(ConfigAlertes.model_json_schema(), indent=2, ensure_ascii=False))
            return 0
        config = charger_alertes(args.alertes)
        if args.action == "verifier":
            return _verifier(config, args.alertes)
        estran = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
        dossier = DossierDonnees(args.racine or resoudre_racine(estran, PlateformeLocale()))
        initialiser(dossier, [])
        return asyncio.run(_lister(dossier, args))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1

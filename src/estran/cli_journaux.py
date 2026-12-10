"""Commande ``estran journaux`` : journaux de débogage en ligne de commande (ADR 0054).

- ``afficher`` : entrées de tous les processus, filtrées comme dans la page « Débogage »
  (``--niveau``, ``--composant``, ``--processus``, ``--agent``, ``--carte``, ``--trace``,
  ``--texte``, ``--depuis 2h``), ``--spans`` pour y mêler les spans, ``--suivre`` pour
  attendre les nouvelles, ``--json`` pour une sortie JSON Lines ;
- ``niveaux`` : niveaux en vigueur (configuration, bibliothèques, surcharges à chaud) ;
- ``niveau [COMPOSANT] NIVEAU [--duree MIN]`` : change un niveau à chaud dans tous les
  processus, pour ``duree_surcharge_min`` minutes par défaut ; ``--retirer`` l'annule ;
- ``fichiers`` : fichiers de ``<données>/journaux/``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from estran.core.config import NIVEAUX_JOURNAL, charger_config
from estran.interfaces.erreurs import ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, resoudre_racine

__all__ = ["ajouter_analyseur", "commande_journaux", "duree_relative"]

_DUREE = re.compile(r"^(\d+)\s*(s|min|m|h|j|d)$")
_UNITES = {"s": 1, "m": 60, "min": 60, "h": 3600, "j": 86400, "d": 86400}


def duree_relative(texte: str) -> str:
    """``30min``, ``2h``, ``7j`` donnent l'instant ISO correspondant ; une date passe telle
    quelle."""
    m = _DUREE.match(texte.strip().lower())
    if m is None:
        return texte
    secondes = int(m.group(1)) * _UNITES[m.group(2)]
    return (datetime.now(UTC) - timedelta(seconds=secondes)).isoformat()


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("journaux", help="Journaux de débogage : lire, filtrer, régler")
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    actions = p.add_subparsers(dest="action", required=True)
    afficher = actions.add_parser("afficher", help="Entrées filtrées, les plus récentes en bas")
    afficher.add_argument("--niveau", help=f"Niveau minimum ({', '.join(NIVEAUX_JOURNAL)})")
    afficher.add_argument("--composant", action="append", help="Journal (préfixe), répétable")
    afficher.add_argument("--processus", help="superviseur, agent:<nom>, interface…")
    afficher.add_argument("--agent")
    afficher.add_argument("--carte")
    afficher.add_argument("--trace", help="Identifiant de trace")
    afficher.add_argument("--texte", help="Texte cherché (message, pile, attributs)")
    afficher.add_argument("--depuis", default="1h", help="30min, 2h, 7j ou date ISO (1h)")
    afficher.add_argument("--jusqua", help="Date ISO")
    afficher.add_argument("--limite", type=int, default=100)
    afficher.add_argument("--spans", action="store_true", help="Mêler les spans")
    afficher.add_argument("--suivre", "-f", action="store_true", help="Attendre les nouvelles")
    afficher.add_argument("--json", action="store_true", help="Sortie JSON Lines")
    actions.add_parser("niveaux", help="Niveaux en vigueur")
    niveau = actions.add_parser("niveau", help="Changer un niveau à chaud")
    niveau.add_argument("arguments", nargs="*", help="[COMPOSANT] NIVEAU")
    niveau.add_argument("--duree", type=int, help="Minutes (0 : sans limite)")
    niveau.add_argument("--retirer", action="store_true", help="Revenir à la configuration")
    actions.add_parser("fichiers", help="Fichiers de journaux/")


def _ligne(e: dict[str, Any]) -> str:
    instant = (e.get("instant") or "")[:23].replace("T", " ")
    origine = e.get("processus") or ("span" if e.get("type") == "span" else "")
    texte = f"{instant} {e['nom_niveau']:<8} [{origine}] {e['composant']} : {e['message']}"
    suite = [f"{c}={e[c]}" for c in ("agent", "carte") if e.get(c)]
    if e.get("id_trace"):
        suite.append(f"trace={e['id_trace']}")
    if suite:
        texte += f"  ({' '.join(suite)})"
    if e.get("exception"):
        texte += "\n" + "\n".join(f"    {ligne}" for ligne in e["exception"].splitlines())
    return texte


def _afficher(dossier: DossierDonnees, args: argparse.Namespace) -> int:
    from estran.api.debogage import Filtres, instant_stockage, lire_entrees
    from estran.modules.telemetrie.journal import niveau_numerique

    try:
        filtres = Filtres(
            niveau_min=niveau_numerique(args.niveau) if args.niveau else 0,
            composants=tuple(args.composant or ()), processus=args.processus,
            agent=args.agent, carte=args.carte, trace=args.trace, texte=args.texte,
            depuis=instant_stockage(duree_relative(args.depuis)) if args.depuis else None,
            jusqua=instant_stockage(args.jusqua), spans=args.spans, limite=max(1, args.limite),
        )  # fmt: skip
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    def ecrire(entrees: list[dict[str, Any]]) -> None:
        for e in entrees:
            print(json.dumps(e, ensure_ascii=False) if args.json else _ligne(e), flush=True)

    entrees = list(reversed(lire_entrees(dossier.telemetrie_db, filtres)))
    if not entrees and not args.suivre and not args.json:
        print("Aucune entrée pour ces filtres.", file=sys.stderr)
    ecrire(entrees)
    if not args.suivre:
        return 0
    from dataclasses import replace

    dernier = instant_stockage(entrees[-1]["instant"]) if entrees else filtres.depuis
    try:
        while True:
            time.sleep(1)
            neuves = lire_entrees(
                dossier.telemetrie_db, replace(filtres, depuis=None, apres=dernier, limite=500)
            )
            if neuves:
                ecrire(neuves)
                dernier = instant_stockage(neuves[-1]["instant"])
    except KeyboardInterrupt:
        return 0


def commande_journaux(args: argparse.Namespace) -> int:
    from estran.api.debogage import etat_niveaux, fichiers_journaux
    from estran.modules.telemetrie.journal import ecrire_surcharge, retirer_surcharge

    try:
        config = charger_config(args.fichier)
        dossier = DossierDonnees(args.racine or resoudre_racine(config, PlateformeLocale()))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.action == "afficher":
        return _afficher(dossier, args)
    if args.action == "fichiers":
        for f in fichiers_journaux(dossier.racine):
            print(f"{f['nom']:<32} {f['taille'] / 1000:>9.1f} ko  {f['modifie_le'][:19]}")
        return 0
    if args.action == "niveau":
        if args.retirer:
            composant = args.arguments[0] if args.arguments else None
            n = retirer_surcharge(dossier.racine, composant)
            print(f"{n} surcharge(s) retirée(s) ; retour à la configuration.")
            return 0
        if not 1 <= len(args.arguments) <= 2:
            print("Usage : estran journaux niveau [COMPOSANT] NIVEAU [--duree MIN]",
                  file=sys.stderr)  # fmt: skip
            return 2
        composant, niveau = (
            ("", args.arguments[0]) if len(args.arguments) == 1 else tuple(args.arguments)
        )
        duree = config.journal.duree_surcharge_min if args.duree is None else args.duree or None
        try:
            s = ecrire_surcharge(dossier.racine, composant, niveau, duree)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        fin = f" jusqu'à {s.expire_le.astimezone():%H:%M}" if s.expire_le else " sans limite"
        print(f"{s.composant or 'Tous les composants'} : {s.niveau}{fin} (appliqué sous 3 s).")
        return 0
    etat = etat_niveaux(dossier.racine, config.journal)
    print(f"Niveau global (configuration) : {etat['global']}")
    for nom, n in sorted(etat["configuration"].items()):
        print(f"  {nom} : {n} (configuration)")
    for s in etat["surcharges"]:
        fin = f" jusqu'à {s['expire_le'][:16]}" if s["expire_le"] else ""
        print(f"  {s['composant'] or '(tous)'} : {s['niveau']} (surcharge{fin})")
    print("Bibliothèques : " + ", ".join(f"{k} {v}" for k, v in sorted(etat["tiers"].items())))
    return 0

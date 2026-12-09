"""Commandes ``estran agents`` et ``estran forum`` (lot 6, ADR 0027).

``estran agents`` :

- ``verifier`` : valide ``agents.yaml`` ;
- ``schema`` : schéma JSON publié (ET-CFG-01) ;
- ``annuaire`` : agents, rôles et compétences publiées (EF-AGT-06), après report des
  profils dans ``commun.db``.

``estran forum`` (le propriétaire, EF-FOR-06, EF-DIR-05) :

- ``salons`` ; ``lire`` (forum et canaux directs) ; ``ecrire`` ;
- ``epingler`` / ``moderer`` un message ; ``canaux`` : les canaux directs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from estran.core.config import charger_config
from estran.core.multi_agents import ConfigAgents, charger_agents
from estran.interfaces.erreurs import ErreurEstran
from estran.interfaces.types import AUTEUR_PROPRIETAIRE, EspaceMessage, MessageBus, TypeMessageBus
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine

__all__ = ["ajouter_analyseurs", "commande_agents", "commande_forum"]


def _options_communes(commande: Any) -> None:
    commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    commande.add_argument("--agents", type=Path, default=Path("config/agents.yaml"))
    commande.add_argument("--env", type=Path, default=Path(".env"))


def ajouter_analyseurs(sous: Any) -> None:
    agents = sous.add_parser("agents", help="Profils et annuaire des agents (lot 6)")
    _options_communes(agents)
    actions = agents.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider agents.yaml")
    actions.add_parser("schema", help="Afficher le schéma JSON de agents.yaml")
    actions.add_parser("annuaire", help="Agents, rôles et compétences publiées")

    forum = sous.add_parser("forum", help="Forum et canaux directs entre agents (lot 6)")
    _options_communes(forum)
    actions = forum.add_subparsers(dest="action", required=True)
    actions.add_parser("salons", help="Lister les salons")
    lire = actions.add_parser("lire", help="Lire les derniers messages")
    lire.add_argument("--salon", help="Un salon du forum")
    lire.add_argument("--canal", help="Un canal direct (identifiant)")
    lire.add_argument("--fil", help="Un fil (identifiant de son premier message)")
    lire.add_argument("--directs", action="store_true", help="Seulement les canaux directs")
    lire.add_argument("--epingles", action="store_true", help="Seulement les messages épinglés")
    lire.add_argument("--moderes", action="store_true", help="Inclure les messages modérés")
    lire.add_argument("--limite", type=int, default=50)
    lire.add_argument("--json", action="store_true", help="Sortie JSON")
    ecrire = actions.add_parser("ecrire", help="Écrire dans un salon")
    ecrire.add_argument("salon")
    ecrire.add_argument("texte", nargs="+")
    ecrire.add_argument("--fil", default="", help="Répondre dans ce fil")
    ecrire.add_argument(
        "--type", default="info", choices=[t.value for t in TypeMessageBus if t.value != "accuse"]
    )
    ecrire.add_argument("--a", default="", help="Destinataires nommés, séparés par des virgules")
    ecrire.add_argument("--mots-cles", default="", help="Mots-clés, séparés par des virgules")
    epingler = actions.add_parser("epingler", help="Épingler un message")
    epingler.add_argument("message")
    epingler.add_argument("--retirer", action="store_true", help="Désépingler")
    moderer = actions.add_parser("moderer", help="Masquer un message (il reste tracé)")
    moderer.add_argument("message")
    moderer.add_argument("motif", nargs="*", help="Motif ; vide avec --retablir")
    moderer.add_argument("--retablir", action="store_true", help="Rendre le message visible")
    actions.add_parser("canaux", help="Lister les canaux directs")


def _liste(texte: str) -> list[str]:
    return [p.strip() for p in texte.split(",") if p.strip()]


def _dossier(args: argparse.Namespace) -> DossierDonnees:
    config = charger_config(args.fichier, fichier_env=args.env if args.env.is_file() else None)
    dossier = DossierDonnees(args.racine or resoudre_racine(config, PlateformeLocale()))
    initialiser(dossier, [])
    return dossier


def commande_agents(args: argparse.Namespace) -> int:
    try:
        if args.action == "schema":
            print(json.dumps(ConfigAgents.model_json_schema(), indent=2, ensure_ascii=False))
            return 0
        config = charger_agents(args.agents)
        if args.action == "verifier":
            print(f"Profils valides : {args.agents}")
            print(json.dumps(config.model_dump(mode="json"), indent=2, ensure_ascii=False))
            return 0
        from estran.modules.bus import synchroniser_annuaire

        dossier = _dossier(args)
        fiches = synchroniser_annuaire(dossier.commun_db, config, dossier.agents_existants())
        if not fiches:
            print("Aucun agent : en créer un avec « estran donnees initialiser --agent NOM ».")
        for f in fiches:
            etat = "" if f["actif"] else " (retiré)"
            competences = ", ".join(f["competences"]) or "aucune compétence publiée"
            delegations = "" if f["accepte_delegations"] else " ; refuse les délégations"
            print(f"{f['nom']}{etat} : {f['role']} ; {competences}{delegations}")
            if f["description"]:
                print(f"    {f['description']}")
        return 0
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1


def commande_forum(args: argparse.Namespace) -> int:
    try:
        config = charger_agents(args.agents)
        if args.action == "salons":
            for salon in config.salons:
                print(f"{salon.nom}\t{salon.description}")
            return 0
        return asyncio.run(_forum(_dossier(args), config, args))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1


def _afficher(message: MessageBus) -> str:
    date = message.cree_le.strftime("%Y-%m-%d %H:%M") if message.cree_le else ""
    marques = "".join(
        [
            " [épinglé]" if message.epingle else "",
            f" [modéré : {message.modere}]" if message.modere else "",
        ]
    )
    lieu = f"#{message.canal}" if message.espace is EspaceMessage.FORUM else "direct"
    pour = f" → {', '.join(message.destinataires)}" if message.destinataires else ""
    entete = f"{date} {lieu} {message.auteur}{pour} ({message.type.value}){marques}"
    return f"{entete}\n  id {message.id} · fil {message.fil}\n  {message.contenu}"


async def _forum(dossier: DossierDonnees, config: ConfigAgents, args: argparse.Namespace) -> int:
    from estran.modules.bus import BusSQLite

    bus = BusSQLite(dossier.commun_db, AUTEUR_PROPRIETAIRE, config)
    try:
        if args.action == "lire":
            messages = await bus.lister(
                espace=EspaceMessage.DIRECT if args.directs else None,
                canal=args.salon or args.canal, fil=args.fil, epingles=args.epingles,
                limite=args.limite, moderes=args.moderes,
            )  # fmt: skip
            if args.json:
                print(json.dumps([m.model_dump(mode="json") for m in messages], ensure_ascii=False,
                                 indent=2))  # fmt: skip
            else:
                print("\n\n".join(_afficher(m) for m in messages) or "Aucun message.")
            return 0
        if args.action == "ecrire":
            publie = await bus.publier(
                MessageBus(
                    canal=args.salon, contenu=" ".join(args.texte), fil=args.fil,
                    type=TypeMessageBus(args.type), destinataires=_liste(args.a),
                    mots_cles=_liste(args.mots_cles),
                )
            )  # fmt: skip
            print(f"Publié : {publie.id}")
            return 0
        if args.action == "epingler":
            m = await bus.epingler(args.message, not args.retirer)
            print(("Épinglé" if m.epingle else "Désépinglé") + f" : {m.id}")
            return 0
        if args.action == "moderer":
            motif = None if args.retablir else " ".join(args.motif) or "Modéré par le propriétaire."
            m = await bus.moderer(args.message, motif)
            print(("Modéré" if m.modere else "Rétabli") + f" : {m.id}")
            return 0
        canaux = await bus.canaux()
        for canal in canaux:
            sujet = f" — {canal['sujet']}" if canal["sujet"] else ""
            print(f"{canal['id']}\t{', '.join(canal['membres'])}{sujet}")
        if not canaux:
            print("Aucun canal direct.")
        return 0
    finally:
        bus.fermer()

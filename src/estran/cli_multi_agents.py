"""Commandes ``estran agents`` et ``estran forum`` (lot 6, ADR 0027).

``estran agents`` :

- ``verifier`` : valide ``agents.yaml`` ;
- ``schema`` : schéma JSON publié (ET-CFG-01) ;
- ``annuaire`` : agents, rôles et compétences publiées (EF-AGT-06), après report des
  profils dans ``commun.db`` ;
- ``delegations`` : les délégations entre agents, leur état et leur coût (EF-COO-04, 05) ;
- ``partager`` / ``partagees`` / ``retirer`` : le kanban partagé (EF-COO-01) ;
- ``ressources`` : files des ressources partagées (EF-AGT-04, ADR 0040) ;
- ``creer`` / ``cloner`` / ``suspendre`` / ``reprendre`` / ``supprimer`` : gérer les agents
  (EF-AGT-05, ADR 0036) ; le superviseur en marche applique le changement en quelques
  secondes.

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
from estran.interfaces.types import (
    AUTEUR_PROPRIETAIRE,
    CartePartagee,
    EspaceMessage,
    MessageBus,
    TypeMessageBus,
)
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
    delegations = actions.add_parser("delegations", help="Délégations entre agents")
    delegations.add_argument("--agent", help="Seulement celles d'un agent")
    delegations.add_argument("--limite", type=int, default=50)
    partager = actions.add_parser("partager", help="Publier une carte sur le kanban partagé")
    partager.add_argument("titre")
    partager.add_argument("--projet", required=True)
    partager.add_argument("--description", default="")
    partager.add_argument("--priorite", type=int, default=3, choices=range(1, 6))
    partager.add_argument("--competences", default="", help="Séparées par des virgules")
    partager.add_argument("--criteres", default="", help="Séparés par des virgules")
    actions.add_parser("partagees", help="Lister le kanban partagé")
    retirer = actions.add_parser("retirer", help="Retirer une carte du kanban partagé")
    retirer.add_argument("carte")
    creer = actions.add_parser("creer", help="Créer un agent (données et profil)")
    creer.add_argument("nom")
    creer.add_argument("--titre", default="")
    creer.add_argument("--role", default="generaliste")
    creer.add_argument("--description", default="")
    creer.add_argument("--competences", default="", help="Séparées par des virgules")
    creer.add_argument("--projets", default="", help="Séparés par des virgules")
    creer.add_argument("--salons", default="", help="Abonnements, séparés par des virgules")
    cloner = actions.add_parser("cloner", help="Créer un agent au profil d'un autre")
    cloner.add_argument("source")
    cloner.add_argument("nom")
    cloner.add_argument("--avec-rag", action="store_true", help="Copier aussi l'index RAG")
    suspendre = actions.add_parser("suspendre", help="Suspendre un agent jusqu'à sa reprise")
    suspendre.add_argument("nom")
    suspendre.add_argument("motif", nargs="*")
    reprendre = actions.add_parser("reprendre", help="Reprendre un agent suspendu")
    reprendre.add_argument("nom")
    supprimer = actions.add_parser(
        "supprimer", help="Mettre un agent suspendu à la corbeille (données et profil)"
    )
    supprimer.add_argument("nom")
    actions.add_parser(
        "ressources", help="Files des ressources partagées : en cours, en attente, usage"
    )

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
    resumes = actions.add_parser("resumes", help="Derniers résumés des salons (EF-FOR-05)")
    resumes.add_argument("--salon", help="Un salon du forum")
    resumes.add_argument("--nombre", type=int, default=3, help="Nombre de résumés affichés")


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
        if args.action in ("creer", "cloner", "suspendre", "reprendre", "supprimer"):
            return _gerer(dossier, args)
        if args.action == "ressources":
            return asyncio.run(_ressources(dossier, config))
        if args.action != "annuaire":
            return asyncio.run(_coordination(dossier, args))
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


async def _ressources(dossier: DossierDonnees, config: ConfigAgents) -> int:
    from estran.modules.ressources import FileRessourcesSQLite

    files = FileRessourcesSQLite(dossier.commun_db, lambda: config)
    try:
        for e in await files.etats():
            usage = ", ".join(f"{a} {round(s)} s" for a, s in sorted(e.usage_s.items()))
            print(f"{e.ressource} (capacité {e.capacite}) : "
                  f"en cours {', '.join(e.accordes) or 'aucun'} ; "
                  f"en attente {', '.join(e.en_attente) or 'aucun'} ; "
                  f"usage sur une heure : {usage or 'aucun'}")  # fmt: skip
    finally:
        files.fermer()
    return 0


def _gerer(dossier: DossierDonnees, args: argparse.Namespace) -> int:
    from estran.core.multi_agents import Abonnements, ProfilAgent
    from estran.modules.superviseur import lire_etat
    from estran.modules.superviseur.gestion import GestionAgents

    gestion = GestionAgents(dossier, args.agents, etat_superviseur=lambda: lire_etat(dossier)[1])
    if args.action == "creer":
        profil = ProfilAgent(
            titre=args.titre, role=args.role, description=args.description,
            competences=_liste(args.competences), projets=_liste(args.projets),
            abonnements=Abonnements(salons=_liste(args.salons) or ["general"]),
        )  # fmt: skip
        gestion.creer(args.nom, profil)
        print(f"Agent « {args.nom} » créé ; le superviseur le lancera.")
    elif args.action == "cloner":
        gestion.cloner(args.source, args.nom, avec_rag=args.avec_rag)
        print(f"Agent « {args.nom} » créé au profil de « {args.source} ».")
    elif args.action == "suspendre":
        gestion.suspendre(args.nom, " ".join(args.motif))
        print(f"Agent « {args.nom} » suspendu ; le superviseur l'arrête.")
    elif args.action == "reprendre":
        gestion.reprendre(args.nom)
        print(f"Agent « {args.nom} » repris ; le superviseur le relance.")
    else:
        corbeille = gestion.supprimer(args.nom)
        print(f"Agent « {args.nom} » mis à la corbeille : {corbeille}")
    return 0


def commande_forum(args: argparse.Namespace) -> int:
    try:
        config = charger_agents(args.agents)
        if args.action == "salons":
            for salon in config.salons:
                print(f"{salon.nom}\t{salon.description}")
            return 0
        if args.action == "resumes":
            from estran.core.resume_forum import lire_resumes

            fichiers = lire_resumes(_dossier(args).racine, args.salon, args.nombre)
            if not fichiers:
                print("Aucun résumé pour l'instant.")
            for fichier in fichiers:
                print(fichier.read_text(encoding="utf-8"))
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


async def _coordination(dossier: DossierDonnees, args: argparse.Namespace) -> int:
    from estran.modules.bus.coordination import RegistreCoordinationSQLite

    registre = RegistreCoordinationSQLite(dossier.commun_db)
    try:
        if args.action == "delegations":
            delegations = await registre.lister(agent=args.agent, limite=args.limite)
            for d in delegations:
                date = d.cree_le.strftime("%Y-%m-%d %H:%M") if d.cree_le else ""
                print(f"{date} {d.demandeur} → {d.destinataire} [{d.etat.value}] {d.titre} "
                      f"(profondeur {d.profondeur}, coût {d.cout:.4f}) id {d.requete}")  # fmt: skip
            if not delegations:
                print("Aucune délégation.")
            return 0
        if args.action == "partager":
            carte = await registre.publier_carte(
                CartePartagee(
                    projet=args.projet, titre=args.titre, description=args.description,
                    priorite=args.priorite, competences=_liste(args.competences),
                    criteres=_liste(args.criteres), auteur=AUTEUR_PROPRIETAIRE,
                )
            )  # fmt: skip
            print(f"Publiée : {carte.id}")
            return 0
        if args.action == "retirer":
            if await registre.annuler_carte(args.carte):
                print(f"Retirée : {args.carte}")
                return 0
            print("Carte inconnue ou déjà terminée.", file=sys.stderr)
            return 1
        cartes = await registre.cartes()
        for c in cartes:
            preneur = f" pris par {c.preneur}" if c.preneur else ""
            competences = f" ; compétences {', '.join(c.competences)}" if c.competences else ""
            print(f"{c.id} [{c.etat.value}{preneur}] P{c.priorite} {c.projet} : {c.titre}"
                  f"{competences}")  # fmt: skip
        if not cartes:
            print("Kanban partagé vide.")
        return 0
    finally:
        registre.fermer()

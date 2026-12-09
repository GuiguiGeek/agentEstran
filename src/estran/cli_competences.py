"""Commande ``estran competences`` (étape 2.6, EF-CMPT, ADR 0030).

Le propriétaire liste, lit, ajoute (depuis un fichier Markdown), exporte, partage, retire et
restaure les compétences ; il accepte ou refuse celles que le curateur propose, en
corrigeant au besoin le Markdown avant de l'accepter (EF-CMPT-03). Le tableau de bord
(lot 5) passera par les mêmes classes.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from estran.interfaces.erreurs import ErreurEstran, ErreurPermanente
from estran.interfaces.types import (
    Competence,
    DestinationCuration,
    StatutCompetence,
    StatutValidation,
)

if TYPE_CHECKING:
    from estran.core.curation import Curation
    from estran.modules.competences import CompetencesSQLite
    from estran.modules.memoire import JournalCurationSQLite
    from estran.persistance import DossierDonnees

__all__ = ["ajouter_commandes", "executer"]


def ajouter_commandes(sous: Any) -> None:
    """Déclare ``competences`` dans l'analyseur principal."""
    competences = sous.add_parser("competences", help="Compétences des agents (EF-CMPT)")
    sc = competences.add_subparsers(dest="action", required=True)
    c = sc.add_parser("lister", help="Compétences visibles d'un agent")
    c.add_argument("--toutes", action="store_true", help="Inclure retirées et remplacées")
    c = sc.add_parser("voir", help="Afficher le Markdown d'une compétence")
    c.add_argument("nom")
    c.add_argument("--version", type=int)
    c = sc.add_parser("historique", help="Versions d'une compétence")
    c.add_argument("nom")
    c = sc.add_parser("ajouter", help="Ajouter ou mettre à jour depuis un fichier Markdown")
    c.add_argument("fichier", type=Path)
    c.add_argument("--nom", help="Nom (sinon celui de l'en-tête)")
    c.add_argument("--partager", action="store_true", help="Visible de tous les agents")
    c.add_argument(
        "--pour-agent", action="store_true",
        help="La réserver à l'agent --agent (sinon : compétence du propriétaire, visible de tous)",
    )  # fmt: skip
    c = sc.add_parser("exporter", help="Écrire chaque compétence active en <nom>.md")
    c.add_argument("dossier", type=Path)
    for nom, aide in (
        ("partager", "Rendre visible de tous les agents"),
        ("reserver", "Ne plus partager"),
        ("retirer", "Ne plus proposer aux boucles"),
        ("reactiver", "Remettre en service une compétence retirée"),
    ):
        c = sc.add_parser(nom, help=aide)
        c.add_argument("nom")
    c = sc.add_parser("restaurer", help="Remettre en service une ancienne version")
    c.add_argument("nom")
    c.add_argument("version", type=int)
    sc.add_parser("propositions", help="Compétences proposées par le curateur, en attente")
    c = sc.add_parser("accepter", help="Accepter une proposition du curateur")
    c.add_argument("id")
    c.add_argument("--fichier", type=Path, help="Markdown corrigé à enregistrer à la place")
    c.add_argument("--reponse", help="Commentaire du propriétaire")
    c = sc.add_parser("rejeter", help="Refuser une proposition du curateur")
    c.add_argument("id")
    c.add_argument("--reponse", help="Commentaire du propriétaire")
    for commande in sc.choices.values():
        commande.add_argument("--agent", default="principal", help="Agent concerné")
        commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
        commande.add_argument("--fichier-config", dest="fichier_config", type=Path,
                              default=Path("config/estran.yaml"))  # fmt: skip


def executer(
    args: argparse.Namespace, dossier_de: Callable[[argparse.Namespace], DossierDonnees]
) -> int:
    from estran.cli_memoire import _SansCurateur
    from estran.core.curation import Curation
    from estran.modules.competences import CompetencesSQLite
    from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
    from estran.persistance.installation import initialiser

    try:
        dossier = dossier_de(args)
        initialiser(dossier, [args.agent])
        chemin = dossier.agent_db(args.agent)
        magasin = CompetencesSQLite(dossier.commun_db)
        memoire, bible = MemoireSQLite(chemin), BibleSQLite(chemin)
        journal = JournalCurationSQLite(chemin)
        try:
            curation = Curation(
                _SansCurateur(), memoire, bible, journal, agent=args.agent,
                competences=magasin,
            )  # fmt: skip
            return asyncio.run(_executer(args, magasin, journal, curation))
        finally:
            for m in (magasin, memoire, bible, journal):
                m.fermer()
    except (ErreurEstran, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1


def _ligne(c: Competence) -> str:
    portee = "partagée" if c.partagee else (c.agent or "propriétaire")
    return f"{c.nom}\tv{c.version}\t{c.statut.value}\t{portee}\t{c.description}"


async def _executer(
    args: argparse.Namespace,
    magasin: CompetencesSQLite,
    journal: JournalCurationSQLite,
    curation: Curation,
) -> int:
    from estran.core.competences import lire_competence

    action = args.action
    if action == "lister":
        statuts = None if args.toutes else (StatutCompetence.ACTIVE,)
        for c in await magasin.lister(args.agent, statuts):
            print(_ligne(c))
    elif action == "voir":
        c = await magasin.lire(args.nom, args.version)
        if c is None:
            raise ErreurPermanente(f"Compétence introuvable : {args.nom}")
        sys.stdout.write(c.contenu)
    elif action == "historique":
        for c in await magasin.historique(args.nom):
            date = c.cree_le.strftime("%Y-%m-%d %H:%M") if c.cree_le else "?"
            print(f"v{c.version}\t{date}\t{c.statut.value}\t{c.origine}\t{c.id}")
    elif action == "ajouter":
        fichier = lire_competence(args.fichier.read_text(encoding="utf-8"), args.nom)
        c = await magasin.enregistrer(
            Competence(
                nom=fichier.nom, description=fichier.description, contenu=fichier.contenu,
                agent=args.agent if args.pour_agent else None, partagee=args.partager,
                origine="proprietaire",
            )
        )  # fmt: skip
        print(f"Compétence {c.nom} v{c.version} enregistrée.")
    elif action == "exporter":
        args.dossier.mkdir(parents=True, exist_ok=True)
        n = 0
        for c in await magasin.lister(None):
            (args.dossier / f"{c.nom}.md").write_text(c.contenu, encoding="utf-8", newline="\n")
            n += 1
        print(f"{n} compétence(s) exportée(s) dans {args.dossier}")
    elif action in ("partager", "reserver"):
        c = await magasin.modifier(args.nom, {"partagee": action == "partager"})
        print(_ligne(c))
    elif action in ("retirer", "reactiver"):
        statut = StatutCompetence.RETIREE if action == "retirer" else StatutCompetence.ACTIVE
        c = await magasin.modifier(args.nom, {"statut": statut})
        print(_ligne(c))
    elif action == "restaurer":
        ancienne = await magasin.lire(args.nom, args.version)
        if ancienne is None:
            raise ErreurPermanente(f"Version introuvable : {args.nom} v{args.version}")
        c = await magasin.enregistrer(
            ancienne.model_copy(
                update={"id": "", "origine": "proprietaire", "agent": None,
                        "sources": {"restauree_de": ancienne.id}}
            )
        )  # fmt: skip
        print(f"Compétence {c.nom} v{c.version} (copie de la v{args.version}) en service.")
    elif action == "propositions":
        for d in await journal.demandes(StatutValidation.EN_ATTENTE):
            if d.element.destination is DestinationCuration.COMPETENCE:
                premiere = d.element.justification or d.element.contenu.splitlines()[0]
                print(f"{d.id}\t{d.projet or '-'}\t{d.element.confiance:.2f}\t{premiere}")
    elif action == "accepter":
        contenu = args.fichier.read_text(encoding="utf-8") if args.fichier else None
        demande = await journal.lire_demande(args.id)
        if demande is None or demande.element.destination is not DestinationCuration.COMPETENCE:
            raise ErreurPermanente(f"Proposition de compétence introuvable : {args.id}")
        await curation.accepter(args.id, args.reponse, contenu=contenu)
        print(f"Proposition {args.id} acceptée.")
    elif action == "rejeter":
        await curation.rejeter(args.id, args.reponse)
        print(f"Proposition {args.id} refusée.")
    return 0

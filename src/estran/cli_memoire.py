"""Commandes ``estran memoire`` et ``estran bible`` (EF-MEM-07, EF-BIB-05, EF-BIB-06, EF-CUR-05).

Le propriétaire liste, cherche, modifie, supprime et exporte les souvenirs d'un agent ; il
traite la file de validation et annule une écriture du curateur ; il lit, exporte en Markdown
et annote la bible d'un projet. Le tableau de bord (lot 5) passera par les mêmes classes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from estran.interfaces.erreurs import ErreurEstran
from estran.interfaces.types import (
    ElementCuration,
    EntreeBible,
    EtageMemoire,
    NatureEntreeBible,
    NatureSouvenir,
    Souvenir,
    StatutSouvenir,
    StatutValidation,
)

if TYPE_CHECKING:
    from estran.core.curation import Curation
    from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
    from estran.persistance import DossierDonnees

__all__ = ["ajouter_commandes", "executer"]


def _communs(commande: argparse.ArgumentParser) -> None:
    commande.add_argument("--agent", default="principal", help="Agent propriétaire")
    commande.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    commande.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))


def ajouter_commandes(sous: Any) -> None:
    """Déclare ``memoire`` et ``bible`` dans l'analyseur principal."""
    memoire = sous.add_parser("memoire", help="Mémoire de l'agent et file de validation")
    sm = memoire.add_subparsers(dest="action", required=True)
    etages = [e.value for e in EtageMemoire]
    statuts = [s.value for s in StatutSouvenir]
    natures = [n.value for n in NatureSouvenir]

    c = sm.add_parser("lister", help="Lister les souvenirs")
    c.add_argument("--etage", choices=etages)
    c.add_argument("--projet")
    c.add_argument("--statut", choices=[*statuts, "tous"], default="actif")
    c.add_argument("--nature", choices=natures, help="lecon : leçons sans décroissance")
    c = sm.add_parser("chercher", help="Chercher dans tous les étages (texte et sens)")
    c.add_argument("requete")
    c.add_argument("--projet")
    c.add_argument("-k", type=int, default=10)
    c = sm.add_parser("ajouter", help="Ajouter un souvenir à la main")
    c.add_argument("contenu")
    c.add_argument("--etage", choices=etages, default=EtageMemoire.TRANSPROJET.value)
    c.add_argument("--projet")
    c.add_argument("--confiance", type=float, default=1.0)
    c.add_argument(
        "--nature", choices=natures, default=NatureSouvenir.FAIT.value,
        help="lecon : correction réutilisable, sans décroissance avec l'âge (ADR 0088)",
    )  # fmt: skip
    c = sm.add_parser("modifier", help="Modifier un souvenir")
    c.add_argument("id")
    c.add_argument("--contenu")
    c.add_argument("--confiance", type=float)
    c.add_argument("--statut", choices=statuts)
    c.add_argument("--nature", choices=natures)
    c = sm.add_parser("supprimer", help="Supprimer définitivement un souvenir")
    c.add_argument("id")
    c = sm.add_parser("exporter", help="Exporter tous les souvenirs en JSON Lines")
    c.add_argument("--sortie", type=Path, help="Fichier (sinon la sortie standard)")
    sm.add_parser("validations", help="File de validation en attente")
    for nom, aide in (("accepter", "Accepter une proposition"), ("rejeter", "La refuser")):
        c = sm.add_parser(nom, help=aide)
        c.add_argument("id")
        c.add_argument("--reponse", help="Commentaire du propriétaire")
    c = sm.add_parser("ecritures", help="Écritures récentes du curateur")
    c.add_argument("--boucle")
    c = sm.add_parser("annuler", help="Annuler une écriture du curateur")
    c.add_argument("id")
    for commande in sm.choices.values():
        _communs(commande)

    bible = sous.add_parser("bible", help="Bible des décisions et actions d'un projet")
    sb = bible.add_subparsers(dest="action", required=True)
    c = sb.add_parser("lister", help="Lister les entrées")
    c.add_argument("projet")
    c.add_argument("--nature", choices=[n.value for n in NatureEntreeBible])
    c = sb.add_parser("exporter", help="Exporter en Markdown")
    c.add_argument("projet")
    c.add_argument("--sortie", type=Path, help="Fichier (sinon la sortie standard)")
    c = sb.add_parser("decider", help="Consigner une décision du propriétaire")
    c.add_argument("projet")
    c.add_argument("enonce")
    c.add_argument("--justification", default="")
    c.add_argument("--alternative", action="append", default=[], help="Option écartée")
    c.add_argument("--remplace", help="Identifiant de la décision remplacée")
    c = sb.add_parser("annoter", help="Annoter ou corriger une entrée")
    c.add_argument("id")
    c.add_argument("note")
    c = sb.add_parser("annuler", help="Annuler une entrée (elle reste visible)")
    c.add_argument("id")
    c.add_argument("motif")
    for commande in sb.choices.values():
        _communs(commande)


def _afficher(objet: Any) -> None:
    print(json.dumps(objet, ensure_ascii=False, indent=1, default=str))


class _SansCurateur:
    """Les commandes du propriétaire ne rappellent jamais le modèle curateur."""

    async def proposer(
        self, delta: dict[str, Any], voisins: Sequence[dict[str, Any]] = ()
    ) -> list[ElementCuration]:
        raise ErreurEstran("Pas de modèle curateur dans la ligne de commande.")


def executer(
    args: argparse.Namespace, dossier_de: Callable[[argparse.Namespace], DossierDonnees]
) -> int:
    # Imports tardifs : la ligne de commande reste rapide pour les autres sous-commandes.
    from estran.core.curation import Curation
    from estran.modules.competences import CompetencesSQLite
    from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
    from estran.persistance.installation import initialiser

    try:
        dossier = dossier_de(args)
        initialiser(dossier, [args.agent])
        chemin = dossier.agent_db(args.agent)
        memoire, bible = MemoireSQLite(chemin), BibleSQLite(chemin)
        journal = JournalCurationSQLite(chemin)
        competences = CompetencesSQLite(dossier.commun_db)
        try:
            curation = Curation(
                _SansCurateur(), memoire, bible, journal, agent=args.agent,
                competences=competences,
            )  # fmt: skip
            if args.commande == "memoire":
                travail = _memoire(args, memoire, journal, curation)
            else:
                travail = _bible(args, bible)
            return asyncio.run(travail)
        finally:
            for magasin in (memoire, bible, journal, competences):
                magasin.fermer()
    except (ErreurEstran, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


def _vers_json(s: Souvenir) -> dict[str, Any]:
    return s.model_dump(mode="json", exclude_none=True)


async def _memoire(
    args: argparse.Namespace,
    memoire: MemoireSQLite,
    journal: JournalCurationSQLite,
    curation: Curation,
) -> int:
    action = args.action
    if action == "lister":
        statuts = None if args.statut == "tous" else [StatutSouvenir(args.statut)]
        etage = EtageMemoire(args.etage) if args.etage else None
        nature = NatureSouvenir(args.nature) if args.nature else None
        for s in await memoire.lister(etage, args.projet, statuts, nature=nature):
            print(f"{s.id}\t{s.etage.value}\t{s.nature.value}\t{s.projet or '-'}\t"
                  f"{s.statut.value}\t{s.confiance:.2f}\t{s.contenu}")  # fmt: skip
    elif action == "chercher":
        for t in await memoire.chercher(args.requete, projet=args.projet, k=args.k):
            s = t.souvenir
            print(f"{t.score:.2f}\t{s.id}\t{s.etage.value}\t{s.contenu}")
    elif action == "ajouter":
        etage = EtageMemoire(args.etage)
        cree = await memoire.ecrire(
            Souvenir(etage=etage, projet=args.projet, contenu=args.contenu,
                     nature=NatureSouvenir(args.nature), confiance=args.confiance,
                     sources=[{"type": "humain"}])
        )  # fmt: skip
        print(cree.id)
    elif action == "modifier":
        changements: dict[str, Any] = {}
        if args.contenu is not None:
            changements["contenu"] = args.contenu
        if args.confiance is not None:
            changements["confiance"] = args.confiance
        if args.statut is not None:
            changements["statut"] = args.statut
        if args.nature is not None:
            changements["nature"] = args.nature
        _afficher(_vers_json(await memoire.modifier(args.id, changements)))
    elif action == "supprimer":
        await memoire.supprimer(args.id)
        print(f"Souvenir {args.id} supprimé.")
    elif action == "exporter":
        lignes = "".join(
            json.dumps(_vers_json(s), ensure_ascii=False, sort_keys=True) + "\n"
            for s in await memoire.exporter()
        )
        if args.sortie:
            args.sortie.write_text(lignes, encoding="utf-8")
            print(f"Souvenirs exportés dans {args.sortie}")
        else:
            sys.stdout.write(lignes)
    elif action == "validations":
        for d in await journal.demandes(StatutValidation.EN_ATTENTE):
            e = d.element
            print(f"{d.id}\t{d.motif}\t{e.destination.value}\t{e.confiance:.2f}\t{e.contenu}")
            if d.concernees:
                print(f"\tcontredit : {', '.join(d.concernees)}")
    elif action == "accepter":
        await curation.accepter(args.id, args.reponse)
        print(f"Proposition {args.id} acceptée.")
    elif action == "rejeter":
        await curation.rejeter(args.id, args.reponse)
        print(f"Proposition {args.id} refusée.")
    elif action == "ecritures":
        for ec in await journal.ecritures(args.boucle):
            etat = "annulée" if ec.annulee else "en place"
            print(f"{ec.id}\t{ec.boucle or '-'}\t{ec.cible}\t{ec.operation}\t{ec.id_cible}\t{etat}")
    elif action == "annuler":
        await curation.annuler_ecriture(args.id)
        print(f"Écriture {args.id} annulée.")
    return 0


async def _bible(args: argparse.Namespace, bible: BibleSQLite) -> int:
    action = args.action
    if action == "lister":
        nature = NatureEntreeBible(args.nature) if args.nature else None
        for e in await bible.lister(args.projet, nature=nature):
            date = e.date.strftime("%Y-%m-%d %H:%M") if e.date else "?"
            print(f"{e.id}\t{date}\t{e.nature.value}\t{e.statut.value}\t{e.enonce}")
    elif action == "exporter":
        texte = await bible.exporter_markdown(args.projet)
        if args.sortie:
            args.sortie.write_text(texte, encoding="utf-8")
            print(f"Bible exportée dans {args.sortie}")
        else:
            sys.stdout.write(texte)
    elif action == "decider":
        entree = EntreeBible(
            projet=args.projet, enonce=args.enonce, justification=args.justification,
            alternatives=list(args.alternative), auteur="proprietaire",
        )  # fmt: skip
        if args.remplace:
            creee = await bible.remplacer(args.remplace, entree)
        else:
            creee = await bible.ajouter(entree)
        print(creee.id)
    elif action == "annoter":
        print((await bible.annoter(args.id, args.note, "proprietaire")).id)
    elif action == "annuler":
        print((await bible.annuler(args.id, args.motif, "proprietaire")).id)
    return 0

"""Commandes ``estran depot`` et ``estran migration`` (EF-VER-07, EF-MIG-01 à 05).

``estran depot`` relie le dépôt d'état à un dépôt GitHub privé ou à un dossier, l'envoie et
gère la clé de chiffrement (ADR 0041). ``estran migration`` récupère l'état d'une autre
machine, l'analyse, l'importe, et exporte une archive pour la désinstallation (ADR 0042).

Parcours type, sur la nouvelle machine ::

    estran migration cloner https://github.com/<compte>/etat-estran
    estran migration analyser
    estran migration importer --chemin "C:\\Users\\moi=/home/moi"
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

from estran.core.config import ConfigEstran, FrequenceSynchro, charger_config
from estran.interfaces.erreurs import ErreurConfiguration
from estran.modules.coffre import CoffreCompose, installer_coffre
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, initialiser, resoudre_racine
from estran.persistance.sauvegarde import PointsSauvegarde, VerrouInstance, VerrouPerime
from estran.persistance.sauvegarde.chiffrement import Chiffreur, ErreurChiffrement
from estran.persistance.sauvegarde.distant import ErreurDistant, PhraseRequise
from estran.persistance.sauvegarde.migration_machine import (
    ErreurMigration,
    MigrationMachine,
    exporter_archive,
    recuperer,
)
from estran.persistance.sauvegarde.reglages_distant import (
    LIBELLES,
    ReglagesDistant,
    delier,
    relier,
    resume,
    synchronisation,
)

__all__ = ["ajouter_analyseurs", "commande_depot", "commande_migration"]

#: Variables lues sans invite (installateur, scripts). Pas de préfixe ESTRAN_ : il est
#: réservé aux surcharges de estran.yaml. Le jeton se lit aussi sous le nom de son secret
#: (GITHUB_JETON_ETAT).
VARIABLE_JETON = "JETON_DEPOT_ESTRAN"
VARIABLE_PHRASE = "PHRASE_RECUPERATION_ESTRAN"


def _communs(p: argparse.ArgumentParser) -> None:
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))


class _AvecCommuns:
    """Ajoute --racine et --fichier à chaque action (placés avant ou après elle)."""

    def __init__(self, actions: Any) -> None:
        self._actions = actions

    def add_parser(self, *args: Any, **kwargs: Any) -> argparse.ArgumentParser:
        parser: argparse.ArgumentParser = self._actions.add_parser(*args, **kwargs)
        _communs(parser)
        return parser


def ajouter_analyseurs(sous: Any) -> None:
    depot = sous.add_parser("depot", help="Dépôt d'état distant : GitHub privé ou dossier")
    actions = _AvecCommuns(depot.add_subparsers(dest="action", required=True))
    r = actions.add_parser("relier", help="Relier le dépôt d'état à un distant")
    r.add_argument("url", help="https://github.com/<compte>/<dépôt> ou chemin d'un dossier")
    r.add_argument(
        "--frequence",
        choices=[f.value for f in FrequenceSynchro],
        default=FrequenceSynchro.QUOTIDIENNE.value,
    )
    r.add_argument("--sans-chiffrement", action="store_true", help="Envoyer en clair")
    r.add_argument("--sans-verification", action="store_true", help=argparse.SUPPRESS)
    actions.add_parser("etat", help="Distant relié, fréquence, dernier envoi")
    actions.add_parser("synchroniser", help="Envoyer maintenant")
    actions.add_parser("delier", help="Oublier le distant (rien n'est supprimé)")
    c = actions.add_parser("cle", help="Phrase de récupération de la clé de chiffrement")
    c.add_argument("--saisir", action="store_true", help="Saisir la phrase d'une autre machine")

    migration = sous.add_parser("migration", help="Migrer l'état d'une autre machine")
    actions = _AvecCommuns(migration.add_subparsers(dest="action", required=True))
    c = actions.add_parser("cloner", help="Récupérer un dépôt d'état (GitHub, dossier, .zip)")
    c.add_argument("source", help="Adresse https, dossier ou archive .zip d'export")
    a = actions.add_parser("analyser", help="Ce que l'import va faire, sans rien changer")
    a.add_argument("--point", help="Étiquette du point (sinon le plus récent)")
    a.add_argument("--json", action="store_true")
    i = actions.add_parser("importer", help="Importer le point dans cette installation")
    i.add_argument("--point", help="Étiquette du point (sinon le plus récent)")
    i.add_argument(
        "--chemin",
        action="append",
        default=[],
        metavar="ANCIEN=NOUVEAU",
        help="Réassocier un préfixe de chemin (répétable)",
    )
    i.add_argument(
        "--propositions", action="store_true", help="Accepter les réassociations proposées"
    )
    i.add_argument("--reprendre-verrous", action="store_true", help="Reprendre les verrous expirés")
    i.add_argument("--oui", action="store_true", help="Ne rien demander (secrets laissés vides)")
    i.add_argument("--sans-index", action="store_true", help="Ne pas reconstruire les index")
    e = actions.add_parser("exporter", help="Archive .zip complète (désinstallation, disque)")
    e.add_argument("--sortie", type=Path, required=True, help="Fichier .zip ou dossier")
    rp = actions.add_parser("reprendre", help="Reprendre ici le verrou expiré d'un agent")
    rp.add_argument("agent")
    rp.add_argument("--oui", action="store_true")


# --- contexte ---------------------------------------------------------------------------------


def _contexte(args: argparse.Namespace) -> tuple[ConfigEstran, DossierDonnees, CoffreCompose]:
    config = charger_config(args.fichier)
    racine = args.racine or resoudre_racine(config, PlateformeLocale())
    dossier = DossierDonnees(racine)
    dossier.creer()
    return config, dossier, installer_coffre(dossier.racine)


def _points(
    args: argparse.Namespace, config: ConfigEstran, dossier: DossierDonnees
) -> PointsSauvegarde:
    return PointsSauvegarde(dossier, dossier.depot_etat(config), dossier_config=args.fichier.parent)


def _demander_secret(question: str, variable: str) -> str | None:
    valeur = os.environ.get(variable)
    if valeur:
        return valeur
    if not sys.stdin.isatty():
        return None
    return getpass.getpass(question).strip() or None


def _confirmer(question: str) -> bool:
    try:
        return input(f"{question} [o/N] ").strip().lower() in {"o", "oui", "y", "yes"}
    except EOFError:
        return False


# --- estran depot ----------------------------------------------------------------------------


def commande_depot(args: argparse.Namespace) -> int:
    try:
        config, dossier, coffre = _contexte(args)
        depot = dossier.depot_etat(config)
        if args.action == "relier":
            jeton = None
            if args.url.startswith("https://"):
                jeton = _demander_secret("Jeton d'accès au dépôt : ", VARIABLE_JETON)
            liaison = relier(
                dossier.racine,
                config.depot_etat,
                coffre,
                url=args.url,
                jeton=jeton,
                frequence=FrequenceSynchro(args.frequence),
                chiffrement=not args.sans_chiffrement,
                verifier=not args.sans_verification,
            )
            cible = liaison.depot_github or liaison.reglages.url
            print(f"Dépôt d'état relié à {cible}, envoi {LIBELLES[liaison.reglages.frequence]}.")
            print(f"Secrets rangés dans : {coffre.emplacement}.")
            if liaison.phrase:
                print(
                    "\nPhrase de récupération de la clé de chiffrement : notez-la hors de cette "
                    "machine. Sans elle, l'état envoyé ne peut pas être restauré ailleurs.\n"
                )
                print(f"    {liaison.phrase}\n")
            return 0
        if args.action == "etat":
            print(json.dumps(resume(dossier.racine, depot, config.depot_etat, coffre), indent=2,
                             ensure_ascii=False))  # fmt: skip
            return 0
        if args.action == "synchroniser":
            synchro = synchronisation(dossier.racine, depot, config.depot_etat, coffre)
            if synchro is None:
                print("Aucun dépôt distant relié : « estran depot relier URL ».", file=sys.stderr)
                return 1
            bilan = synchro.pousser()
            if bilan.deja_a_jour:
                print("Le distant est déjà à jour.")
            else:
                print(
                    f"Envoyé : {bilan.references} référence(s), {bilan.objets_lfs} objet(s) LFS "
                    f"({bilan.octets_lfs} octets){', chiffré' if bilan.chiffre else ''}."
                )
            return 0
        if args.action == "delier":
            delier(dossier.racine, config.depot_etat)
            print("Distant oublié ; le jeton et la clé restent dans le coffre.")
            return 0
        # cle
        reglages = ReglagesDistant.charger(dossier.racine, config.depot_etat)
        if args.saisir:
            phrase = _demander_secret("Phrase de récupération : ", VARIABLE_PHRASE)
            if not phrase:
                print("Aucune phrase saisie.", file=sys.stderr)
                return 1
            chiffreur = Chiffreur.depuis_phrase(phrase)
            coffre.ecrire(reglages.secret_cle, chiffreur.cle_texte())
            print(f"Clé enregistrée (empreinte {chiffreur.empreinte()}).")
            return 0
        valeur = coffre.lire(reglages.secret_cle)
        if valeur is None:
            print("Aucune clé de chiffrement dans le coffre.", file=sys.stderr)
            return 1
        print(Chiffreur.depuis_cle_texte(valeur).phrase())
        return 0
    except (ErreurConfiguration, ErreurDistant, ErreurChiffrement, PermissionError) as exc:
        print(exc, file=sys.stderr)
        return 1


# --- estran migration ------------------------------------------------------------------------


def _afficher_analyse(analyse: Any) -> None:
    origine = analyse.machine_origine
    print(f"Point : {analyse.point} ({analyse.cree_le})")
    print(f"Créé par Estran {analyse.version_estran or '?'} sur {origine.get('nom', '?')} "
          f"({origine.get('systeme', '?')}), format {analyse.format}")  # fmt: skip
    print(f"Agents : {', '.join(analyse.agents) or 'aucun'}")
    for secret in analyse.secrets:
        etat = "présent" if secret.present else "MANQUANT"
        print(f"Secret {secret.nom} : {etat} ({', '.join(secret.fichiers)})")
    for chemin in analyse.chemins:
        cible = chemin.proposition or "à choisir"
        print(f"Chemin introuvable ici : {chemin.ancien}  →  {cible}")
        for occurrence in chemin.occurrences[:5]:
            print(f"    {occurrence}")
    for verrou in analyse.verrous_actifs:
        print(f"Verrou ACTIF : {verrou.agent} tourne sur {verrou.machine_nom} "
              f"jusqu'au {verrou.echeance:%Y-%m-%d %H:%M} UTC")  # fmt: skip
    for verrou in analyse.verrous_perimes:
        print(f"Verrou expiré : {verrou.agent} ({verrou.machine_nom}) — à reprendre")


def commande_migration(args: argparse.Namespace) -> int:
    try:
        config, dossier, coffre = _contexte(args)
        points = _points(args, config, dossier)
        if args.action == "cloner":
            return _cloner(args, config, dossier, coffre)
        if args.action == "exporter":
            initialiser(dossier, [])
            chemin = exporter_archive(points, args.sortie)
            print("Archive d'export écrite (sans aucun secret) :")
            print(chemin)
            return 0
        if args.action == "reprendre":
            verrou = VerrouInstance(points.chemin_depot, args.agent, points.machine)
            try:
                verrou.acquerir()
            except VerrouPerime as exc:
                print(exc)
                if not (args.oui or _confirmer("L'ancienne instance est-elle bien arrêtée ?")):
                    return 1
                verrou.acquerir(reprendre_perime=True)
            print(f"Verrou de {args.agent} pris par cette machine ({points.machine.nom}).")
            return 0
        migration = MigrationMachine(points, coffre)
        if args.action == "analyser":
            analyse = migration.analyser(args.point)
            if args.json:
                print(json.dumps(analyse.en_dict(), indent=2, ensure_ascii=False))
            else:
                _afficher_analyse(analyse)
            return 0
        return _importer(args, migration, dossier)
    except (
        ErreurConfiguration,
        ErreurDistant,
        ErreurChiffrement,
        ErreurMigration,
        PermissionError,
    ) as exc:
        print(exc, file=sys.stderr)
        return 1


def _cloner(
    args: argparse.Namespace, config: ConfigEstran, dossier: DossierDonnees, coffre: CoffreCompose
) -> int:
    destination = dossier.depot_etat(config)
    jeton = None
    if args.source.startswith("https://"):
        jeton = _demander_secret("Jeton d'accès au dépôt (vide si public) : ", VARIABLE_JETON)
    reglages = ReglagesDistant.charger(dossier.racine, config.depot_etat)
    chiffreur = None
    cle = coffre.lire(reglages.secret_cle)
    if cle:
        chiffreur = Chiffreur.depuis_cle_texte(cle)
    try:
        bilan = recuperer(args.source, destination, jeton=jeton, chiffreur=chiffreur)
    except PhraseRequise:
        phrase = _demander_secret("Phrase de récupération : ", VARIABLE_PHRASE)
        if not phrase:
            raise
        chiffreur = Chiffreur.depuis_phrase(phrase)
        bilan = recuperer(args.source, destination, jeton=jeton, chiffreur=chiffreur)
        coffre.ecrire(reglages.secret_cle, chiffreur.cle_texte())
    if jeton:
        coffre.ecrire(reglages.secret_jeton, jeton)
    print(f"Dépôt d'état récupéré dans {bilan.chemin} : {bilan.references} référence(s), "
          f"{bilan.objets_lfs} objet(s) LFS{', déchiffré' if bilan.chiffre else ''}.")  # fmt: skip
    print("Suite : « estran migration analyser », puis « estran migration importer ».")
    return 0


def _importer(
    args: argparse.Namespace, migration: MigrationMachine, dossier: DossierDonnees
) -> int:
    analyse = migration.analyser(args.point)
    _afficher_analyse(analyse)
    reassociations: dict[str, str] = {}
    if args.propositions:
        reassociations |= {c.ancien: c.proposition for c in analyse.chemins if c.proposition}
    for paire in args.chemin:
        ancien, separateur, nouveau = paire.partition("=")
        if not separateur or not ancien or not nouveau:
            print(f"Réassociation invalide : {paire!r} (attendu ANCIEN=NOUVEAU)", file=sys.stderr)
            return 1
        reassociations[ancien] = nouveau
    secrets: dict[str, str] = {}
    if not args.oui:
        for nom in analyse.secrets_manquants:
            valeur = _demander_secret(
                f"Valeur du secret {nom} (vide pour plus tard) : ", nom.upper()
            )
            if valeur:
                secrets[nom] = valeur
        if not _confirmer("Importer ce point dans cette installation ?"):
            print("Import annulé ; rien n'a changé.")
            return 1
    rapport = migration.importer(
        analyse.point,
        reassociations=reassociations,
        secrets=secrets,
        reprendre_verrous_perimes=args.reprendre_verrous,
    )
    controles = rapport.restauration.controles
    print(f"Import terminé : {len(rapport.analyse.agents)} agent(s), "
          f"{len(controles)} fichier(s) contrôlé(s) par réexport, intégrité vérifiée.")  # fmt: skip
    if rapport.chemins_reassocies:
        print(f"Chemins réassociés dans : {', '.join(rapport.fichiers_config_modifies) or '-'} ; "
              f"projets mis à jour : {rapport.projets_modifies}.")  # fmt: skip
    for remarque in rapport.remarques:
        print(remarque)
    for action in rapport.restauration.actions_a_verifier:
        print(f"Action externe à vérifier avant reprise : {action}")
    if args.sans_index:
        print("Index non reconstruits : « estran rag reconstruire --tous » plus tard.")
        return 0
    import asyncio

    from estran.modules.rag.sources import reconstruire

    bilan = asyncio.run(
        reconstruire(
            dossier.racine,
            args.fichier.parent,
            dossier.agents_existants(),
            signaler=lambda texte: print(texte, flush=True),
        )
    )
    for erreur in bilan.erreurs:
        print(f"Index : {erreur}", file=sys.stderr)
    return 0

"""Commande ``estran donnees emplacement`` et déplacements au lancement (ADR 0078).

- ``estran donnees emplacement`` : dossier actuel, dossier par défaut, demande en attente,
  dernier déplacement ;
- ``--deplacer CIBLE`` : déplace tout de suite si Estran est arrêté, sinon note la demande
  (appliquée au prochain lancement) ;
- ``--annuler`` : retire la demande en attente ;
- ``--oublier`` : oublie l'emplacement choisi (retour au dossier par défaut), par exemple
  quand le disque qui le portait a disparu. Rien n'est supprimé.

``avant_lancement`` est appelé par les processus longs (superviseur, interface, assistant) et
par ``estran bureau preparer`` : il suit le pointeur d'un ancien dossier courant et exécute
une demande en attente avant que la moindre base soit ouverte.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme import emplacement as em

__all__ = [
    "ajouter_options",
    "avant_lancement",
    "code_de_sortie",
    "commande_emplacement",
]


def ajouter_options(sous_donnees: Any) -> None:
    p = sous_donnees.add_parser(
        "emplacement", help="Où sont les données ; les déplacer vers un autre dossier ou disque"
    )
    groupe = p.add_mutually_exclusive_group()
    groupe.add_argument("--deplacer", metavar="DOSSIER", help="Nouveau dossier, ex. D:\\Estran")
    groupe.add_argument("--annuler", action="store_true", help="Annuler la demande en attente")
    groupe.add_argument(
        "--oublier",
        action="store_true",
        help="Revenir au dossier par défaut sans rien déplacer (disque disparu)",
    )
    p.add_argument("--json", action="store_true", help="Sortie JSON")


def avant_lancement(plateforme: PlateformeLocale | None = None) -> em.ResultatDeplacement | None:
    """Suivre le pointeur du dossier courant, puis exécuter une demande de déplacement."""
    plateforme = plateforme or PlateformeLocale()
    courant = Path.cwd()
    suivi = em.suivre_pointeur(courant)
    if suivi != courant:
        os.chdir(suivi)
    defaut = plateforme.dossier_donnees_defaut()
    actuel = plateforme.dossier_donnees()
    resultat = em.appliquer_demande(defaut, actuel)
    if resultat is not None:
        print(resultat.message, file=sys.stderr)
        if resultat.ok and Path.cwd() == Path(resultat.source):
            os.chdir(resultat.cible)
    return resultat


def code_de_sortie(code: int, plateforme: PlateformeLocale | None = None) -> int:
    """Code de sortie d'un processus long : ``CODE_REDEMARRAGE`` si un déplacement attend."""
    plateforme = plateforme or PlateformeLocale()
    if em.demande_en_attente(plateforme.dossier_donnees_defaut()) is not None:
        return em.CODE_REDEMARRAGE
    return code


def etat(plateforme: PlateformeLocale) -> dict[str, Any]:
    defaut = plateforme.dossier_donnees_defaut()
    actuel = plateforme.dossier_donnees()
    return {
        "dossier": str(actuel),
        "defaut": str(defaut),
        "choisi": actuel != defaut,
        "existe": actuel.is_dir(),
        "demande": em.demande_en_attente(defaut),
        "dernier": em.dernier_resultat(defaut),
    }


def _estran_tourne(racine: Path) -> bool:
    from estran.modules.superviseur.verrou import VerrouOccupe, VerrouSuperviseur

    if not racine.is_dir():
        return False
    verrou = VerrouSuperviseur(racine / "superviseur.lock")
    try:
        verrou.acquerir()
    except VerrouOccupe:
        return True
    verrou.liberer()
    return False


def commande_emplacement(args: argparse.Namespace) -> int:
    plateforme = PlateformeLocale()
    defaut = plateforme.dossier_donnees_defaut()
    actuel = plateforme.dossier_donnees()
    if args.annuler:
        print("Demande annulée." if em.annuler_demande(defaut) else "Aucune demande en attente.")
        return 0
    if args.oublier:
        em.retirer_pointeur(defaut)
        print(f"Emplacement oublié : Estran utilisera {defaut}. {actuel} n'a pas été touché.")
        return 0
    if args.deplacer:
        try:
            cible = em.normaliser_cible(args.deplacer)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        verification = em.verifier_cible(actuel, cible, defaut)
        if not verification.ok:
            print("\n".join(verification.erreurs), file=sys.stderr)
            return 1
        if _estran_tourne(actuel):
            em.demander_deplacement(defaut, actuel, cible)
            print(f"Estran tourne : le déplacement vers {cible} se fera à son prochain lancement.")
            return 0

        def afficher(octets: int, total: int) -> None:
            if total:
                print(f"\r{octets * 100 // total:3d} %", end="", file=sys.stderr, flush=True)

        resultat = em.deplacer(actuel, cible, defaut, progression=afficher)
        print(file=sys.stderr)
        print(resultat.message, file=sys.stdout if resultat.ok else sys.stderr)
        return 0 if resultat.ok else 1
    infos = etat(plateforme)
    if args.json:
        print(json.dumps(infos, indent=2, ensure_ascii=False))
        return 0
    print(f"Données : {infos['dossier']}" + ("" if infos["existe"] else " (introuvable)"))
    if infos["choisi"]:
        print(f"Dossier par défaut : {infos['defaut']} (ne contient que le pointeur)")
    if infos["demande"]:
        print(f"Déplacement en attente vers {infos['demande'].get('cible')}")
    if infos["dernier"]:
        dernier = infos["dernier"]
        print(f"Dernier déplacement ({dernier.get('le')}) : {dernier.get('message')}")
    return 0

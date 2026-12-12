"""Commande ``estran bureau`` : ce dont l'application de bureau a besoin (ADR 0044, 0045).

- ``preparer`` : au lancement de l'application, crée ``<dossier de données>/config/`` à partir
  de la configuration par défaut livrée avec le cœur (sans jamais écraser un fichier existant),
  puis affiche en JSON les chemins que l'application surveille (racine, ``interface.json``,
  ``bureau.jeton``, journal). Le cœur est ensuite lancé avec ce dossier comme dossier courant :
  les chemins par défaut ``config/*.yaml`` et ``.env`` y désignent ces fichiers.
- ``exporter --dossier D`` : export des données avant une désinstallation (EF-INS-08), par
  l'archive de ``estran migration exporter`` (ADR 0042), réimportable sur une autre machine ;
  à défaut (données jamais initialisées, dépôt d'état illisible), par un zip de la racine.
  Le chemin de l'archive est imprimé sur la dernière ligne.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from estran import __version__
from estran.core.config import charger_config
from estran.interfaces.erreurs import ErreurEstran
from estran.modules.plateforme import PlateformeLocale
from estran.persistance import DossierDonnees, resoudre_racine

__all__ = [
    "ajouter_analyseur",
    "commande_bureau",
    "config_par_defaut",
    "exporter",
    "preparer",
]

#: Fichiers du dossier de données jamais mis dans une archive d'export : ils ne valent que
#: pour le processus en cours (adresse, jeton, verrous).
EXCLUS_EXPORT = frozenset({"interface.json", "bureau.jeton", "superviseur.json"})


def config_par_defaut() -> Path:
    """Configuration livrée : dans l'exécutable gelé (PyInstaller), sinon ``config/`` du dépôt."""
    gele = getattr(sys, "_MEIPASS", None)
    if gele:
        return Path(gele) / "config_defaut"
    return Path(__file__).resolve().parents[2] / "config"


def ajouter_analyseur(sous: Any) -> None:
    p = sous.add_parser("bureau", help="Services de l'application de bureau")
    actions = p.add_subparsers(dest="action", required=True)
    preparer_ = actions.add_parser(
        "preparer", help="Créer la configuration par défaut et afficher les chemins (JSON)"
    )
    preparer_.add_argument(
        "--dossier", type=Path, help="Dossier de configuration (sinon dossier de données)"
    )
    preparer_.add_argument("--modeles", type=Path, help="Configuration par défaut à copier")
    exporter_ = actions.add_parser("exporter", help="Exporter les données avant désinstallation")
    exporter_.add_argument("--dossier", type=Path, required=True, help="Où écrire l'archive")
    exporter_.add_argument("--fichier", type=Path, help="estran.yaml (sinon celui du bureau)")
    exporter_.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")


def _dossier_bureau() -> Path:
    """Dossier de données ; erreur claire si l'emplacement choisi a disparu (ADR 0077)."""
    plateforme = PlateformeLocale()
    dossier = plateforme.dossier_donnees()
    if dossier != plateforme.dossier_donnees_defaut() and not dossier.is_dir():
        raise FileNotFoundError(
            f"Le dossier de données {dossier} est introuvable. Rebranchez le disque qui le "
            "porte, puis relancez Estran. Pour repartir du dossier par défaut sans ces "
            "données : « estran-coeur donnees emplacement --oublier »."
        )
    return dossier


def preparer(dossier: Path, modeles: Path) -> dict[str, Any]:
    """Copie la configuration manquante et résout les chemins de l'installation."""
    cible = dossier / "config"
    cible.mkdir(parents=True, exist_ok=True)
    copies = []
    for modele in sorted(modeles.glob("*.yaml")):
        destination = cible / modele.name
        if not destination.exists():
            shutil.copyfile(modele, destination)
            copies.append(modele.name)
    config = charger_config(cible / "estran.yaml", fichier_env=dossier / ".env")
    racine = resoudre_racine(config, PlateformeLocale())
    if not racine.is_absolute():
        racine = dossier / racine
    from estran.modules.superviseur.service import NOM_JOURNAL

    return {
        "version": __version__,
        "dossier": str(dossier),
        "config": str(cible),
        "racine": str(racine),
        "interface": str(racine / "interface.json"),
        "jeton": str(racine / "bureau.jeton"),
        "journal": str(racine / NOM_JOURNAL),
        "copies": copies,
    }


def _fichier_config(args: argparse.Namespace) -> Path:
    if args.fichier is not None:
        return Path(args.fichier)
    local = Path("config/estran.yaml")
    if local.is_file():
        return local
    return PlateformeLocale().dossier_donnees() / "config" / "estran.yaml"


def exporter(fichier: Path, racine: Path | None, sortie: Path) -> Path:
    """Archive d'export : celle de la migration entre machines, sinon un zip de la racine."""
    config = charger_config(fichier) if fichier.is_file() else None
    if racine is None:
        if config is None:
            racine = PlateformeLocale().dossier_donnees()
        else:
            racine = resoudre_racine(config, PlateformeLocale())
    dossier = DossierDonnees(racine)
    if not racine.is_dir():
        raise FileNotFoundError(f"Aucune donnée à exporter dans {racine}")
    sortie.mkdir(parents=True, exist_ok=True)
    if config is not None and dossier.commun_db.is_file():
        try:
            # Import ici : dulwich et Alembic restent hors des processus d'agents (ADR 0052).
            from estran.persistance.sauvegarde import PointsSauvegarde
            from estran.persistance.sauvegarde.migration_machine import exporter_archive

            depot = dossier.depot_etat(config)
            points = PointsSauvegarde(dossier, depot, dossier_config=fichier.parent)
            return Path(exporter_archive(points, sortie))
        except Exception as exc:  # dépôt verrouillé, secret détecté… : on garde une archive
            print(f"Export de migration impossible ({exc}) : archive brute.", file=sys.stderr)
    return _archive_brute(racine, sortie)


def _archive_brute(racine: Path, sortie: Path) -> Path:
    import zipfile

    nom = f"estran-donnees-{datetime.now():%Y%m%d-%H%M%S}.zip"
    archive = sortie / nom
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for chemin in sorted(racine.rglob("*")):
            if not chemin.is_file() or chemin.name in EXCLUS_EXPORT:
                continue
            if chemin.suffix in (".lock", ".tmp") or chemin.resolve() == archive.resolve():
                continue
            zf.write(chemin, Path("estran") / chemin.relative_to(racine))
    return archive


def commande_bureau(args: argparse.Namespace) -> int:
    try:
        if args.action == "preparer":
            if args.dossier is None:
                # Déplacement demandé dans les paramètres : avant que le cœur ouvre ses bases.
                from estran.cli_emplacement import avant_lancement

                avant_lancement()
            dossier = args.dossier or _dossier_bureau()
            modeles = args.modeles or config_par_defaut()
            print(json.dumps(preparer(Path(dossier), Path(modeles)), ensure_ascii=False))
            return 0
        archive = exporter(_fichier_config(args), args.racine, Path(args.dossier))
    except (ErreurEstran, OSError) as exc:
        print(f"Échec : {exc}", file=sys.stderr)
        return 1
    print(f"Données exportées dans :\n{archive}")
    return 0

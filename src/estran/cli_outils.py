"""Commande ``estran outils`` : catalogue, bac à sable et serveurs MCP (étape 4.5).

- ``verifier`` : valide ``outils.yaml`` ;
- ``schema`` : schéma JSON publié de ``outils.yaml`` (ET-CFG-01) ;
- ``lister`` : catalogue des outils (catégories, plateformes, origine, disponibilité) ;
- ``bac`` : mécanismes d'isolation disponibles et choisi ; ``--essai`` lance une commande
  dans le bac et vérifie que le réseau et les fichiers de la machine sont hors d'atteinte ;
- ``mcp [serveur]`` : démarre les serveurs MCP et montre les outils exposés et ignorés.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from estran.core.bac_a_sable import choisir_mecanisme
from estran.core.outils import ConfigOutils, charger_config_outils
from estran.interfaces.erreurs import ErreurEstran

__all__ = ["ajouter_analyseur", "commande_outils"]

#: Programme d'essai : il doit voir son dossier de travail, ni le réseau ni un fichier témoin
#: créé hors du bac.
ESSAI = """
import os, socket, sys
ok = True
try:
    socket.create_connection(("example.org", 443), timeout=3)
    print("réseau : JOIGNABLE (attendu : coupé)"); ok = False
except OSError:
    print("réseau : coupé")
if os.path.exists(os.environ["ESTRAN_TEMOIN"]):
    print("fichiers de la machine : VISIBLES (attendu : cachés)"); ok = False
else:
    print("fichiers de la machine : cachés")
open("essai.txt", "w").write("ok")
print("écriture dans le dossier de travail : ok")
sys.exit(0 if ok else 3)
"""


def ajouter_analyseur(sous: Any) -> None:
    outils = sous.add_parser("outils", help="Outils, bac à sable et serveurs MCP")
    outils.add_argument("--outils", type=Path, default=Path("config/outils.yaml"))
    actions = outils.add_subparsers(dest="action", required=True)
    actions.add_parser("verifier", help="Valider outils.yaml")
    actions.add_parser("schema", help="Afficher le schéma JSON de outils.yaml")
    lister = actions.add_parser("lister", help="Catalogue des outils")
    lister.add_argument("--json", action="store_true", help="Sortie JSON")
    bac = actions.add_parser("bac", help="Bac à sable : mécanismes disponibles")
    bac.add_argument("--essai", action="store_true", help="Exécuter une commande d'essai")
    mcp = actions.add_parser("mcp", help="Démarrer les serveurs MCP et lister leurs outils")
    mcp.add_argument("serveur", nargs="?", help="Un seul serveur (sinon tous)")


def commande_outils(args: argparse.Namespace) -> int:
    try:
        if args.action == "schema":
            print(json.dumps(ConfigOutils.model_json_schema(), indent=2, ensure_ascii=False))
            return 0
        config = charger_config_outils(args.outils)
        if args.action == "verifier":
            print(f"Configuration des outils valide : {args.outils}")
            print(
                f"{len(config.dossiers)} dossier(s) général(aux), {len(config.projets)} "
                f"projet(s), {len(config.mcp)} serveur(s) MCP, bac à sable : "
                f"{config.bac_a_sable.mecanisme}."
            )
            return 0
        if args.action == "lister":
            return _lister(config, args.json)
        if args.action == "bac":
            return asyncio.run(_bac(config, args.essai))
        if args.action == "mcp":
            return asyncio.run(_mcp(config, args.serveur))
    except ErreurEstran as exc:
        print(exc, file=sys.stderr)
        return 1
    return 2


def _lister(config: ConfigOutils, en_json: bool) -> int:
    from estran.modules.bac_a_sable import BacRestreint
    from estran.modules.outils import RessourcesOutils, construire_catalogue
    from estran.modules.plateforme import detecter_systeme

    with tempfile.TemporaryDirectory() as dossier:
        ressources = RessourcesOutils(
            agent="catalogue",
            dossier_agent=Path(dossier),
            config=lambda: config,
            systeme=detecter_systeme(),
            # Ressources factices : on montre tout ce qu'Estran sait faire ici.
            bac=BacRestreint(Path(dossier)),
            kanban=_Factice(),  # type: ignore[arg-type]
            canal=_Factice(),  # type: ignore[arg-type]
            rag=lambda: _Factice(),  # type: ignore[arg-type, return-value]
            bus=_Factice(),  # type: ignore[arg-type]
        )
        fiches = construire_catalogue(ressources).fiches()
    if en_json:
        print(json.dumps([f.__dict__ for f in fiches], indent=2, ensure_ascii=False))
        return 0
    for f in fiches:
        etat = "✓" if f.disponible else "✗"
        print(f"{etat} {f.nom:24} {', '.join(f.categories):28} {f.origine}")
        if f.raison:
            print(f"    {f.raison}")
    print("\nOutils ajoutés par l'agent : rappel (mémoire et bible) et ceux des serveurs MCP "
          "(estran outils mcp). Permissions et approbations : politique.yaml.")  # fmt: skip
    return 0


class _Factice:
    nom = "factice"


async def _bac(config: ConfigOutils, essai: bool) -> int:
    from estran.modules.bac_a_sable import creer_bac_a_sable, detecter_mecanismes
    from estran.modules.plateforme import detecter_systeme

    systeme = detecter_systeme()
    disponibles = detecter_mecanismes(systeme)
    print(f"Plateforme : {systeme}")
    print("Mécanismes disponibles : " + ", ".join(disponibles))
    choisi = choisir_mecanisme(disponibles, config.bac_a_sable.mecanisme)
    print(f"Mécanisme choisi : {choisi.value}" + (
        "" if choisi.isolation_forte
        else " (sans isolation forte : chaque exécution demandera votre accord ; installer "
             "Podman ou Docker, ou bubblewrap sous Linux)"
    ))  # fmt: skip
    if not essai:
        return 0
    with tempfile.TemporaryDirectory() as dossier, tempfile.TemporaryDirectory() as hors:
        temoin = Path(hors) / "temoin.txt"
        temoin.write_text("hors du bac", encoding="utf-8")
        bac = creer_bac_a_sable(config.bac_a_sable, Path(dossier), systeme, disponibles)
        id_bac = await bac.preparer({"env": {"ESTRAN_TEMOIN": str(temoin)}})
        try:
            resultat = await bac.executer(id_bac, ["python3", "-c", ESSAI])
            ecrit = await bac.recuperer(id_bac, "essai.txt")
        finally:
            await bac.detruire(id_bac)
    print(resultat["sortie"].rstrip())
    if resultat["erreurs"]:
        print(resultat["erreurs"].rstrip(), file=sys.stderr)
    reussi = resultat["code"] == 0 and ecrit == b"ok"
    print(f"Essai {'réussi' if reussi else 'échoué'} en {resultat['duree_s']} s.")
    if not choisi.isolation_forte:
        print("Mode restreint : le réseau et les fichiers de la machine restent accessibles.")
        return 0
    return 0 if reussi else 3


async def _mcp(config: ConfigOutils, seul: str | None) -> int:
    from estran.modules.modeles.fournisseur_litellm import secret_depuis_environnement
    from estran.modules.outils.mcp import demarrer_serveurs_mcp

    serveurs = {n: s for n, s in config.mcp.items() if seul is None or n == seul}
    if not serveurs:
        print("Aucun serveur MCP configuré" + (f" sous le nom {seul}" if seul else "") + ".")
        return 1 if seul else 0
    connexions, outils, erreurs = await demarrer_serveurs_mcp(serveurs, secret_depuis_environnement)
    try:
        for nom, erreur in erreurs.items():
            print(f"✗ {nom} : {erreur}")
        for connexion in connexions:
            exposes = [o for o in outils if o.decrire()["origine"] == f"mcp:{connexion.nom}"]
            print(f"✓ {connexion.nom} : {len(exposes)} outil(s) exposé(s)")
            for outil in exposes:
                d = outil.decrire()
                print(f"    {d['nom']:40} {', '.join(d['categories'])}")
    finally:
        for connexion in connexions:
            await connexion.arreter()
    return 1 if erreurs else 0

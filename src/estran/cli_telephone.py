"""Commande ``estran telephone`` : accès depuis le téléphone par Tailscale (ADR 0097).

- ``estran telephone etat`` : étapes (Tailscale installé, machine connectée, HTTPS, mot de
  passe, publication) et adresse publiée, avec son QR code dans le terminal ;
- ``estran telephone connecter`` : lien de connexion de la machine au tailnet (et QR code) ;
- ``estran telephone activer [--port N]`` : publie l'interface en HTTPS dans le tailnet
  (``tailscale serve``, jamais ``funnel``) ; le port est lu dans ``<racine>/interface.json``
  si Estran tourne ;
- ``estran telephone retirer`` : retire la publication d'Estran, et seulement elle.

Pour une machine sans écran : la même chose que la page « Accès depuis le téléphone ».
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

__all__ = ["ajouter_parseur", "commande_telephone"]

LIBELLES = {
    "installer": "Tailscale installé",
    "connecter": "Machine connectée au tailnet",
    "https": "Certificats HTTPS du tailnet",
    "securite": "Interface protégée par mot de passe",
    "publier": "Interface publiée dans le tailnet",
}


def ajouter_parseur(sous: Any) -> None:
    p = sous.add_parser(
        "telephone", help="Accès depuis le téléphone par Tailscale (HTTPS, tailnet seulement)"
    )
    p.add_argument("action", choices=["etat", "connecter", "activer", "retirer"])
    p.add_argument("--racine", type=Path, help="Dossier de données (sinon config)")
    p.add_argument("--fichier", type=Path, default=Path("config/estran.yaml"))
    p.add_argument("--port", type=int, help="Port local de l'interface (sinon interface.json)")
    p.add_argument("--json", action="store_true", help="Sortie JSON")


def _port_courant(racine: Path) -> int | None:
    from estran.api import NOM_ADRESSE

    try:
        contenu = json.loads((racine / NOM_ADRESSE).read_text(encoding="utf-8"))
        return urlsplit(str(contenu["url"])).port
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _qr_terminal(texte: str) -> None:
    import segno

    segno.make(texte, error="m").terminal(compact=True)


def commande_telephone(args: argparse.Namespace) -> int:
    from estran.api.authentification import gardien_pour
    from estran.core.config import charger_config
    from estran.interfaces.erreurs import ErreurConfiguration
    from estran.modules.plateforme import PlateformeLocale
    from estran.modules.plateforme.tailscale import AccesTelephone, ErreurTailscale
    from estran.persistance import resoudre_racine

    try:
        config = charger_config(args.fichier)
        racine = args.racine or resoudre_racine(config, PlateformeLocale())
    except ErreurConfiguration as exc:
        print(exc, file=sys.stderr)
        return 1
    gardien = gardien_pour(config.api, racine)
    if gardien is None:
        refus: str | None = "L'authentification est désactivée (api.authentification: false)."
    elif not gardien.configure:
        refus = "Aucun mot de passe : créez-le d'abord (estran interface --mot-de-passe)."
    else:
        refus = None
    acces = AccesTelephone(racine, comptes=config.api.telephone_comptes)
    port = args.port or _port_courant(racine)

    try:
        if args.action == "etat":
            etat = acces.etat(port, refus)
            if args.json:
                print(json.dumps(etat, ensure_ascii=False, indent=2))
                return 0
            for etape in etat["etapes"]:
                print(f"[{'x' if etape['fait'] else ' '}] {LIBELLES[etape['id']]}")
            ts = etat["tailscale"]
            if ts["etat"] == "absent":
                print(f"Installez Tailscale : {etat['liens']['telechargement']}")
            elif ts["etat"] != "actif":
                print("Connectez la machine : estran telephone connecter")
            elif not ts["https"]:
                print(f"Activez MagicDNS et « HTTPS Certificates » : {etat['liens']['admin_dns']}")
            if refus:
                print(refus)
            publication = etat["publication"]
            if publication.get("funnel"):
                print("ATTENTION : Tailscale Funnel est ouvert sur cette adresse (Internet).")
            if publication["active"]:
                print(f"Adresse depuis le téléphone : {publication['url']}")
                _qr_terminal(publication["url"])
            return 0
        if args.action == "connecter":
            lien = acces.connecter()
            if not lien:
                ts = acces.client.etat()
                if ts.etat == "actif":
                    print(f"Cette machine est déjà connectée ({ts.nom}).")
                    return 0
                print("Tailscale n'a pas donné de lien de connexion.", file=sys.stderr)
                return 1
            print(f"Ouvrez ce lien sur n'importe quel appareil pour connecter la machine :\n{lien}")
            _qr_terminal(lien)
            return 0
        if args.action == "activer":
            if port is None:
                print(
                    "Port de l'interface inconnu : lancez Estran, ou précisez --port.",
                    file=sys.stderr,
                )
                return 1
            resultat = acces.activer(port, refus)
            print(f"Interface publiée dans le tailnet : {resultat['url']}")
            _qr_terminal(resultat["url"])
            return 0
        resultat = acces.retirer()
        if resultat["laissee"]:
            print("La publication a été modifiée hors d'Estran : elle est laissée en place.")
        elif resultat["retiree"]:
            print("Accès depuis le téléphone retiré.")
        else:
            print("Rien à retirer : Estran n'avait rien publié.")
        return 0
    except ErreurTailscale as exc:
        print(exc.message, file=sys.stderr)
        for cause, resolution in exc.causes:
            print(f"  - {cause}\n    {resolution}", file=sys.stderr)
        if exc.detail:
            print(f"Détail : {exc.detail}", file=sys.stderr)
        return 1

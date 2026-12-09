"""Serveur de démonstration pour les tests de bout en bout de l'interface (ET-ACC-02).

Prépare un dossier de données jetable (agents, cartes dans chaque état, journal), puis sert
l'API avec un superviseur simulé : état publié et commandes acceptées, sans lancer d'agent.

    uv run python ui/e2e/serveur_demo.py --port 8799
"""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from estran.api import ContexteApi, ServeurApi, creer_application, ouvrir_socket
from estran.core.liaison import TypeMessage
from estran.interfaces.types import Carte, EtatCarte, Evenement, StatutEvenement
from estran.modules.kanban import KanbanSQLite
from estran.modules.telemetrie import PuitsSQLite
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.sauvegarde import PointsSauvegarde

MAINTENANT = datetime.now(UTC).replace(microsecond=0)


def _iso(delta_s: float) -> str:
    return (MAINTENANT - timedelta(seconds=delta_s)).isoformat()


ETAT = {
    "pid": 4242,
    "demarre_le": _iso(3600),
    "mis_a_jour_le": _iso(1),
    "arret": False,
    "config": {"erreur": None, "rechargee_le": None, "redemarrage_requis": False},
    "agents": {
        "principal": {
            "nom": "principal",
            "etat": "actif",
            "pid": 4243,
            "demarre_le": _iso(3500),
            "dernier_battement": _iso(1),
            "redemarrages": 1,
            "derniere_erreur": None,
            "motif_suspension": None,
        },
        "veilleur": {
            "nom": "veilleur",
            "etat": "suspendu",
            "pid": 4244,
            "demarre_le": _iso(3400),
            "dernier_battement": _iso(2),
            "redemarrages": 0,
            "derniere_erreur": "Délai dépassé pour l'appel au modèle « standard ».",
            "motif_suspension": "Même appel d'outil répété 3 fois.",
        },
    },
}


async def _preparer(dossier: DossierDonnees) -> None:
    initialiser(dossier, ["principal", "veilleur"])
    kanban = KanbanSQLite(dossier.agent_db("principal"))
    try:
        await kanban.creer(
            Carte(
                projet="Estran",
                titre="Rédiger l'ADR de l'interface",
                priorite=1,
                description="Choix de React Aria et des tests axe-core.",
                criteres=["ADR relu", "Liens vers les specs"],
            )
        )
        await kanban.creer(Carte(projet="Estran", titre="Ajouter la police Luciole", priorite=2))
        bloquee = await kanban.creer(Carte(projet="Maison", titre="Trier les factures"))
        await kanban.transitionner(bloquee, EtatCarte.BLOQUE, motif="Attente des relevés")
        await kanban.creer(Carte(projet="Estran", titre="Indexer le dépôt"))
        await kanban.prendre_prochaine("principal", 300)
        annulee = await kanban.creer(Carte(projet="Maison", titre="Ancienne idée", priorite=5))
        await kanban.transitionner(annulee, EtatCarte.ANNULE)
    finally:
        kanban.fermer()
    puits = PuitsSQLite(dossier.telemetrie_db, demarrer=False)
    noms = ["superviseur.demarrage", "boucle.tour", "modeles.appel", "outils.lire_fichier"]
    for i in range(12):
        nom = noms[i % len(noms)]
        debut = MAINTENANT - timedelta(minutes=12 - i)
        puits.recevoir(
            Evenement(
                module=nom.split(".")[0],
                nom=nom,
                debut=debut,
                fin=debut + timedelta(milliseconds=40 + 7 * i),
                statut=StatutEvenement.ERREUR if i % 5 == 4 else StatutEvenement.OK,
                attributs={"agent": "principal" if i % 3 else "veilleur", "modele": "standard"},
            )
        )
    puits.vider_maintenant()
    puits.fermer()


def main() -> int:
    analyseur = argparse.ArgumentParser()
    analyseur.add_argument("--port", type=int, default=8799)
    analyseur.add_argument("--racine", type=Path)
    args = analyseur.parse_args()
    racine = args.racine or Path(tempfile.mkdtemp(prefix="estran-demo-"))
    dossier = DossierDonnees(racine)
    asyncio.run(_preparer(dossier))

    async def commander(agent: str, type_: TypeMessage, champs: Mapping[str, Any]) -> bool:
        suivi = ETAT["agents"].get(agent)  # type: ignore[attr-defined]
        if suivi is None:
            return False
        if type_ is TypeMessage.SUSPENDRE:
            suivi.update(etat="suspendu", motif_suspension="Suspendu par le propriétaire.")
        elif type_ is TypeMessage.REPRENDRE:
            suivi.update(etat="actif", motif_suspension=None)
        return True

    # Deux points de démonstration pour la page Sauvegardes (EF-SAV-04).
    dossier_config = racine / "config"
    dossier_config.mkdir(exist_ok=True)
    (dossier_config / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    points = PointsSauvegarde(dossier, racine / "etat-estran", dossier_config=dossier_config)
    points.creer("Installation", type="manuel", declencheur="manuel")
    points.creer("fin de carte", type="auto", declencheur="fin_de_carte", agent="principal")

    contexte = ContexteApi(
        dossier,
        racine / "interface.yaml",
        etat_superviseur=lambda: ETAT,
        commander=commander,
        points=lambda: points,
    )
    serveur = ServeurApi(creer_application(contexte), ouvrir_socket("127.0.0.1", args.port))
    print(f"Démonstration : {serveur.url} (données dans {racine})", flush=True)
    asyncio.run(serveur.servir())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

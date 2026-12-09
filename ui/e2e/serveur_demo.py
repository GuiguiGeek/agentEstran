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
from estran.core.alertes import ConfigAlertes, MoteurAlertes
from estran.core.budgets import ConfigBudgets, GardienBudgets
from estran.core.liaison import TypeMessage
from estran.core.proactif import PREFIXE_MOTIF_PROPOSITION
from estran.interfaces.systeme import MesureMachine
from estran.interfaces.types import (
    Alerte,
    Carte,
    Consommation,
    EtatCarte,
    Evenement,
    GraviteAlerte,
    StatutEvenement,
)
from estran.modules.controle import RegistreAlertesSQLite, RegistreConsommationSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.telemetrie import PuitsSQLite, ReleveurMachine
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
        # Recherche proactive (ADR 0033) : un rapport et deux propositions « Bloqué ».
        rapport = await kanban.creer(Carte(projet="Estran", titre="Veille : polices lisibles"))
        for titre in ("Proposer Luciole par défaut", "Tester Atkinson sur mobile"):
            proposition = await kanban.creer(
                Carte(projet="Estran", titre=titre, parent=rapport,
                      description="Idée issue de la session proactive.")
            )  # fmt: skip
            await kanban.transitionner(
                proposition, EtatCarte.BLOQUE, motif=f"{PREFIXE_MOTIF_PROPOSITION} à examiner"
            )
    finally:
        kanban.fermer()
    await _monitoring(dossier)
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


async def _monitoring(dossier: DossierDonnees) -> None:
    """Relevés de la machine, consommation des modèles et alertes (lot 5)."""
    instants = iter(MAINTENANT - timedelta(seconds=10 * i) for i in range(360, -1, -1))

    def mesure() -> MesureMachine:
        instant = next(instants)
        rang = instant.minute + instant.second / 60
        return MesureMachine(
            instant, 20 + (rang * 7) % 50, 55 + (rang % 10), 4400, 8000, 71.5, 118.2,
            48 + (rang % 6),
        )  # fmt: skip

    releveur = ReleveurMachine(dossier.telemetrie_db, mesure)
    for _ in range(361):
        releveur.relever()
    releveur.fermer()
    consommation = RegistreConsommationSQLite(dossier.commun_db)
    for jour in range(10):
        for modele, cout in (("claude-standard", 0.12), ("gemini-leger", 0.02)):
            await consommation.enregistrer(Consommation(
                date=MAINTENANT - timedelta(days=jour, hours=1), agent="principal",
                projet="Estran" if jour % 2 else "Maison", modele=modele,
                tokens_entree=4000 + 100 * jour, tokens_sortie=800, cout=cout * (1 + jour % 3),
            ))  # fmt: skip
    consommation.fermer()
    registre = RegistreAlertesSQLite(dossier.commun_db)
    for regle, cle, gravite, titre in (
        ("module_muet", "veilleur", GraviteAlerte.CRITIQUE, "Agent muet : veilleur"),
        ("budget", "global:jour", GraviteAlerte.AVERTISSEMENT, "Budget à 82 % (global)"),
        ("approbation", "D1", GraviteAlerte.INFO, "Approbation en attente depuis 42 min"),
    ):
        await registre.constater(
            Alerte(regle=regle, cle=cle, gravite=gravite, titre=titre, agent="veilleur",
                   detail="Alerte de démonstration."),
            MAINTENANT - timedelta(minutes=5),
        )  # fmt: skip
    ancienne, _ = await registre.constater(
        Alerte(regle="disque", cle="donnees", titre="Disque presque plein : 91 %"),
        MAINTENANT - timedelta(days=1),
    )
    await registre.resoudre(ancienne.id, MAINTENANT - timedelta(hours=20))
    registre.fermer()


class PlanificationDemo:
    """Planificateur simulé : deux déclencheurs, déclenchement manuel accepté."""

    async def tableau(self) -> list[dict[str, Any]]:
        return [
            {
                "nom": "revue-quotidienne", "type": "cron", "agent": "principal",
                "projet": "Estran", "actif": True, "description": "Revue du kanban à 8 h.",
                "prochaine": _iso(-3600), "derniere": _iso(82800), "declenchements": 12,
                "ignores": 0, "estimation": {}, "resume_cout": "≈ 0,60 par mois (30 cartes)",
            },
            {
                "nom": "sauvegarde-depot", "type": "intervalle", "agent": "veilleur",
                "projet": "Maison", "actif": False, "description": "",
                "prochaine": None, "derniere": None, "declenchements": 0, "ignores": 1,
                "estimation": {}, "resume_cout": "coût inconnu (aucun historique)",
            },
        ]  # fmt: skip

    async def deposer(self, nom: str, source: str, donnees: dict[str, Any]) -> Any:
        class Entree:
            id = "E1"

        return Entree()


class SondesDemo:
    def etats_agents(self) -> dict[str, Any]:
        return {}

    def taux_erreurs(self, depuis: datetime) -> list[tuple[str, int, int]]:
        return []

    def machine(self) -> None:
        return None

    async def approbations_en_attente(self) -> list[Any]:
        return []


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

    budgets = ConfigBudgets.model_validate(
        {"global": {"jour": {"cout": 1.0}, "mois": {"cout": 20.0}}, "agents": {
            "principal": {"jour": {"tokens": 50000}}}}
    )  # fmt: skip
    contexte = ContexteApi(
        dossier,
        racine / "interface.yaml",
        etat_superviseur=lambda: ETAT,
        commander=commander,
        points=lambda: points,
        planification=PlanificationDemo(),
        alertes=MoteurAlertes(
            ConfigAlertes(), RegistreAlertesSQLite(dossier.commun_db), SondesDemo()
        ),
        budgets=GardienBudgets(budgets, RegistreConsommationSQLite(dossier.commun_db)),
    )
    serveur = ServeurApi(creer_application(contexte), ouvrir_socket("127.0.0.1", args.port))
    print(f"Démonstration : {serveur.url} (données dans {racine})", flush=True)
    asyncio.run(serveur.servir())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

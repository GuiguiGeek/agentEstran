"""Demandes en langage courant : proposition d'agent et de carte (ADR 0059).

- ``POST /api/demandes/proposer`` : ``{texte, agent?}`` → agent proposé, motif, carte
  pré-remplie et liste des agents disponibles. Rien n'est créé : l'interface montre la
  proposition, le propriétaire change d'agent ou retouche la carte, puis l'envoie par
  ``POST /api/agents/{agent}/cartes`` comme le formulaire détaillé.

Le modèle de répartition est celui du rôle « repartition » de ``roles.yaml`` (à défaut, celui
du « classement »). Il passe par la passerelle des modèles quand le superviseur en a lancé une,
attend son tour pour un modèle local comme les agents, et son coût est compté à l'agent
proposé. Sans modèle utilisable, la répartition se fait par mots-clés et la carte reprend la
demande telle quelle.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from estran.core.repartition import Candidat, Repartiteur
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.types import Consommation

__all__ = ["ajouter_routes_demandes", "generateur_depuis_config"]

journal = logging.getLogger("estran.api.demandes")
AGENT_FILE = "repartiteur"


class DemandeLibre(BaseModel):
    texte: str = Field(min_length=1, max_length=20_000)
    #: Agent imposé : le modèle ne fait alors que préparer la carte.
    agent: str | None = Field(default=None, max_length=100)


def generateur_depuis_config(
    charger: Callable[[], Any], commun_db: Path, fichier_agents: Path
) -> Any:
    """Appel des modèles pour le répartiteur, configuration relue à chaque demande.

    ``charger`` rend la ``ConfigModeles`` (modeles.yaml + roles.yaml). Un modèle local
    (compatible OpenAI) attend son tour dans la file partagée des agents (ADR 0040).
    """
    from estran.core.appel_modeles import AppelModeles
    from estran.core.multi_agents import charger_agents
    from estran.core.registre_modeles import Fournisseur
    from estran.core.ressources import MODELE_LOCAL
    from estran.modules.modeles.passerelle import fabrique_modeles
    from estran.modules.ressources import FileRessourcesSQLite

    appel = AppelModeles(charger(), fabrique_modeles())
    files = FileRessourcesSQLite(commun_db, lambda: charger_agents(fichier_agents))
    appel.tour = lambda entree: (
        files.utiliser(MODELE_LOCAL, AGENT_FILE)
        if entree.fournisseur is Fournisseur.COMPATIBLE_OPENAI
        else None
    )
    return appel


def ajouter_routes_demandes(app: FastAPI, contexte: Any) -> None:
    fichier_agents = contexte.config / "agents.yaml"

    def generateur() -> Any | None:
        """Le générateur fourni par le superviseur, sinon la configuration à côté
        d'``interface.yaml`` ; ``None`` sans configuration des modèles valide."""
        try:
            if contexte.repartition is not None:
                return contexte.repartition()
            modeles, roles = contexte.config / "modeles.yaml", contexte.config / "roles.yaml"
            if not (modeles.is_file() and roles.is_file()):
                return None
            from estran.core.registre_modeles import charger_config_modeles

            return generateur_depuis_config(
                lambda: charger_config_modeles(modeles, roles),
                contexte.dossier.commun_db,
                fichier_agents,
            )
        except (ErreurConfiguration, OSError, ValueError) as exc:
            journal.warning("Répartition sans modèle : %s", exc)
            return None

    def candidats() -> list[Candidat]:
        from estran.core.multi_agents import ConfigAgents, charger_agents

        try:
            config = charger_agents(fichier_agents)
        except (ErreurConfiguration, OSError, ValueError) as exc:
            journal.warning("Profils des agents illisibles : %s", exc)
            config = ConfigAgents()
        liste = []
        for suivi in contexte.etat()["agents"]:
            nom, etat = str(suivi["nom"]), str(suivi.get("etat") or "inconnu")
            profil = config.profil(nom)
            if profil.suspendu or etat == "suspendu":
                continue
            liste.append(
                Candidat(
                    nom=nom,
                    titre=profil.titre,
                    role=profil.role,
                    description=profil.description,
                    competences=profil.competences,
                    projets=profil.projets,
                    etat=etat,
                )
            )
        return liste

    async def projets(noms: list[str]) -> list[str]:
        vus: set[str] = set()
        for nom in noms:
            try:
                vus.update(c.projet for c in await contexte.kanban(nom).lister())
            except Exception:  # un kanban illisible ne bloque pas la demande
                journal.debug("Kanban de %s illisible pour la répartition", nom, exc_info=True)
        return sorted(vus)[:50]

    async def imputer(agent: str, projet: str, proposition: Any) -> None:
        if not proposition.modele:
            return
        from estran.modules.controle import RegistreConsommationSQLite

        try:
            await RegistreConsommationSQLite(contexte.dossier.commun_db).enregistrer(
                Consommation(
                    agent=agent,
                    projet=projet,
                    modele=proposition.modele,
                    tokens_entree=proposition.tokens_entree,
                    tokens_sortie=proposition.tokens_sortie,
                    cout=proposition.cout,
                )
            )
        except Exception:
            journal.warning("Coût de la répartition non enregistré", exc_info=True)

    @app.post("/api/demandes/proposer")
    async def proposer(demande: DemandeLibre) -> dict[str, Any]:
        disponibles = candidats()
        if not disponibles:
            raise HTTPException(409, "Aucun agent disponible : créez ou reprenez un agent.")
        try:
            proposition = await Repartiteur(generateur()).proposer(
                demande.texte,
                disponibles,
                await projets([c.nom for c in disponibles]),
                agent=demande.agent or None,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        await imputer(proposition.agent, proposition.carte.projet, proposition)
        return proposition.model_dump(mode="json")

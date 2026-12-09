"""Créer, cloner, suspendre et supprimer des agents (EF-AGT-05, ADR 0034).

Un agent existe quand son dossier de données ``agents/<nom>/`` existe ; son profil vit dans
``config/agents.yaml`` (écrit à la main) ou dans ``config/agents.d/<nom>.yaml`` (écrit ici,
par la ligne de commande ou le tableau de bord, sans toucher aux commentaires du fichier
principal).

- **Suspendre** pose un marqueur ``agents/<nom>/suspendu.json`` (ou ``suspendu: true`` dans
  le profil) : le superviseur arrête l'agent et ne le relance plus jusqu'à la reprise. Le
  marqueur voyage avec les données et le dépôt d'état.
- **Supprimer** n'efface rien : le dossier de l'agent et son profil d'``agents.d`` partent
  dans ``<racine>/corbeille/agents/<nom>-<date>/``. Un agent doit être suspendu (donc
  arrêté) avant d'être supprimé.
- **Cloner** copie le profil, et sur demande l'index RAG (copie cohérente par l'API de
  sauvegarde de SQLite), jamais le kanban ni le journal.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from estran.core.multi_agents import (
    ConfigAgents,
    ProfilAgent,
    charger_agents,
    dossier_profils,
)
from estran.interfaces.erreurs import ErreurConfiguration, ErreurPermanente
from estran.persistance import DossierDonnees, initialiser
from estran.persistance.dossiers import verifier_nom_agent

__all__ = ["MARQUEUR_SUSPENSION", "GestionAgents"]

MARQUEUR_SUSPENSION = "suspendu.json"
#: États publiés par le superviseur où le processus de l'agent ne tourne pas.
ETATS_ARRETES = frozenset({"arrete", "suspendu", "redemarrage"})


def _maintenant() -> datetime:
    return datetime.now(UTC)


class GestionAgents:
    """Opérations du propriétaire sur les agents d'une installation."""

    def __init__(
        self,
        dossier: DossierDonnees,
        fichier_agents: Path,
        *,
        etat_superviseur: Callable[[], Mapping[str, Any] | None] | None = None,
        horloge: Callable[[], datetime] = _maintenant,
    ) -> None:
        self.dossier = dossier
        self.fichier_agents = fichier_agents
        self._etat_superviseur = etat_superviseur
        self._horloge = horloge

    # --- Lecture --------------------------------------------------------------------------

    def config(self) -> ConfigAgents:
        return charger_agents(self.fichier_agents)

    def existants(self) -> list[str]:
        return self.dossier.agents_existants()

    def suspendus(self, config: ConfigAgents | None = None) -> dict[str, str]:
        """Agents suspendus et le motif : marqueur dans les données ou profil."""
        config = config or self.config()
        resultat: dict[str, str] = {}
        for nom in self.existants():
            marqueur = self.dossier.dossier_agent(nom) / MARQUEUR_SUSPENSION
            if marqueur.is_file():
                try:
                    donnees = json.loads(marqueur.read_text(encoding="utf-8"))
                    motif = str(donnees.get("motif") or "")
                except (OSError, ValueError, AttributeError):
                    motif = ""
                resultat[nom] = motif or "Suspendu par le propriétaire."
            elif config.profil(nom).suspendu:
                resultat[nom] = "Suspendu dans la configuration (agents.yaml)."
        return resultat

    def voulus(self) -> tuple[list[str], dict[str, str]]:
        """Agents à faire tourner, et agents suspendus avec leur motif."""
        try:
            config = self.config()
        except ErreurConfiguration:
            config = ConfigAgents()  # configuration invalide : signalée ailleurs
        suspendus = self.suspendus(config)
        return [n for n in self.existants() if n not in suspendus], suspendus

    # --- Création -------------------------------------------------------------------------

    def creer(self, nom: str, profil: ProfilAgent | None = None) -> ProfilAgent:
        """Crée le dossier de données (bases migrées) et, si besoin, le profil.

        Sans ``profil``, un agent déjà décrit dans la configuration garde ce profil ; un
        autre reçoit le profil par défaut, écrit dans ``agents.d/<nom>.yaml``.
        """
        verifier_nom_agent(nom)
        if nom in self.existants():
            raise ErreurPermanente(f"L'agent « {nom} » existe déjà.")
        config = self.config()
        if nom in config.agents and profil is not None:
            raise ErreurPermanente(
                f"L'agent « {nom} » a déjà un profil dans la configuration ; le modifier là."
            )
        if profil is None and nom not in config.agents:
            profil = ProfilAgent()  # écrit, pour que l'agent ait un profil visible et modifiable
        if profil is not None:
            # Validé avec les salons de la configuration avant toute écriture.
            donnees = config.model_dump()
            donnees["agents"] = {**donnees["agents"], nom: profil.model_dump()}
            try:
                ConfigAgents.model_validate(donnees)
            except ValidationError as exc:
                raise ErreurConfiguration(f"Profil de « {nom} » refusé : {exc}") from exc
            self._ecrire_profil(nom, profil)
        initialiser(self.dossier, [nom])
        return self.config().profil(nom)

    def cloner(self, source: str, nom: str, *, avec_rag: bool = False) -> ProfilAgent:
        """Nouvel agent au profil de ``source`` ; l'index RAG est copié sur demande."""
        if source not in self.existants():
            raise ErreurPermanente(f"Agent inconnu : {source}.")
        profil = self.config().profil(source).model_copy(update={"suspendu": False})
        cree = self.creer(nom, profil)
        rag = self.dossier.dossier_agent(source) / "rag.db"
        if avec_rag and rag.is_file():
            _copier_sqlite(rag, self.dossier.dossier_agent(nom) / "rag.db")
        return cree

    # --- Suspension -----------------------------------------------------------------------

    def suspendre(self, nom: str, motif: str = "") -> None:
        self._exiger(nom)
        marqueur = self.dossier.dossier_agent(nom) / MARQUEUR_SUSPENSION
        contenu = {"motif": motif or "Suspendu par le propriétaire.",
                   "le": self._horloge().isoformat()}  # fmt: skip
        temporaire = marqueur.with_suffix(".tmp")
        temporaire.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")
        temporaire.replace(marqueur)

    def reprendre(self, nom: str) -> None:
        """Lève le marqueur ; une suspension écrite dans le profil reste à retirer à la main."""
        self._exiger(nom)
        (self.dossier.dossier_agent(nom) / MARQUEUR_SUSPENSION).unlink(missing_ok=True)
        if self.config().profil(nom).suspendu:
            raise ErreurConfiguration(
                f"« {nom} » reste suspendu par son profil : retirer « suspendu: true » de "
                "la configuration."
            )

    # --- Suppression ----------------------------------------------------------------------

    def supprimer(self, nom: str) -> Path:
        """Met le dossier de l'agent et son profil d'``agents.d`` à la corbeille."""
        self._exiger(nom)
        if nom not in self.suspendus():
            raise ErreurPermanente(f"Suspendre « {nom} » avant de le supprimer.")
        etat = self._etat_superviseur() if self._etat_superviseur is not None else None
        suivi = ((etat or {}).get("agents") or {}).get(nom) or {}
        if suivi.get("pid") and suivi.get("etat") not in ETATS_ARRETES:
            raise ErreurPermanente(
                f"« {nom} » tourne encore : attendre que le superviseur l'ait arrêté."
            )
        horodatage = self._horloge().strftime("%Y%m%dT%H%M%S")
        corbeille = self.dossier.racine / "corbeille" / "agents" / f"{nom}-{horodatage}"
        corbeille.mkdir(parents=True)
        shutil.move(str(self.dossier.dossier_agent(nom)), str(corbeille / "donnees"))
        profil = dossier_profils(self.fichier_agents) / f"{nom}.yaml"
        if profil.is_file():
            shutil.move(str(profil), str(corbeille / profil.name))
        return corbeille

    # --- Outillage ------------------------------------------------------------------------

    def _exiger(self, nom: str) -> None:
        verifier_nom_agent(nom)
        if nom not in self.existants():
            raise ErreurPermanente(f"Agent inconnu : {nom}.")

    def _ecrire_profil(self, nom: str, profil: ProfilAgent) -> Path:
        dossier = dossier_profils(self.fichier_agents)
        dossier.mkdir(parents=True, exist_ok=True)
        chemin = dossier / f"{nom}.yaml"
        donnees = profil.model_dump(mode="json", exclude_defaults=True)
        texte = (
            f"# Profil de l'agent « {nom} » (EF-AGT-01), créé le "
            f"{self._horloge():%Y-%m-%d}. Relu à chaud ; voir agents.yaml pour les champs.\n"
            + (yaml.safe_dump(donnees, allow_unicode=True, sort_keys=False) if donnees else "{}\n")
        )
        temporaire = chemin.with_suffix(".tmp")
        temporaire.write_text(texte, encoding="utf-8")
        temporaire.replace(chemin)
        return chemin


def _copier_sqlite(source: Path, cible: Path) -> None:
    """Copie cohérente d'une base SQLite, même ouverte par un autre processus."""
    origine = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    destination = sqlite3.connect(cible)
    try:
        with destination:
            origine.backup(destination)
    finally:
        destination.close()
        with contextlib.suppress(Exception):
            origine.close()

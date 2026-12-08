"""Arborescence des données sous un dossier racine unique (ET-DON-01).

::

    <racine>/
      commun.db                      bus, annuaire, kanban partagé, points de sauvegarde
      agents/<agent>/agent.db        une base par agent (ET-DON-02)
      telemetrie.db                  spans et agrégats de tous les processus (ET-OBS-03)
      objets/sha256/ab/cdef…         magasin adressé par contenu (ET-DON-03)
      sauvegardes/avant-migration/   copies à chaud, repli du point avant migration (ET-DON-04)
      sauvegardes/avant-restauration-<date>/  bases remplacées par une restauration
      machine.json                   identité de cette machine (verrous d'instance)
      etat-estran/                   dépôt d'état Git (``depot_etat.chemin``, ADR 0012)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from estran.core.config import ConfigEstran
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.systeme import Plateforme

#: Nom d'agent : sûr comme nom de dossier sur tous les systèmes, y compris Windows.
MOTIF_NOM_AGENT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
NOMS_RESERVES_WINDOWS = {"con", "prn", "aux", "nul"} | {
    f"{p}{i}" for p in ("com", "lpt") for i in range(1, 10)
}


def verifier_nom_agent(nom: str) -> str:
    if not MOTIF_NOM_AGENT.fullmatch(nom) or nom in NOMS_RESERVES_WINDOWS:
        raise ErreurConfiguration(
            f"Nom d'agent invalide : {nom!r}. Attendu : minuscules, chiffres, « - » ou « _ », "
            "63 caractères au plus, sans nom réservé par Windows."
        )
    return nom


def resoudre_racine(config: ConfigEstran, plateforme: Plateforme) -> Path:
    """Racine choisie à l'installation, sinon dossier de données du système."""
    racine = config.dossier_donnees or plateforme.dossier_donnees()
    return Path(racine).expanduser()


@dataclass(frozen=True)
class DossierDonnees:
    """Chemins de toutes les données d'une installation."""

    racine: Path

    @property
    def commun_db(self) -> Path:
        return self.racine / "commun.db"

    @property
    def telemetrie_db(self) -> Path:
        return self.racine / "telemetrie.db"

    @property
    def agents(self) -> Path:
        return self.racine / "agents"

    def dossier_agent(self, nom: str) -> Path:
        return self.agents / verifier_nom_agent(nom)

    def agent_db(self, nom: str) -> Path:
        return self.dossier_agent(nom) / "agent.db"

    @property
    def objets(self) -> Path:
        return self.racine / "objets"

    @property
    def sauvegardes_avant_migration(self) -> Path:
        return self.racine / "sauvegardes" / "avant-migration"

    def depot_etat(self, config: ConfigEstran) -> Path:
        return self.racine / config.depot_etat.chemin

    def agents_existants(self) -> list[str]:
        if not self.agents.is_dir():
            return []
        return sorted(p.name for p in self.agents.iterdir() if (p / "agent.db").is_file())

    def creer(self) -> None:
        for dossier in (self.racine, self.agents, self.objets, self.sauvegardes_avant_migration):
            dossier.mkdir(parents=True, exist_ok=True)

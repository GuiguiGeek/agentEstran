"""Préparer une installation : dossiers, bases à jour et sessions (ET-DON-01, 02, 04)."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from estran.persistance.dossiers import DossierDonnees
from estran.persistance.migration import (
    Base,
    EtatMigration,
    etat,
    migrer,
    sauvegarde_avant_migration,
)
from estran.persistance.moteur import creer_moteur


def initialiser(dossier: DossierDonnees, agents: Iterable[str] = ()) -> list[EtatMigration]:
    """Crée l'arborescence et amène ``commun.db``, ``telemetrie.db`` et chaque ``agent.db`` au
    dernier schéma.

    Les agents déjà présents sont migrés eux aussi. Chaque base existante en retard est
    copiée à chaud avant d'être migrée.
    """
    dossier.creer()
    crochet = sauvegarde_avant_migration(dossier.sauvegardes_avant_migration)
    etats = [
        migrer(dossier.commun_db, Base.COMMUN, avant=crochet),
        migrer(dossier.telemetrie_db, Base.TELEMETRIE, avant=crochet),
    ]
    noms = sorted(set(agents) | set(dossier.agents_existants()))
    etats.extend(migrer(dossier.agent_db(nom), Base.AGENT, avant=crochet) for nom in noms)
    return etats


def etats(dossier: DossierDonnees) -> list[EtatMigration]:
    """État des migrations de toutes les bases présentes, sans rien modifier."""
    resultat = [etat(dossier.commun_db, Base.COMMUN), etat(dossier.telemetrie_db, Base.TELEMETRIE)]
    resultat.extend(etat(dossier.agent_db(nom), Base.AGENT) for nom in dossier.agents_existants())
    return resultat


def fabrique_sessions(chemin: Path) -> sessionmaker[Session]:
    """Sessions sur une base déjà migrée. Le moteur se libère par ``.kw['bind'].dispose()``."""
    return sessionmaker(bind=creer_moteur(chemin), expire_on_commit=False)

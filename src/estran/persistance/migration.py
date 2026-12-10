"""Migrations versionnées, précédées d'une sauvegarde, et réversibles (ET-DON-04).

Avant toute migration d'une base qui contient déjà un schéma, une copie à chaud est prise
dans ``sauvegardes/avant-migration/``. La ligne de commande passe à la place un point de
sauvegarde Git (``PointsSauvegarde.crochet_avant_migration``, ADR 0012), avec la copie à
chaud en repli.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import Connection, Engine, text

from estran.persistance.moteur import creer_moteur, sauvegarder_a_chaud

if TYPE_CHECKING:
    # Alembic (~35 Mo) n'est importé que pour lire ou migrer un schéma : les processus
    # d'agents, qui ne migrent rien, ne le chargent pas (ADR 0052).
    from alembic.config import Config

DOSSIER_MIGRATIONS = Path(__file__).resolve().parent / "migrations"


class Base(StrEnum):
    """Les types de bases, chacun avec sa suite de migrations."""

    AGENT = "agent"
    COMMUN = "commun"
    TELEMETRIE = "telemetrie"


@dataclass(frozen=True)
class EtatMigration:
    base: Base
    chemin: Path
    actuelle: str | None
    cible: str | None

    @property
    def a_jour(self) -> bool:
        return self.actuelle == self.cible


#: Crochet appelé avant de migrer une base existante : (chemin, révision actuelle).
CrochetAvant = Callable[[Path, str], object]


def _config(base: Base, connexion: Connection | None = None) -> Config:
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(DOSSIER_MIGRATIONS / base.value))
    # Révisions nommées par date : l'ordre des fichiers suit l'historique.
    config.set_main_option("file_template", "%%(year)d%%(month).2d%%(day).2d_%%(rev)s_%%(slug)s")
    if connexion is not None:
        config.attributes["connexion"] = connexion
    return config


def revision_tete(base: Base) -> str | None:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_config(base)).get_current_head()


def _revision_actuelle(moteur: Engine) -> str | None:
    from alembic.runtime.migration import MigrationContext

    with moteur.connect() as connexion:
        return MigrationContext.configure(connexion).get_current_revision()


def etat(chemin: Path, base: Base) -> EtatMigration:
    actuelle = None
    if chemin.is_file():
        moteur = creer_moteur(chemin)
        try:
            actuelle = _revision_actuelle(moteur)
        finally:
            moteur.dispose()
    return EtatMigration(base=base, chemin=chemin, actuelle=actuelle, cible=revision_tete(base))


def sauvegarde_avant_migration(dossier: Path) -> CrochetAvant:
    """Crochet par défaut : copie à chaud horodatée de la base avant migration."""

    def crochet(chemin: Path, revision: str) -> Path:
        horodatage = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        nom = f"{chemin.parent.name}-{chemin.stem}-{revision}-{horodatage}.db"
        return sauvegarder_a_chaud(chemin, dossier / nom)

    return crochet


def _executer(chemin: Path, base: Base, action: Callable[[Config], None]) -> None:
    moteur = creer_moteur(chemin)
    try:
        with moteur.connect() as connexion:
            # Le mode batch recrée les tables : les clés étrangères sont contrôlées après.
            connexion.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connexion.commit()
            action(_config(base, connexion))
            connexion.commit()
            erreurs = connexion.execute(text("PRAGMA foreign_key_check")).fetchall()
            connexion.exec_driver_sql("PRAGMA foreign_keys=ON")
            if erreurs:
                raise RuntimeError(f"Clés étrangères orphelines après migration : {erreurs}")
    finally:
        moteur.dispose()


def migrer(
    chemin: Path,
    base: Base,
    *,
    cible: str = "head",
    avant: CrochetAvant | None = None,
) -> EtatMigration:
    """Amène la base à la révision ``cible`` (la plus récente par défaut).

    Une base neuve est créée sans sauvegarde préalable ; une base existante en retard est
    d'abord confiée au crochet ``avant``.
    """
    initial = etat(chemin, base)
    if cible == "head" and initial.a_jour:
        return initial
    if initial.actuelle is not None and avant is not None:
        avant(chemin, initial.actuelle)
    from alembic import command

    _executer(chemin, base, lambda config: command.upgrade(config, cible))
    return etat(chemin, base)


def revenir(
    chemin: Path,
    base: Base,
    cible: str,
    *,
    avant: CrochetAvant | None = None,
) -> EtatMigration:
    """Redescend la base à la révision ``cible`` (``base`` pour tout défaire)."""
    initial = etat(chemin, base)
    if initial.actuelle is not None and avant is not None:
        avant(chemin, initial.actuelle)
    from alembic import command

    _executer(chemin, base, lambda config: command.downgrade(config, cible))
    return etat(chemin, base)

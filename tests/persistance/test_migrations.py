"""ET-DON-04 : migrations versionnées, précédées d'une sauvegarde, réversibles."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import MetaData

from estran.persistance import (
    Base,
    DossierDonnees,
    creer_moteur,
    etat,
    initialiser,
    migrer,
    revenir,
)
from estran.persistance import migration as module_migration
from estran.persistance.schema import BaseAgent, BaseCommun, BaseTelemetrie

METADONNEES: dict[Base, MetaData] = {
    Base.AGENT: BaseAgent.metadata,
    Base.COMMUN: BaseCommun.metadata,
    Base.TELEMETRIE: BaseTelemetrie.metadata,
}

MIGRATION_ESSAI = '''"""Essai : ajoute projet.note."""

import sqlalchemy as sa
from alembic import op

revision = "9999"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("projet") as batch_op:
        batch_op.add_column(sa.Column("note", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projet") as batch_op:
        batch_op.drop_column("note")
'''


def _colonnes(chemin: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(chemin)) as c:
        return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}


@pytest.mark.parametrize("base", list(Base))
def test_et_don_04_schema_migre_identique_au_modele(tmp_path: Path, base: Base) -> None:
    chemin = tmp_path / f"{base}.db"
    assert migrer(chemin, base).a_jour
    moteur = creer_moteur(chemin)
    try:
        with moteur.connect() as c:
            contexte = MigrationContext.configure(c, opts={"compare_type": True})
            assert compare_metadata(contexte, METADONNEES[base]) == []
    finally:
        moteur.dispose()


@pytest.mark.parametrize("base", list(Base))
def test_et_don_04_reversible_jusqu_a_la_base_vide(tmp_path: Path, base: Base) -> None:
    chemin = tmp_path / f"{base}.db"
    migrer(chemin, base)
    assert revenir(chemin, base, "base").actuelle is None
    with closing(sqlite3.connect(chemin)) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables <= {"alembic_version"}
    assert migrer(chemin, base).a_jour


def test_et_don_04_une_base_a_jour_n_est_pas_retouchee(dossier: DossierDonnees) -> None:
    appels: list[str] = []
    migrer(dossier.commun_db, Base.COMMUN, avant=lambda _c, r: appels.append(r))
    assert appels == []


def test_et_don_04_sauvegarde_avant_migration_puis_retour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Copie des migrations livrées, plus une révision d'essai.
    migrations = tmp_path / "migrations"
    shutil.copytree(module_migration.DOSSIER_MIGRATIONS, migrations)
    (migrations / "agent" / "versions" / "29991231_9999_essai.py").write_text(
        MIGRATION_ESSAI, encoding="utf-8"
    )

    dossier = DossierDonnees(tmp_path / "donnees")
    initialiser(dossier, ["principal"])
    base_agent = dossier.agent_db("principal")
    assert "note" not in _colonnes(base_agent, "projet")

    monkeypatch.setattr(module_migration, "DOSSIER_MIGRATIONS", migrations)
    assert etat(base_agent, Base.AGENT).cible == "9999"
    initialiser(dossier)

    assert "note" in _colonnes(base_agent, "projet")
    copies = list(dossier.sauvegardes_avant_migration.glob("principal-agent-0005-*.db"))
    assert len(copies) == 1
    assert "note" not in _colonnes(copies[0], "projet")

    assert revenir(base_agent, Base.AGENT, "0005").actuelle == "0005"
    assert "note" not in _colonnes(base_agent, "projet")

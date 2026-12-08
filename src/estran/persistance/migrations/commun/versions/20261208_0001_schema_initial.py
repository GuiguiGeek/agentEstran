"""Schéma initial

Révision : 0001
Précédente : aucune
Créée le : 2026-12-08 20:11:49.102644
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent",
        sa.Column("nom", sa.String(length=63), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("profil", sa.String(length=200), nullable=False),
        sa.Column("etat", sa.String(length=32), nullable=False),
        sa.Column("instance_machine", sa.String(length=255), nullable=True),
        sa.Column("instance_depuis", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent")),
        sa.UniqueConstraint("nom", name=op.f("uq_agent_nom")),
    )
    with op.batch_alter_table("agent", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "point_sauvegarde",
        sa.Column("nom", sa.String(length=200), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("declencheur", sa.String(length=64), nullable=False),
        sa.Column("resume", sa.Text(), nullable=False),
        sa.Column("commit", sa.String(length=64), nullable=True),
        sa.Column("etiquette", sa.String(length=255), nullable=True),
        sa.Column("exporte_jusqu_a", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_point_sauvegarde")),
        sa.UniqueConstraint("etiquette", name=op.f("uq_point_sauvegarde_etiquette")),
    )
    with op.batch_alter_table("point_sauvegarde", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_point_sauvegarde_modifie_le"), ["modifie_le"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("point_sauvegarde", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_point_sauvegarde_modifie_le"))

    op.drop_table("point_sauvegarde")
    with op.batch_alter_table("agent", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_agent_modifie_le"))

    op.drop_table("agent")

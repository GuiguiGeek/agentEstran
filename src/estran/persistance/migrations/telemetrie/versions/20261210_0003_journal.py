"""Journaux de débogage (ADR 0054)

Révision : 0003
Précédente : 0002
Créée le : 2026-12-10 14:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "journal",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instant", sa.String(length=27), nullable=False),
        sa.Column("niveau", sa.Integer(), nullable=False),
        sa.Column("nom_niveau", sa.String(length=16), nullable=False),
        sa.Column("composant", sa.String(length=128), nullable=False),
        sa.Column("processus", sa.String(length=64), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=True),
        sa.Column("agent", sa.String(length=63), nullable=True),
        sa.Column("projet", sa.String(length=64), nullable=True),
        sa.Column("carte", sa.String(length=64), nullable=True),
        sa.Column("id_trace", sa.String(length=32), nullable=True),
        sa.Column("id_span", sa.String(length=16), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("exception", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=256), nullable=True),
        sa.Column("attributs", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal")),
    )
    with op.batch_alter_table("journal", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_journal_instant"), ["instant"], unique=False)
        batch_op.create_index(batch_op.f("ix_journal_id_trace"), ["id_trace"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_journal_niveau_instant"), ["niveau", "instant"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_journal_composant_instant"), ["composant", "instant"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("journal", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_journal_composant_instant"))
        batch_op.drop_index(batch_op.f("ix_journal_niveau_instant"))
        batch_op.drop_index(batch_op.f("ix_journal_id_trace"))
        batch_op.drop_index(batch_op.f("ix_journal_instant"))
    op.drop_table("journal")

"""Relevés de la machine (lot 5, ADR 0034)

Révision : 0002
Précédente : 0001
Créée le : 2026-12-09 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mesure_machine",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instant", sa.String(length=27), nullable=False),
        sa.Column("cpu_pourcent", sa.Float(), nullable=False),
        sa.Column("ram_pourcent", sa.Float(), nullable=False),
        sa.Column("ram_utilisee_mo", sa.Float(), nullable=False),
        sa.Column("ram_totale_mo", sa.Float(), nullable=False),
        sa.Column("disque_pourcent", sa.Float(), nullable=False),
        sa.Column("disque_libre_go", sa.Float(), nullable=False),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mesure_machine")),
    )
    with op.batch_alter_table("mesure_machine", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_mesure_machine_instant"), ["instant"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("mesure_machine", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_mesure_machine_instant"))

    op.drop_table("mesure_machine")

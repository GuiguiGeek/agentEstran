"""Historique des changements d'état des cartes (lot 7, ADR 0048)

Révision : 0006
Précédente : 0005
Créée le : 2026-12-10 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "transition_carte",
        sa.Column("carte_id", sa.String(length=26), nullable=False),
        sa.Column("de", sa.String(length=32), nullable=True),
        sa.Column("vers", sa.String(length=32), nullable=False),
        sa.Column("le", sa.String(length=27), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["carte_id"],
            ["carte.id"],
            name=op.f("fk_transition_carte_carte_id_carte"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transition_carte")),
    )
    with op.batch_alter_table("transition_carte", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_transition_carte_carte_id"), ["carte_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_transition_carte_le"), ["le"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_transition_carte_modifie_le"), ["modifie_le"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("transition_carte", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_transition_carte_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_transition_carte_le"))
        batch_op.drop_index(batch_op.f("ix_transition_carte_carte_id"))

    op.drop_table("transition_carte")

"""Kanban : auteur, agent assigné, rang, motif ; index des dépendances (étape 1.2)

Révision : 0002
Précédente : 0001
Créée le : 2026-12-08 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "auteur", sa.String(length=200), nullable=False, server_default="proprietaire"
            )
        )
        batch_op.add_column(sa.Column("agent", sa.String(length=63), nullable=True))
        batch_op.add_column(sa.Column("rang", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("motif", sa.Text(), nullable=True))
    # « auto » (étape 1.1) devient le mode explicite « auto_evaluation » (EF-KAN-06).
    op.execute(
        "UPDATE carte SET mode_validation = 'auto_evaluation' WHERE mode_validation = 'auto'"
    )
    op.execute("UPDATE carte SET version_schema = 2")
    with op.batch_alter_table("dependance", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dependance_carte_id"), ["carte_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_dependance_carte_requise_id"), ["carte_requise_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("dependance", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_dependance_carte_requise_id"))
        batch_op.drop_index(batch_op.f("ix_dependance_carte_id"))
    # Les états et modes nés avec le kanban n'existaient pas en version 1.
    op.execute("UPDATE carte SET etat = 'en_cours' WHERE etat = 'en_attente_approbation'")
    op.execute(
        "UPDATE carte SET mode_validation = 'auto' WHERE mode_validation = 'auto_evaluation'"
    )
    op.execute("UPDATE carte SET version_schema = 1")
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.drop_column("motif")
        batch_op.drop_column("rang")
        batch_op.drop_column("agent")
        batch_op.drop_column("auteur")

"""Sessions de recherche proactive (étape 4.7, ADR 0033)

Révision : 0005
Précédente : 0004
Créée le : 2026-12-09 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "session_proactive",
        sa.Column("projet", sa.String(length=200), nullable=False),
        sa.Column("theme", sa.Text(), nullable=False),
        sa.Column("debut", sa.String(length=27), nullable=False),
        sa.Column("fin", sa.String(length=27), nullable=True),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("motif", sa.Text(), nullable=False),
        sa.Column("tours", sa.Integer(), nullable=False),
        sa.Column("cout", sa.Double(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("carte_rapport", sa.String(length=26), nullable=True),
        sa.Column("propositions", sa.JSON(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["carte_rapport"],
            ["carte.id"],
            name=op.f("fk_session_proactive_carte_rapport_carte"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_proactive")),
    )
    with op.batch_alter_table("session_proactive", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_session_proactive_debut"), ["debut"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_session_proactive_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_session_proactive_projet"), ["projet"], unique=False)
        batch_op.create_index(batch_op.f("ix_session_proactive_statut"), ["statut"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("session_proactive", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_session_proactive_statut"))
        batch_op.drop_index(batch_op.f("ix_session_proactive_projet"))
        batch_op.drop_index(batch_op.f("ix_session_proactive_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_session_proactive_debut"))

    op.drop_table("session_proactive")

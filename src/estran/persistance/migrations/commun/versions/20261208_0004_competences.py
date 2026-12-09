"""Compétences partageables entre agents (étape 2.6, ADR 0030)

Révision : 0004
Précédente : 0003
Créée le : 2026-12-08 22:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "competence",
        sa.Column("nom", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("contenu", sa.Text(), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=True),
        sa.Column("partagee", sa.Boolean(), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("remplacee_par", sa.String(length=26), nullable=True),
        sa.Column("origine", sa.String(length=32), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_competence")),
    )
    with op.batch_alter_table("competence", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_competence_agent"), ["agent"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_competence_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_competence_nom"), ["nom"], unique=False)
        batch_op.create_index("ix_competence_nom_version", ["nom", "version"], unique=True)
        batch_op.create_index(batch_op.f("ix_competence_statut"), ["statut"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("competence", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_competence_statut"))
        batch_op.drop_index("ix_competence_nom_version")
        batch_op.drop_index(batch_op.f("ix_competence_nom"))
        batch_op.drop_index(batch_op.f("ix_competence_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_competence_agent"))

    op.drop_table("competence")

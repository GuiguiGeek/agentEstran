"""Schéma initial

Révision : 0001
Précédente : aucune
Créée le : 2026-12-08 20:28:19.814966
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
        "metrique",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("periode", sa.String(length=8), nullable=False),
        sa.Column("debut", sa.String(length=27), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=False),
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("nom", sa.String(length=128), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("nombre", sa.Integer(), nullable=False),
        sa.Column("duree_totale_ms", sa.Float(), nullable=False),
        sa.Column("duree_max_ms", sa.Float(), nullable=False),
        sa.Column("tokens_entree", sa.Integer(), nullable=False),
        sa.Column("tokens_sortie", sa.Integer(), nullable=False),
        sa.Column("tokens_cache", sa.Integer(), nullable=False),
        sa.Column("cout", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_metrique")),
        sa.UniqueConstraint(
            "periode",
            "debut",
            "agent",
            "nom",
            "statut",
            name=op.f("uq_metrique_periode_debut_agent_nom_statut"),
        ),
    )
    with op.batch_alter_table("metrique", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_metrique_debut"), ["debut"], unique=False)

    op.create_table(
        "span",
        sa.Column("id_span", sa.String(length=16), nullable=False),
        sa.Column("id_trace", sa.String(length=32), nullable=False),
        sa.Column("id_parent", sa.String(length=16), nullable=True),
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("nom", sa.String(length=128), nullable=False),
        sa.Column("debut", sa.String(length=27), nullable=False),
        sa.Column("fin", sa.String(length=27), nullable=True),
        sa.Column("duree_ms", sa.Float(), nullable=True),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=True),
        sa.Column("projet", sa.String(length=64), nullable=True),
        sa.Column("carte", sa.String(length=64), nullable=True),
        sa.Column("boucle", sa.String(length=64), nullable=True),
        sa.Column("tour", sa.String(length=64), nullable=True),
        sa.Column("attributs", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id_span", name=op.f("pk_span")),
    )
    with op.batch_alter_table("span", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_span_agent_debut"), ["agent", "debut"], unique=False)
        batch_op.create_index(batch_op.f("ix_span_debut"), ["debut"], unique=False)
        batch_op.create_index(batch_op.f("ix_span_id_trace"), ["id_trace"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("span", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_span_id_trace"))
        batch_op.drop_index(batch_op.f("ix_span_debut"))
        batch_op.drop_index(batch_op.f("ix_span_agent_debut"))

    op.drop_table("span")
    with op.batch_alter_table("metrique", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_metrique_debut"))

    op.drop_table("metrique")

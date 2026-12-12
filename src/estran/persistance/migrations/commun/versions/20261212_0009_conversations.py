"""Conversations de l'accueil (ADR 0078)

Révision : 0009
Précédente : 0008
Créée le : 2026-12-12 10:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation",
        sa.Column("titre", sa.String(length=200), nullable=False),
        sa.Column("origine", sa.String(length=16), nullable=False),
        sa.Column("cle", sa.String(length=200), nullable=True),
        sa.Column("archivee", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation")),
        sa.UniqueConstraint("cle", name=op.f("uq_conversation_cle")),
    )
    with op.batch_alter_table("conversation", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_conversation_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "echange_conversation",
        sa.Column("conversation_id", sa.String(length=26), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("auteur", sa.String(length=16), nullable=False),
        sa.Column("nature", sa.String(length=16), nullable=False),
        sa.Column("texte", sa.Text(), nullable=False),
        sa.Column("donnees", sa.JSON(), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=True),
        sa.Column("carte", sa.String(length=26), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_echange_conversation")),
        sa.UniqueConstraint(
            "conversation_id", "rang", name=op.f("uq_echange_conversation_conversation_id_rang")
        ),
    )
    with op.batch_alter_table("echange_conversation", schema=None) as batch_op:
        batch_op.create_index(
            "ix_echange_conversation_agent_carte", ["agent", "carte"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_echange_conversation_conversation_id"), ["conversation_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_echange_conversation_modifie_le"), ["modifie_le"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("echange_conversation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_echange_conversation_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_echange_conversation_conversation_id"))
        batch_op.drop_index("ix_echange_conversation_agent_carte")
    op.drop_table("echange_conversation")
    with op.batch_alter_table("conversation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_conversation_modifie_le"))
    op.drop_table("conversation")

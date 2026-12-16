"""Épopées du kanban à statut calculé (issue #139, ADR 0093)

Révision : 0008
Précédente : 0007
Créée le : 2026-12-16 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _socle() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "epopee",
        sa.Column("projet_id", sa.String(length=26), nullable=False),
        sa.Column("titre", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        *_socle(),
        sa.ForeignKeyConstraint(
            ["projet_id"], ["projet.id"], name=op.f("fk_epopee_projet_id_projet")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_epopee")),
    )
    with op.batch_alter_table("epopee", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_epopee_projet_id"), ["projet_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_epopee_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "epopee_dependance",
        sa.Column("epopee_id", sa.String(length=26), nullable=False),
        sa.Column("epopee_requise_id", sa.String(length=26), nullable=False),
        *_socle(),
        sa.ForeignKeyConstraint(
            ["epopee_id"], ["epopee.id"],
            name=op.f("fk_epopee_dependance_epopee_id_epopee"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["epopee_requise_id"], ["epopee.id"],
            name=op.f("fk_epopee_dependance_epopee_requise_id_epopee"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_epopee_dependance")),
        sa.UniqueConstraint(
            "epopee_id", "epopee_requise_id",
            name=op.f("uq_epopee_dependance_epopee_id_epopee_requise_id"),
        ),
    )  # fmt: skip
    with op.batch_alter_table("epopee_dependance", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_epopee_dependance_epopee_id"), ["epopee_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_epopee_dependance_epopee_requise_id"), ["epopee_requise_id"],
            unique=False,
        )  # fmt: skip
        batch_op.create_index(
            batch_op.f("ix_epopee_dependance_modifie_le"), ["modifie_le"], unique=False
        )

    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.add_column(sa.Column("epopee_id", sa.String(length=26), nullable=True))
        batch_op.create_index(batch_op.f("ix_carte_epopee_id"), ["epopee_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_carte_epopee_id_epopee"), "epopee", ["epopee_id"], ["id"],
            ondelete="SET NULL",
        )  # fmt: skip


def downgrade() -> None:
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_carte_epopee_id_epopee"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_carte_epopee_id"))
        batch_op.drop_column("epopee_id")
    op.drop_table("epopee_dependance")
    op.drop_table("epopee")

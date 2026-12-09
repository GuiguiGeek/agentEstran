"""Alertes du superviseur (lot 5, ADR 0035)

Révision : 0007
Précédente : 0006
Créée le : 2026-12-09 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alerte",
        sa.Column("regle", sa.String(length=32), nullable=False),
        sa.Column("cle", sa.String(length=255), nullable=False),
        sa.Column("gravite", sa.String(length=16), nullable=False),
        sa.Column("titre", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("vue_le", sa.String(length=27), nullable=False),
        sa.Column("notifiee_le", sa.String(length=27), nullable=True),
        sa.Column("acquittee_le", sa.String(length=27), nullable=True),
        sa.Column("resolue_le", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerte")),
    )
    with op.batch_alter_table("alerte", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_alerte_modifie_le"), ["modifie_le"], unique=False)
        batch_op.create_index(batch_op.f("ix_alerte_regle_cle"), ["regle", "cle"], unique=False)
        batch_op.create_index(batch_op.f("ix_alerte_resolue_le"), ["resolue_le"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("alerte", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_alerte_resolue_le"))
        batch_op.drop_index(batch_op.f("ix_alerte_regle_cle"))
        batch_op.drop_index(batch_op.f("ix_alerte_modifie_le"))

    op.drop_table("alerte")

"""Files des ressources partagées (lot 6, ADR 0040)

Révision : 0008
Précédente : 0007
Créée le : 2026-12-09 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jeton_ressource",
        sa.Column("ressource", sa.String(length=63), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=False),
        sa.Column("priorite", sa.Integer(), nullable=False),
        sa.Column("etat", sa.String(length=16), nullable=False),
        sa.Column("vu_le", sa.String(length=27), nullable=False),
        sa.Column("accorde_le", sa.String(length=27), nullable=True),
        sa.Column("fin_le", sa.String(length=27), nullable=True),
        sa.Column("duree_s", sa.Double(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jeton_ressource")),
    )
    with op.batch_alter_table("jeton_ressource", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_jeton_ressource_fin_le"), ["fin_le"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_jeton_ressource_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(
            "ix_jeton_ressource_ressource_etat", ["ressource", "etat"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("jeton_ressource", schema=None) as batch_op:
        batch_op.drop_index("ix_jeton_ressource_ressource_etat")
        batch_op.drop_index(batch_op.f("ix_jeton_ressource_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_jeton_ressource_fin_le"))

    op.drop_table("jeton_ressource")

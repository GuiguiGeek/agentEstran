"""Boucle : motif d'arrêt et reçu archivé (étape 1.5)

Révision : 0003
Précédente : 0002
Créée le : 2026-12-08 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("boucle", schema=None) as batch_op:
        batch_op.add_column(sa.Column("motif", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("recu", sa.String(length=64), nullable=True))
        batch_op.create_foreign_key(
            batch_op.f("fk_boucle_recu_objet"), "objet", ["recu"], ["empreinte"]
        )
    op.execute("UPDATE boucle SET version_schema = 3")


def downgrade() -> None:
    op.execute("UPDATE boucle SET version_schema = 2")
    with op.batch_alter_table("boucle", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_boucle_recu_objet"), type_="foreignkey")
        batch_op.drop_column("recu")
        batch_op.drop_column("motif")

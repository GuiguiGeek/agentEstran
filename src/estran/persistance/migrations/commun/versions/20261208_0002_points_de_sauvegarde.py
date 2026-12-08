"""Points de sauvegarde : agent et carte à l'origine du point (étape 1.7, EF-SAV-04)

Révision : 0002
Précédente : 0001
Créée le : 2026-12-08 22:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("point_sauvegarde", schema=None) as batch_op:
        batch_op.add_column(sa.Column("agent", sa.String(length=63), nullable=True))
        batch_op.add_column(sa.Column("carte", sa.String(length=26), nullable=True))
    op.execute("UPDATE point_sauvegarde SET version_schema = 2")


def downgrade() -> None:
    op.execute("UPDATE point_sauvegarde SET version_schema = 1")
    with op.batch_alter_table("point_sauvegarde", schema=None) as batch_op:
        batch_op.drop_column("carte")
        batch_op.drop_column("agent")

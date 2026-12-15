"""Nature des souvenirs : fait ou leçon sans décroissance (ADR 0088)

Révision : 0007
Précédente : 0006
Créée le : 2026-12-15 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Les souvenirs existants deviennent des faits : rien ne change pour eux.
    with op.batch_alter_table("souvenir", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("nature", sa.String(length=32), server_default="fait", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("souvenir", schema=None) as batch_op:
        batch_op.drop_column("nature")

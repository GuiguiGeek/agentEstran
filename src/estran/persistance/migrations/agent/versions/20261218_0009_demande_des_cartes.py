"""Mots exacts du propriétaire à l'origine d'une carte, preuve du curateur (ADR 0095)

Révision : 0009
Précédente : 0008
Créée le : 2026-12-18 17:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Les cartes existantes n'ont pas de demande : leur titre et leur description comptent.
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.add_column(sa.Column("demande", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.drop_column("demande")

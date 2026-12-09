"""Planification : file d'entrée, déclenchements et état des déclencheurs (étape 4.6)

Révision : 0004
Précédente : 0003
Créée le : 2026-12-08 22:08:18.965067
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
        "declenchement",
        sa.Column("declencheur", sa.String(length=100), nullable=False),
        sa.Column("cle", sa.String(length=200), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("carte", sa.String(length=26), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_declenchement")),
        sa.UniqueConstraint("declencheur", "cle", name=op.f("uq_declenchement_declencheur_cle")),
    )
    with op.batch_alter_table("declenchement", schema=None) as batch_op:
        batch_op.create_index(
            "ix_declenchement_declencheur_cree", ["declencheur", "cree_le"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_declenchement_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "entree_planification",
        sa.Column("declencheur", sa.String(length=100), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("donnees", sa.JSON(), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("motif", sa.Text(), nullable=True),
        sa.Column("carte", sa.String(length=26), nullable=True),
        sa.Column("recu_le", sa.String(length=27), nullable=False),
        sa.Column("traite_le", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entree_planification")),
    )
    with op.batch_alter_table("entree_planification", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_entree_planification_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(
            "ix_entree_planification_statut_recu", ["statut", "recu_le"], unique=False
        )

    op.create_table(
        "etat_declencheur",
        sa.Column("nom", sa.String(length=100), nullable=False),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("prochaine", sa.String(length=27), nullable=True),
        sa.Column("derniere", sa.String(length=27), nullable=True),
        sa.Column("nb_declenchements", sa.Integer(), nullable=False),
        sa.Column("nb_ignores", sa.Integer(), nullable=False),
        sa.Column("instantane", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_etat_declencheur")),
        sa.UniqueConstraint("nom", name=op.f("uq_etat_declencheur_nom")),
    )
    with op.batch_alter_table("etat_declencheur", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_etat_declencheur_modifie_le"), ["modifie_le"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("etat_declencheur", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_etat_declencheur_modifie_le"))

    op.drop_table("etat_declencheur")
    with op.batch_alter_table("entree_planification", schema=None) as batch_op:
        batch_op.drop_index("ix_entree_planification_statut_recu")
        batch_op.drop_index(batch_op.f("ix_entree_planification_modifie_le"))

    op.drop_table("entree_planification")
    with op.batch_alter_table("declenchement", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_declenchement_modifie_le"))
        batch_op.drop_index("ix_declenchement_declencheur_cree")

    op.drop_table("declenchement")

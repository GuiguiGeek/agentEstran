"""Mémoire, bible, file de validation et trace du curateur (lot 2, ADR 0016)

Révision : 0004
Précédente : 0003
Créée le : 2026-12-08 23:00:00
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
        "delta_curation",
        sa.Column("delta", sa.JSON(), nullable=False),
        sa.Column("erreur", sa.Text(), nullable=False),
        sa.Column("essais", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delta_curation")),
    )
    with op.batch_alter_table("delta_curation", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_delta_curation_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "demande_validation",
        sa.Column("projet", sa.String(length=200), nullable=True),
        sa.Column("motif", sa.String(length=64), nullable=False),
        sa.Column("element", sa.JSON(), nullable=False),
        sa.Column("concernees", sa.JSON(), nullable=False),
        sa.Column("souvenir_id", sa.String(length=26), nullable=True),
        sa.Column("boucle_id", sa.String(length=26), nullable=True),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("reponse", sa.Text(), nullable=True),
        sa.Column("conclue_le", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demande_validation")),
    )
    with op.batch_alter_table("demande_validation", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_demande_validation_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_demande_validation_statut"), ["statut"], unique=False)

    op.create_table(
        "ecriture_curation",
        sa.Column("boucle_id", sa.String(length=26), nullable=True),
        sa.Column("cible", sa.String(length=32), nullable=False),
        sa.Column("id_cible", sa.String(length=26), nullable=False),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("annulee", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ecriture_curation")),
    )
    with op.batch_alter_table("ecriture_curation", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_ecriture_curation_boucle_id"), ["boucle_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_ecriture_curation_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "entree_bible",
        sa.Column("projet", sa.String(length=200), nullable=False),
        sa.Column("nature", sa.String(length=32), nullable=False),
        sa.Column("date", sa.String(length=27), nullable=False),
        sa.Column("carte_id", sa.String(length=26), nullable=True),
        sa.Column("boucle_id", sa.String(length=26), nullable=True),
        sa.Column("enonce", sa.Text(), nullable=False),
        sa.Column("alternatives", sa.JSON(), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("auteur", sa.String(length=200), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("remplacee_par", sa.String(length=26), nullable=True),
        sa.Column("cible", sa.String(length=26), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("cle", sa.String(length=200), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entree_bible")),
        sa.UniqueConstraint("cle", name=op.f("uq_entree_bible_cle")),
    )
    with op.batch_alter_table("entree_bible", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_entree_bible_cible"), ["cible"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_entree_bible_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_entree_bible_projet"), ["projet"], unique=False)

    op.create_table(
        "souvenir",
        sa.Column("etage", sa.String(length=32), nullable=False),
        sa.Column("projet", sa.String(length=200), nullable=True),
        sa.Column("contenu", sa.Text(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("confiance", sa.Double(), nullable=False),
        sa.Column("usages", sa.Integer(), nullable=False),
        sa.Column("dernier_usage", sa.String(length=27), nullable=True),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("remplace_par", sa.String(length=26), nullable=True),
        sa.Column("vecteur", sa.LargeBinary(), nullable=True),
        sa.Column("modele_vecteur", sa.String(length=200), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.CheckConstraint("confiance BETWEEN 0 AND 1", name=op.f("ck_souvenir_confiance")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_souvenir")),
    )
    with op.batch_alter_table("souvenir", schema=None) as batch_op:
        batch_op.create_index("ix_souvenir_etage_statut", ["etage", "statut"], unique=False)
        batch_op.create_index(batch_op.f("ix_souvenir_modifie_le"), ["modifie_le"], unique=False)
        batch_op.create_index(batch_op.f("ix_souvenir_projet"), ["projet"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("souvenir", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_souvenir_projet"))
        batch_op.drop_index(batch_op.f("ix_souvenir_modifie_le"))
        batch_op.drop_index("ix_souvenir_etage_statut")

    op.drop_table("souvenir")
    with op.batch_alter_table("entree_bible", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_entree_bible_projet"))
        batch_op.drop_index(batch_op.f("ix_entree_bible_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_entree_bible_cible"))

    op.drop_table("entree_bible")
    with op.batch_alter_table("ecriture_curation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_ecriture_curation_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_ecriture_curation_boucle_id"))

    op.drop_table("ecriture_curation")
    with op.batch_alter_table("demande_validation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_demande_validation_statut"))
        batch_op.drop_index(batch_op.f("ix_demande_validation_modifie_le"))

    op.drop_table("demande_validation")
    with op.batch_alter_table("delta_curation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_delta_curation_modifie_le"))

    op.drop_table("delta_curation")

"""Contrôle : demandes d'approbation, journal chaîné et consommation (lot 4)

Révision : 0003
Précédente : 0002
Créée le : 2026-12-08 21:28:11.184267
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alerte_budget",
        sa.Column("cle", sa.String(length=255), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerte_budget")),
        sa.UniqueConstraint("cle", name=op.f("uq_alerte_budget_cle")),
    )
    with op.batch_alter_table("alerte_budget", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_alerte_budget_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "consommation",
        sa.Column("date", sa.String(length=27), nullable=False),
        sa.Column("agent", sa.String(length=63), nullable=False),
        sa.Column("projet", sa.String(length=200), nullable=True),
        sa.Column("carte", sa.String(length=26), nullable=True),
        sa.Column("boucle", sa.String(length=26), nullable=True),
        sa.Column("modele", sa.String(length=200), nullable=False),
        sa.Column("tokens_entree", sa.Integer(), nullable=False),
        sa.Column("tokens_sortie", sa.Integer(), nullable=False),
        sa.Column("cout", sa.Double(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consommation")),
    )
    with op.batch_alter_table("consommation", schema=None) as batch_op:
        batch_op.create_index("ix_consommation_agent_date", ["agent", "date"], unique=False)
        batch_op.create_index(batch_op.f("ix_consommation_carte"), ["carte"], unique=False)
        batch_op.create_index(batch_op.f("ix_consommation_date"), ["date"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_consommation_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index("ix_consommation_projet_date", ["projet", "date"], unique=False)

    op.create_table(
        "demande_approbation",
        sa.Column("agent", sa.String(length=63), nullable=False),
        sa.Column("projet", sa.String(length=200), nullable=False),
        sa.Column("carte", sa.String(length=26), nullable=False),
        sa.Column("titre_carte", sa.Text(), nullable=False),
        sa.Column("boucle", sa.String(length=26), nullable=False),
        sa.Column("nature", sa.String(length=32), nullable=False),
        sa.Column("cle", sa.String(length=200), nullable=False),
        sa.Column("outil", sa.String(length=200), nullable=True),
        sa.Column("parametres", sa.JSON(), nullable=False),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("raison", sa.Text(), nullable=False),
        sa.Column("cout_estime", sa.Double(), nullable=True),
        sa.Column("consequences", sa.Text(), nullable=False),
        sa.Column("expiration", sa.String(length=27), nullable=True),
        sa.Column("reponse", sa.String(length=16), nullable=True),
        sa.Column("auteur", sa.String(length=200), nullable=True),
        sa.Column("canal", sa.String(length=64), nullable=True),
        sa.Column("commentaire", sa.Text(), nullable=False),
        sa.Column("repondu_le", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demande_approbation")),
    )
    with op.batch_alter_table("demande_approbation", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_demande_approbation_agent"), ["agent"], unique=False)
        batch_op.create_index("ix_demande_approbation_boucle_cle", ["boucle", "cle"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_demande_approbation_expiration"), ["expiration"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_demande_approbation_modifie_le"), ["modifie_le"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_demande_approbation_reponse"), ["reponse"], unique=False
        )

    op.create_table(
        "journal_controle",
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("demande", sa.String(length=26), nullable=True),
        sa.Column("contenu", sa.JSON(), nullable=False),
        sa.Column("empreinte_precedente", sa.String(length=64), nullable=False),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_controle")),
        sa.UniqueConstraint("empreinte", name=op.f("uq_journal_controle_empreinte")),
        sa.UniqueConstraint("rang", name=op.f("uq_journal_controle_rang")),
    )
    with op.batch_alter_table("journal_controle", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_journal_controle_demande"), ["demande"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_journal_controle_modifie_le"), ["modifie_le"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("journal_controle", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_journal_controle_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_journal_controle_demande"))

    op.drop_table("journal_controle")
    with op.batch_alter_table("demande_approbation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_demande_approbation_reponse"))
        batch_op.drop_index(batch_op.f("ix_demande_approbation_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_demande_approbation_expiration"))
        batch_op.drop_index("ix_demande_approbation_boucle_cle")
        batch_op.drop_index(batch_op.f("ix_demande_approbation_agent"))

    op.drop_table("demande_approbation")
    with op.batch_alter_table("consommation", schema=None) as batch_op:
        batch_op.drop_index("ix_consommation_projet_date")
        batch_op.drop_index(batch_op.f("ix_consommation_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_consommation_date"))
        batch_op.drop_index(batch_op.f("ix_consommation_carte"))
        batch_op.drop_index("ix_consommation_agent_date")

    op.drop_table("consommation")
    with op.batch_alter_table("alerte_budget", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_alerte_budget_modifie_le"))

    op.drop_table("alerte_budget")

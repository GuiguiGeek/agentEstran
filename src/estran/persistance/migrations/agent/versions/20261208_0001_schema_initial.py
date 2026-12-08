"""Schéma initial

Révision : 0001
Précédente : aucune
Créée le : 2026-12-08 20:11:49.079201
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "objet",
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("taille", sa.Integer(), nullable=False),
        sa.Column("nature", sa.String(length=32), nullable=False),
        sa.Column("type_media", sa.String(length=127), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_objet")),
        sa.UniqueConstraint("empreinte", name=op.f("uq_objet_empreinte")),
    )
    with op.batch_alter_table("objet", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_objet_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "projet",
        sa.Column("nom", sa.String(length=200), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("dossiers_autorises", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projet")),
        sa.UniqueConstraint("nom", name=op.f("uq_projet_nom")),
    )
    with op.batch_alter_table("projet", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_projet_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "carte",
        sa.Column("projet_id", sa.String(length=26), nullable=False),
        sa.Column("parent_id", sa.String(length=26), nullable=True),
        sa.Column("titre", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("priorite", sa.Integer(), nullable=False),
        sa.Column("etat", sa.String(length=32), nullable=False),
        sa.Column("niveau", sa.String(length=32), nullable=True),
        sa.Column("budget", sa.Double(), nullable=True),
        sa.Column("echeance", sa.String(length=27), nullable=True),
        sa.Column("criteres", sa.JSON(), nullable=False),
        sa.Column("mode_validation", sa.String(length=32), nullable=False),
        sa.Column("verrou_agent", sa.String(length=63), nullable=True),
        sa.Column("verrou_echeance", sa.String(length=27), nullable=True),
        sa.Column("nb_escalades", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.CheckConstraint("priorite BETWEEN 1 AND 5", name=op.f("ck_carte_priorite")),
        sa.ForeignKeyConstraint(["parent_id"], ["carte.id"], name=op.f("fk_carte_parent_id_carte")),
        sa.ForeignKeyConstraint(
            ["projet_id"], ["projet.id"], name=op.f("fk_carte_projet_id_projet")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carte")),
    )
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_carte_etat"), ["etat"], unique=False)
        batch_op.create_index(batch_op.f("ix_carte_modifie_le"), ["modifie_le"], unique=False)
        batch_op.create_index(batch_op.f("ix_carte_projet_id"), ["projet_id"], unique=False)

    op.create_table(
        "boucle",
        sa.Column("carte_id", sa.String(length=26), nullable=False),
        sa.Column("debut", sa.String(length=27), nullable=False),
        sa.Column("fin", sa.String(length=27), nullable=True),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("niveau", sa.String(length=32), nullable=True),
        sa.Column("modele", sa.String(length=200), nullable=True),
        sa.Column("cout", sa.Double(), nullable=False),
        sa.Column("tokens_entree", sa.Integer(), nullable=False),
        sa.Column("tokens_sortie", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["carte_id"], ["carte.id"], name=op.f("fk_boucle_carte_id_carte")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_boucle")),
    )
    with op.batch_alter_table("boucle", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_boucle_carte_id"), ["carte_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_boucle_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "dependance",
        sa.Column("carte_id", sa.String(length=26), nullable=False),
        sa.Column("carte_requise_id", sa.String(length=26), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["carte_id"],
            ["carte.id"],
            name=op.f("fk_dependance_carte_id_carte"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["carte_requise_id"],
            ["carte.id"],
            name=op.f("fk_dependance_carte_requise_id_carte"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dependance")),
        sa.UniqueConstraint(
            "carte_id", "carte_requise_id", name=op.f("uq_dependance_carte_id_carte_requise_id")
        ),
    )
    with op.batch_alter_table("dependance", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dependance_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "action",
        sa.Column("boucle_id", sa.String(length=26), nullable=False),
        sa.Column("outil", sa.String(length=200), nullable=False),
        sa.Column("parametres_masques", sa.JSON(), nullable=False),
        sa.Column("cle_idempotence", sa.String(length=200), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("resultat", sa.String(length=64), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["boucle_id"], ["boucle.id"], name=op.f("fk_action_boucle_id_boucle")
        ),
        sa.ForeignKeyConstraint(
            ["resultat"], ["objet.empreinte"], name=op.f("fk_action_resultat_objet")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_action")),
        sa.UniqueConstraint("cle_idempotence", name=op.f("uq_action_cle_idempotence")),
    )
    with op.batch_alter_table("action", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_action_boucle_id"), ["boucle_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_action_modifie_le"), ["modifie_le"], unique=False)
        batch_op.create_index(batch_op.f("ix_action_statut"), ["statut"], unique=False)

    op.create_table(
        "point_reprise",
        sa.Column("boucle_id", sa.String(length=26), nullable=False),
        sa.Column("etape", sa.String(length=64), nullable=False),
        sa.Column("contexte", sa.String(length=64), nullable=True),
        sa.Column("actions_en_cours", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["boucle_id"], ["boucle.id"], name=op.f("fk_point_reprise_boucle_id_boucle")
        ),
        sa.ForeignKeyConstraint(
            ["contexte"], ["objet.empreinte"], name=op.f("fk_point_reprise_contexte_objet")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_point_reprise")),
    )
    with op.batch_alter_table("point_reprise", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_point_reprise_boucle_id"), ["boucle_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_point_reprise_modifie_le"), ["modifie_le"], unique=False
        )

    op.create_table(
        "tour",
        sa.Column("boucle_id", sa.String(length=26), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("messages", sa.String(length=64), nullable=True),
        sa.Column("appels_outils", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["boucle_id"], ["boucle.id"], name=op.f("fk_tour_boucle_id_boucle")
        ),
        sa.ForeignKeyConstraint(
            ["messages"], ["objet.empreinte"], name=op.f("fk_tour_messages_objet")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tour")),
        sa.UniqueConstraint("boucle_id", "rang", name=op.f("uq_tour_boucle_id_rang")),
    )
    with op.batch_alter_table("tour", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_tour_modifie_le"), ["modifie_le"], unique=False)

    op.create_table(
        "approbation",
        sa.Column("action_id", sa.String(length=26), nullable=False),
        sa.Column("demande", sa.Text(), nullable=False),
        sa.Column("canal", sa.String(length=64), nullable=False),
        sa.Column("reponse", sa.String(length=32), nullable=True),
        sa.Column("auteur", sa.String(length=200), nullable=True),
        sa.Column("repondu_le", sa.String(length=27), nullable=True),
        sa.Column("expiration", sa.String(length=27), nullable=True),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("cree_le", sa.String(length=27), nullable=False),
        sa.Column("modifie_le", sa.String(length=27), nullable=False),
        sa.Column("version_schema", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["action_id"], ["action.id"], name=op.f("fk_approbation_action_id_action")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approbation")),
    )
    with op.batch_alter_table("approbation", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_approbation_action_id"), ["action_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_approbation_modifie_le"), ["modifie_le"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("approbation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_approbation_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_approbation_action_id"))

    op.drop_table("approbation")
    with op.batch_alter_table("tour", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tour_modifie_le"))

    op.drop_table("tour")
    with op.batch_alter_table("point_reprise", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_point_reprise_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_point_reprise_boucle_id"))

    op.drop_table("point_reprise")
    with op.batch_alter_table("action", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_action_statut"))
        batch_op.drop_index(batch_op.f("ix_action_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_action_boucle_id"))

    op.drop_table("action")
    with op.batch_alter_table("dependance", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_dependance_modifie_le"))

    op.drop_table("dependance")
    with op.batch_alter_table("boucle", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_boucle_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_boucle_carte_id"))

    op.drop_table("boucle")
    with op.batch_alter_table("carte", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_carte_projet_id"))
        batch_op.drop_index(batch_op.f("ix_carte_modifie_le"))
        batch_op.drop_index(batch_op.f("ix_carte_etat"))

    op.drop_table("carte")
    with op.batch_alter_table("projet", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_projet_modifie_le"))

    op.drop_table("projet")
    with op.batch_alter_table("objet", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_objet_modifie_le"))

    op.drop_table("objet")

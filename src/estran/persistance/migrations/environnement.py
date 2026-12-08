"""Environnement Alembic partagé par les deux suites de migrations.

La connexion est fournie par ``estran.persistance.migration`` : Alembic n'ouvre jamais la
base lui-même, ce qui garde les réglages WAL et le contrôle des clés étrangères.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import Connection, MetaData


def executer(cible: MetaData) -> None:
    connexion: Connection | None = context.config.attributes.get("connexion")
    if connexion is None:
        raise RuntimeError(
            "Les migrations d'Estran se lancent par « estran donnees migrer », "
            "pas directement par la commande alembic."
        )
    context.configure(
        connection=connexion,
        target_metadata=cible,
        # SQLite ne sait pas modifier une colonne : Alembic recrée la table (mode batch).
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()

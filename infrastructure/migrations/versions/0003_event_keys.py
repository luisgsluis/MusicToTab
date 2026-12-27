"""Identidad estable de eventos entre versiones (clave `key`), para ediciones y merges (F2.9)

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("musical_events", sa.Column("key", sa.String(64), nullable=True))
    op.create_index("ix_musical_events_key", "musical_events", ["key"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE musical_events SET key = 'evt_' || substr(replace(id::text, '-', ''), 1, 16) "
            "WHERE key IS NULL"
        )


def downgrade() -> None:
    op.drop_index("ix_musical_events_key", table_name="musical_events")
    op.drop_column("musical_events", "key")

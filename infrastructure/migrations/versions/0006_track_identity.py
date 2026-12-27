"""Identidad detectada y presentación editable de las pistas MIDI

Revision ID: 0006
Revises: 0005
Create Date: 2026-08-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tracks", sa.Column("source_instrument", sa.String(32), nullable=True))
    op.add_column("tracks", sa.Column("display_name", sa.String(255), nullable=True))
    op.execute("UPDATE tracks SET source_instrument = instrument WHERE source_instrument IS NULL")


def downgrade() -> None:
    op.drop_column("tracks", "display_name")
    op.drop_column("tracks", "source_instrument")

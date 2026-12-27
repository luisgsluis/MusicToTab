"""Detalle legible del progreso de la etapa en curso (para operaciones largas)

Revision ID: 0004
Revises: 0003
Create Date: 2026-08-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("processing_jobs", sa.Column("detail", sa.String(256), nullable=True))


def downgrade() -> None:
    op.drop_column("processing_jobs", "detail")

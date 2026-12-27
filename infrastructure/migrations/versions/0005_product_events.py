"""Telemetría anónima y consentida de producto (IM-305)

Revision ID: 0005
Revises: 0004
Create Date: 2026-08-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "product_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("instrument", sa.String(32), nullable=False),
        sa.Column("effective_profile", sa.String(16), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_product_events_name", "product_events", ["name"])
    op.create_index("ix_product_events_instrument", "product_events", ["instrument"])
    op.create_index(
        "ix_product_events_effective_profile", "product_events", ["effective_profile"]
    )


def downgrade() -> None:
    op.drop_index("ix_product_events_effective_profile", table_name="product_events")
    op.drop_index("ix_product_events_instrument", table_name="product_events")
    op.drop_index("ix_product_events_name", table_name="product_events")
    op.drop_table("product_events")

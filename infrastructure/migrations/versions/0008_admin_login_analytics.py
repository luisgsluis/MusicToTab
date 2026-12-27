"""Historial de accesos para el panel administrativo.

Revision ID: 0008
Revises: 0007
Create Date: 2026-08-31
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "login_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False, server_default="google"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_login_events_user_id", "login_events", ["user_id"])
    op.create_index("ix_login_events_created_at", "login_events", ["created_at"])

    # Antes de esta migración sólo existía `last_login_at`. Se conserva ese último acceso como
    # punto inicial; el historial completo se registra a partir de ahora.
    connection = op.get_bind()
    previous = connection.execute(
        sa.text("SELECT id, last_login_at FROM users WHERE last_login_at IS NOT NULL")
    ).all()
    if previous:
        login_events = sa.table(
            "login_events",
            sa.column("id", sa.Uuid()),
            sa.column("user_id", sa.Uuid()),
            sa.column("provider", sa.String()),
            sa.column("created_at", sa.DateTime(timezone=True)),
        )
        op.bulk_insert(
            login_events,
            [
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "provider": "google_legacy",
                    "created_at": last_login_at,
                }
                for user_id, last_login_at in previous
            ],
        )


def downgrade() -> None:
    op.drop_index("ix_login_events_created_at", table_name="login_events")
    op.drop_index("ix_login_events_user_id", table_name="login_events")
    op.drop_table("login_events")

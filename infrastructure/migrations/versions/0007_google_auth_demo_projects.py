"""Identidad Google y proyectos demo por usuario.

Revision ID: 0007
Revises: 0006
Create Date: 2026-08-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("display_name", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("avatar_url", sa.String(1024), nullable=True))
    op.add_column(
        "users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)

    op.add_column(
        "projects",
        sa.Column(
            "is_demo_template", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "projects", sa.Column("demo_source_project_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_projects_demo_source",
        "projects",
        "projects",
        ["demo_source_project_id"],
        ["id"],
    )
    op.create_index(
        "ix_projects_is_demo_template", "projects", ["is_demo_template"], unique=False
    )
    op.create_index(
        "ix_projects_demo_source_project_id",
        "projects",
        ["demo_source_project_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_projects_owner_demo_source",
        "projects",
        ["owner_id", "demo_source_project_id"],
    )

    # El contenido existente en el momento de aplicar esta migración se convierte en el
    # catálogo de demos. Los proyectos creados después conservan el valor False por defecto.
    op.execute(
        "UPDATE projects SET is_demo_template = TRUE "
        "WHERE status <> 'deleted' AND demo_source_project_id IS NULL"
    )


def downgrade() -> None:
    op.drop_constraint("uq_projects_owner_demo_source", "projects", type_="unique")
    op.drop_index("ix_projects_demo_source_project_id", table_name="projects")
    op.drop_index("ix_projects_is_demo_template", table_name="projects")
    op.drop_constraint("fk_projects_demo_source", "projects", type_="foreignkey")
    op.drop_column("projects", "demo_source_project_id")
    op.drop_column("projects", "is_demo_template")

    op.drop_index("ix_users_google_sub", table_name="users")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "avatar_url")
    op.drop_column("users", "display_name")
    op.drop_column("users", "google_sub")

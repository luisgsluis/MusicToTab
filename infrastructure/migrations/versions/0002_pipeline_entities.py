"""Entidades de la canalización: proyectos, assets, trabajos, artefactos, pistas, versiones,
eventos y exportaciones (§8.1)

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def _ts(name: str, onupdate: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("settings", JSONType, nullable=False, server_default="{}"),
        _ts("created_at"),
        _ts("updated_at"),
    )
    op.create_table(
        "audio_assets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False, index=True
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("uri", sa.String(1024), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("original_filename", sa.String(512)),
        sa.Column("mime", sa.String(128)),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column("hash", sa.String(64), index=True),
        sa.Column("duration_seconds", sa.Float()),
        sa.Column("sample_rate", sa.Integer()),
        sa.Column("channels", sa.Integer()),
        sa.Column("stem_name", sa.String(32)),
        sa.Column("parent_asset_id", sa.Uuid(), sa.ForeignKey("audio_assets.id")),
        sa.Column("meta", JSONType, nullable=False, server_default="{}"),
        _ts("created_at"),
    )
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False, index=True
        ),
        sa.Column("kind", sa.String(32), nullable=False, server_default="transcription"),
        sa.Column("state", sa.String(32), nullable=False, server_default="created", index=True),
        sa.Column("stage", sa.String(32)),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("error", sa.String(2000)),
        sa.Column("params", JSONType, nullable=False, server_default="{}"),
        sa.Column("stage_results", JSONType, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(128), unique=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("trace_id", sa.String(64)),
        _ts("created_at"),
        _ts("updated_at"),
    )
    op.create_table(
        "stage_artifacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False, index=True
        ),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("idem_key", sa.String(64), nullable=False, unique=True),
        sa.Column("output", JSONType, nullable=False, server_default="{}"),
        _ts("created_at"),
    )
    op.create_table(
        "tracks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False, index=True
        ),
        sa.Column("instrument", sa.String(32), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="transcription"),
        sa.Column("tuning", JSONType),
        sa.Column("model_ref", sa.String(128)),
        _ts("created_at"),
    )
    op.create_table(
        "score_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("track_id", sa.Uuid(), sa.ForeignKey("tracks.id"), nullable=False, index=True),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("score_versions.id")),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
        sa.Column("parameters", JSONType, nullable=False, server_default="{}"),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("processing_jobs.id")),
        _ts("created_at"),
    )
    op.create_table(
        "musical_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "score_version_id",
            sa.Uuid(),
            sa.ForeignKey("score_versions.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("track_id", sa.Uuid(), sa.ForeignKey("tracks.id"), nullable=False, index=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("time_seconds", sa.Float(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("measure", sa.Integer()),
        sa.Column("beat", sa.Float()),
        sa.Column("pitch_midi", sa.Integer()),
        sa.Column("velocity", sa.Integer()),
        sa.Column("drum_class", sa.String(32)),
        sa.Column("bpm", sa.Float()),
        sa.Column("numerator", sa.Integer()),
        sa.Column("denominator", sa.Integer()),
        sa.Column("confidence", JSONType),
        sa.Column("notation", JSONType),
        sa.Column("tablature", JSONType),
        sa.Column("provenance", JSONType),
    )
    op.create_table(
        "exports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False, index=True
        ),
        sa.Column("score_version_id", sa.Uuid(), sa.ForeignKey("score_versions.id")),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("uri", sa.String(1024), nullable=False),
        sa.Column("checksum", sa.String(64)),
        sa.Column("status", sa.String(32), nullable=False, server_default="ready"),
        _ts("created_at"),
    )


def downgrade() -> None:
    for table in (
        "exports",
        "musical_events",
        "score_versions",
        "tracks",
        "stage_artifacts",
        "processing_jobs",
        "audio_assets",
        "projects",
    ):
        op.drop_table(table)

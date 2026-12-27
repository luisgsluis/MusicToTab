"""Modelo de datos (§8.1 del diseño).

Los artefactos binarios viven en el almacén de objetos (ADR-0004); aquí solo metadatos,
estado transaccional y los eventos musicales (fuente de verdad, ADR-0003).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mtt_core.db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    avatar_url: Mapped[str | None] = mapped_column(String(1024))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LoginEvent(Base):
    """Historial de autenticaciones correctas para el panel administrativo."""

    __tablename__ = "login_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="google")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint(
            "owner_id", "demo_source_project_id", name="uq_projects_owner_demo_source"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    is_demo_template: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    demo_source_project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ProductEvent(Base):
    """Evento agregado de producto sin identificadores de usuario, proyecto ni audio (IM-305)."""

    __tablename__ = "product_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(64), index=True)
    instrument: Mapped[str] = mapped_column(String(32), default="unknown", index=True)
    effective_profile: Mapped[str] = mapped_column(String(16), default="unknown", index=True)
    value: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AudioAsset(Base):
    """Original, normalizado, stem, preview o forma de onda (§8.1)."""

    __tablename__ = "audio_assets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # original|normalized|stem|preview|waveform
    uri: Mapped[str] = mapped_column(String(1024))  # clave en el almacén de objetos
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending|ready|failed
    original_filename: Mapped[str | None] = mapped_column(String(512))
    mime: Mapped[str | None] = mapped_column(String(128))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    hash: Mapped[str | None] = mapped_column(String(64), index=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    stem_name: Mapped[str | None] = mapped_column(String(32))
    parent_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audio_assets.id"))
    meta: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProcessingJob(Base):
    """Estado de un workflow y sus etapas (§8.1, §10)."""

    __tablename__ = "processing_jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="transcription")
    state: Mapped[str] = mapped_column(String(32), default="created", index=True)
    stage: Mapped[str | None] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(String(256))  # progreso legible de la etapa en curso
    progress: Mapped[int] = mapped_column(Integer, default=0)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    error: Mapped[str | None] = mapped_column(String(2000))
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    stage_results: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class StageArtifact(Base):
    """Resultado de una etapa indexado por clave de idempotencia (§10.1)."""

    __tablename__ = "stage_artifacts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    stage: Mapped[str] = mapped_column(String(32))
    idem_key: Mapped[str] = mapped_column(String(64), unique=True)
    output: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Track(Base):
    """Pista instrumental (transcripción) o arreglo (§7.5)."""

    __tablename__ = "tracks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    # ``source_instrument`` conserva la identidad detectada por el modelo. ``instrument``
    # es la asignación musical elegida por el usuario (sonido, partitura y exportación).
    # Separarlas permite reasignar, por ejemplo, un piano a un oboe sin perder la pista que
    # debe sustituirse cuando una transcripción posterior vuelva a detectar el piano.
    source_instrument: Mapped[str | None] = mapped_column(String(32))
    instrument: Mapped[str] = mapped_column(String(32))
    display_name: Mapped[str | None] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(32), default="transcription")
    tuning: Mapped[list[str] | None] = mapped_column(JSONType)
    model_ref: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    versions: Mapped[list["ScoreVersion"]] = relationship(
        back_populates="track", order_by="ScoreVersion.revision"
    )


class ScoreVersion(Base):
    """Versión inmutable de una pista (§8.3)."""

    __tablename__ = "score_versions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("score_versions.id"))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("processing_jobs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    track: Mapped[Track] = relationship(back_populates="versions")


class MusicalEventRow(Base):
    """Persistencia del MusicalEvent del esquema interno (§8.2)."""

    __tablename__ = "musical_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    score_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("score_versions.id"), index=True)
    track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracks.id"), index=True)
    key: Mapped[str | None] = mapped_column(String(64), index=True)  # identidad entre versiones
    type: Mapped[str] = mapped_column(String(32))
    time_seconds: Mapped[float] = mapped_column(Float)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    measure: Mapped[int | None] = mapped_column(Integer)
    beat: Mapped[float | None] = mapped_column(Float)
    pitch_midi: Mapped[int | None] = mapped_column(Integer)
    velocity: Mapped[int | None] = mapped_column(Integer)
    drum_class: Mapped[str | None] = mapped_column(String(32))
    bpm: Mapped[float | None] = mapped_column(Float)
    numerator: Mapped[int | None] = mapped_column(Integer)
    denominator: Mapped[int | None] = mapped_column(Integer)
    confidence: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    notation: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    tablature: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONType)


class Export(Base):
    __tablename__ = "exports"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    score_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("score_versions.id"))
    format: Mapped[str] = mapped_column(String(16))
    uri: Mapped[str] = mapped_column(String(1024))
    checksum: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

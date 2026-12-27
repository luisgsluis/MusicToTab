"""Construcción ligera de exportaciones desde filas persistidas.

Estas funciones forman parte del plano HTTP y no deben importar el pipeline de inferencia.
"""

import uuid

from mtt_core.models import MusicalEventRow, ScoreVersion, Track
from music_schema import MusicalEvent
from notation_engine import PartSpec, events_to_midi, events_to_musicxml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def row_to_event(row: MusicalEventRow) -> MusicalEvent:
    return MusicalEvent.model_validate(
        {
            "id": row.key or str(row.id),
            "track_id": str(row.track_id),
            "type": row.type,
            "time_seconds": row.time_seconds,
            "duration_seconds": row.duration_seconds,
            "measure": row.measure,
            "beat": row.beat,
            "pitch_midi": row.pitch_midi,
            "velocity": row.velocity,
            "drum_class": row.drum_class,
            "bpm": row.bpm,
            "numerator": row.numerator,
            "denominator": row.denominator,
            "confidence": row.confidence,
            "notation": row.notation,
            "tablature": row.tablature,
            "provenance": row.provenance,
        }
    )


async def load_version_events(
    session: AsyncSession, score_version_id: uuid.UUID
) -> list[MusicalEvent]:
    rows = await session.scalars(
        select(MusicalEventRow)
        .where(MusicalEventRow.score_version_id == score_version_id)
        .order_by(MusicalEventRow.time_seconds)
    )
    return [row_to_event(row) for row in rows]


async def build_midi_export(
    session: AsyncSession,
    project_id: uuid.UUID,
    version_ids: list[uuid.UUID],
    tempo_bpm: float,
    numerator: int,
    denominator: int,
    quantized: bool = False,
) -> tuple[bytes, list[tuple[str, list[MusicalEvent]]]]:
    del project_id  # Conserva el contrato existente; la selección se hace mediante version_ids.
    tracks: list[tuple[str, list[MusicalEvent]]] = []
    for version_id in version_ids:
        version = await session.get(ScoreVersion, version_id)
        if version is None:
            continue
        track = await session.get(Track, version.track_id)
        events = await load_version_events(session, version_id)
        tracks.append((track.instrument if track else "unknown", events))
    data = events_to_midi(
        tracks,
        tempo_bpm=tempo_bpm,
        numerator=numerator,
        denominator=denominator,
        quantized=quantized,
    )
    return data, tracks


async def part_spec_for_version(
    session: AsyncSession, version: ScoreVersion, include_tab: bool = False
) -> PartSpec:
    track = await session.get(Track, version.track_id)
    events = await load_version_events(session, version.id)
    key_info = (version.parameters or {}).get("key") or {}
    key = (key_info["tonic"], key_info["mode"]) if key_info.get("tonic") else None
    return PartSpec(
        instrument=track.instrument if track else "unknown",
        events=events,
        tuning=track.tuning if track else None,
        key=key,
        include_tab=include_tab and any(event.tablature is not None for event in events),
    )


async def build_musicxml_export(
    session: AsyncSession,
    version_ids: list[uuid.UUID],
    title: str | None = None,
    color_by_confidence: bool = False,
    include_tab: bool = True,
) -> str:
    parts = []
    for version_id in version_ids:
        version = await session.get(ScoreVersion, version_id)
        if version is not None:
            parts.append(await part_spec_for_version(session, version, include_tab))
    return events_to_musicxml(parts, title=title, color_by_confidence=color_by_confidence)

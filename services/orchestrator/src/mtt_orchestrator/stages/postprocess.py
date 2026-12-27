"""Etapa 6 — Notación (§5.1, §6.5): limpieza, cuantización y persistencia de eventos."""

import uuid
from datetime import UTC, datetime
from typing import Any

from mtt_core.models import MusicalEventRow, ScoreVersion, Track
from music_schema import EventType, MusicalEvent, Provenance
from notation_engine import (
    BeatGrid,
    clean_hits,
    clean_notes,
    estimate_key,
    fuse_repeated_bass,
    grid_events,
    notate_piano,
    quantize_hits,
    quantize_notes,
    refine_grid,
)
from notation_engine.tablature import attach_tablature, config_for, string_family
from sqlalchemy import select

from mtt_orchestrator.pipeline import StageContext, StageSpec, register_stage
from mtt_orchestrator.stages.common import get_json, requested_instruments
from mtt_orchestrator.stages.publish import load_version_events

NOTATION_VERSION = "notation-6-meter"

# Perfil conservador para que la partitura refleje las voces principales del detector sin
# convertir activaciones fugaces de baja energía en semicorcheas accesorias. Los tiempos que
# sobreviven continúan siendo los tiempos absolutos originales, usados también por el player.
READABLE_NOTE_CLEANUP = {
    "min_duration": 0.10,
    "min_confidence": 0.35,
    "merge_gap": 0.08,
    "rearticulation_confidence": 0.65,
    "short_note_duration": 0.18,
    "short_note_confidence": 0.42,
}


def note_cleanup_for(
    instrument: str, engine: str, model_name: str | None = None
) -> dict[str, float]:
    family = _instrument_family(instrument)
    if model_name == "high-resolution-piano-crnn":
        # El modelo especializado ya decide ataques y finales a 100 fps. Conservar sus notas
        # breves evita borrar rearticulaciones rápidas que se producen mientras sigue el pedal.
        return {
            "min_duration": 0.025,
            "min_confidence": 0.0,
            "merge_gap": 0.0,
            "rearticulation_confidence": 0.0,
            "short_note_duration": 0.0,
            "short_note_confidence": 0.0,
        }
    if family in {"piano", "guitar"}:
        cleanup = dict(READABLE_NOTE_CLEANUP)
        if engine == "muscriptor":
            cleanup["rearticulation_confidence"] = 0.0
        return cleanup
    return {}


def _instrument_family(instrument: str) -> str:
    if instrument in {"lead_guitar", "rhythm_guitar"}:
        return instrument
    if "piano" in instrument:
        return "piano"
    if "guitar" in instrument:
        return "guitar"
    if "bass" in instrument:
        return "bass"
    return instrument


async def key_inputs(ctx: StageContext) -> dict[str, Any]:
    return {
        "transcribe": ctx.results["transcribe"],
        "analysis": ctx.results["analyze"]["analysis_key"],
        "notation": ctx.params.get("notation", {}),
        "version": NOTATION_VERSION,
        "job": str(ctx.job.id),  # cada trabajo produce su propia versión de partitura
    }


def _subdivisions(notation: dict[str, Any]) -> tuple[int, ...]:
    mode = notation.get("quantization", "adaptive")
    if mode == "straight":
        return (4,)
    if mode == "triplets":
        return (3,)
    return (4, 3)


async def _get_or_create_track(
    ctx: StageContext, instrument: str, tuning: Any, model: str
) -> Track:
    engine = str(ctx.params.get("transcription_engine") or "separation")
    source_type = f"transcription:{engine}"
    # La identidad detectada es estable aunque el usuario cambie el instrumento de reproducción.
    # También se reconocen pistas anteriores a source_instrument y variantes de la misma familia
    # (p. ej. acoustic_piano/electric_piano) para no crear duplicados entre ejecuciones.
    candidates = (
        await ctx.session.scalars(
            select(Track)
            .where(
                Track.project_id == ctx.project.id,
                Track.source_type.like("transcription%"),
            )
            .order_by(Track.created_at.desc())
        )
    ).all()
    track = next(
        (
            candidate
            for candidate in candidates
            if _instrument_family(candidate.source_instrument or candidate.instrument)
            == _instrument_family(instrument)
        ),
        None,
    )
    if track is None:
        track = Track(
            project_id=ctx.project.id,
            source_instrument=instrument,
            instrument=instrument,
            source_type=source_type,
            tuning=tuning,
            model_ref=model,
        )
        ctx.session.add(track)
        await ctx.session.flush()
    else:
        follows_detection = (
            track.source_instrument is None or track.instrument == track.source_instrument
        )
        track.source_instrument = instrument
        if follows_detection:
            track.instrument = instrument
        track.source_type = source_type
        if tuning is not None:
            track.tuning = tuning
        track.model_ref = model
    return track


def _row(event: MusicalEvent, version_id: uuid.UUID, track_id: uuid.UUID) -> MusicalEventRow:
    return MusicalEventRow(
        score_version_id=version_id,
        track_id=track_id,
        key=event.id,
        type=event.type.value,
        time_seconds=event.time_seconds,
        duration_seconds=event.duration_seconds,
        measure=event.measure,
        beat=event.beat,
        pitch_midi=event.pitch_midi,
        velocity=event.velocity,
        drum_class=event.drum_class.value if event.drum_class else None,
        bpm=event.bpm,
        numerator=event.numerator,
        denominator=event.denominator,
        confidence=event.confidence.model_dump(exclude_none=True) if event.confidence else None,
        notation=event.notation.model_dump(exclude_none=True) if event.notation else None,
        tablature=event.tablature.model_dump(exclude_none=True) if event.tablature else None,
        provenance=event.provenance.model_dump(mode="json", exclude_none=True)
        if event.provenance
        else None,
    )


MIN_NOTES_FOR_KEY = 50


async def _heard(ctx: StageContext) -> tuple[list[dict[str, Any]], list[float]]:
    """Todas las notas del trabajo y los golpes de caja, para ajustar la rejilla con ellos."""
    notes: list[dict[str, Any]] = []
    snares: list[float] = []
    for info in ctx.results["transcribe"]["instruments"].values():
        raw = await get_json(ctx, info["raw_key"])
        notes += raw.get("notes") or []
        snares += [h["onset"] for h in raw.get("hits") or [] if h["drum_class"] == "snare"]
    return notes, snares


async def run(ctx: StageContext) -> dict[str, Any]:
    analysis = await get_json(ctx, ctx.results["analyze"]["analysis_key"])
    rhythm = analysis["rhythm"]
    grid = BeatGrid(
        beats=rhythm["beats"],
        downbeats=rhythm["downbeats"],
        tempo_bpm=rhythm["tempo_bpm"],
        numerator=rhythm["numerator"],
        denominator=rhythm["denominator"],
    )
    regen = ctx.params.get("regenerate")  # {"base_version_id", "start_seconds", "end_seconds"}
    heard, snares = await _heard(ctx)
    refined = True
    if regen:
        # Un trozo suelto sigue en la rejilla de su versión base: se ajusta con las notas de ella.
        base_id = uuid.UUID(regen["base_version_id"])
        base = await ctx.session.get(ScoreVersion, base_id)
        refined = bool(base and (base.parameters or {}).get("refined_grid"))
        heard = [
            {
                "onset": e.time_seconds,
                "offset": e.time_seconds + max(0.02, e.duration_seconds),
                "pitch_midi": e.pitch_midi,
                "velocity": e.velocity or 80,
            }
            for e in await load_version_events(ctx.session, base_id)
            if e.type == EventType.NOTE and e.pitch_midi is not None
        ]
    notation = ctx.params.get("notation", {})
    if refined:
        # Un trozo suelto conserva el compás de su versión base.
        meter = str(notation.get("meter") or "auto")
        if regen and base is not None:
            params = base.parameters or {}
            meter = f"{params.get('numerator', 4)}/{params.get('denominator', 4)}"
        trusted = str(rhythm.get("model_name", "")).startswith("beat_this")
        grid = refine_grid(grid, heard, snares, meter=meter, trust_downbeats=trusted)
    subdivisions = _subdivisions(notation)
    preserve_microtiming = bool(notation.get("preserve_microtiming", False))
    transcribed = ctx.results["transcribe"]["instruments"]
    requested = {i["type"]: i for i in requested_instruments(ctx)}
    key_info = analysis.get("key") or {}
    if len(heard) >= MIN_NOTES_FOR_KEY and (key := estimate_key(heard)):
        key_info = {"tonic": key[0], "mode": key[1], "confidence": None}

    versions: dict[str, Any] = {}
    for instrument, info in transcribed.items():
        family = _instrument_family(instrument)
        raw = await get_json(ctx, info["raw_key"])
        note_cleanup = note_cleanup_for(
            instrument,
            str(ctx.params.get("transcription_engine") or "separation"),
            str(raw.get("model_name") or ""),
        )
        prov = Provenance(
            model=raw["model_name"],
            model_version=raw["model_version"],
            requested_profile=raw.get("requested_profile"),
            effective_profile=raw.get("effective_profile"),
            weights_sha256=raw.get("weights_sha256"),
            device=raw.get("device"),
            parameters=raw.get("parameters"),
            source_asset_id=raw.get("source_asset_id"),
            generated_at=datetime.now(UTC),
        )
        base_version = None
        if regen:
            base_version = await ctx.session.get(ScoreVersion, uuid.UUID(regen["base_version_id"]))
        if base_version is not None:
            track = await ctx.session.get(Track, base_version.track_id)
            assert track is not None
        else:
            track = await _get_or_create_track(
                ctx, instrument, requested.get(instrument, {}).get("tuning"), raw["model_name"]
            )
        latest = await ctx.session.scalar(
            select(ScoreVersion)
            .where(ScoreVersion.track_id == track.id)
            .order_by(ScoreVersion.revision.desc())
        )
        version = ScoreVersion(
            track_id=track.id,
            parent_id=base_version.id if base_version else (latest.id if latest else None),
            revision=(latest.revision + 1) if latest else 1,
            created_by="system",
            parameters={
                "notation": notation,
                "note_cleanup": note_cleanup,
                "model": raw["model_name"],
                "model_version": raw["model_version"],
                "requested_profile": raw.get("requested_profile"),
                "effective_profile": raw.get("effective_profile"),
                "weights_sha256": raw.get("weights_sha256"),
                "device": raw.get("device"),
                "model_parameters": raw.get("parameters", {}),
                "transcription_engine": ctx.params.get("transcription_engine", "separation"),
                "generation_id": ctx.params.get("generation_id"),
                "separation": {
                    key: ctx.results["separate"].get(key)
                    for key in (
                        "model",
                        "model_version",
                        "weights_sha256",
                        "requested_profile",
                        "effective_profile",
                        "device",
                        "parameters",
                        "stems",
                        "derivations",
                        "quality_checks",
                    )
                },
                "refined_grid": refined,
                "tempo_bpm": grid.tempo_bpm,
                "numerator": grid.numerator,
                "denominator": grid.denominator,
                "key": {k: key_info.get(k) for k in ("tonic", "mode", "confidence")},
                **({"regenerate": regen} if regen else {}),
            },
            job_id=ctx.job.id,
        )
        ctx.session.add(version)
        await ctx.session.flush()

        track_id = str(track.id)
        events: list[MusicalEvent] = grid_events(grid, track_id, prov)
        if instrument == "drums":
            hits = clean_hits(raw["hits"])
            events += quantize_hits(
                hits,
                grid,
                track_id,
                prov,
                subdivisions,
                preserve_microtiming=preserve_microtiming,
            )
        else:
            notes = clean_notes(
                raw["notes"],
                monophonic=family == "bass",
                **note_cleanup,
            )
            if family == "piano":
                notes = fuse_repeated_bass(notes, grid)
            # Con la cuantización forzada por el usuario se respeta su rejilla nota a nota.
            if family == "piano" and subdivisions == (4, 3):
                note_events = notate_piano(
                    notes, grid, track_id, prov, preserve_microtiming=preserve_microtiming
                )
            else:
                note_events = quantize_notes(
                    notes,
                    grid,
                    track_id,
                    prov,
                    subdivisions,
                    preserve_microtiming=preserve_microtiming,
                )
            # Digitación / tablatura para instrumentos de cuerda (F3.3, F3.5, F3.7)
            if string_family(instrument):
                inst_cfg = requested.get(instrument, {})
                config = config_for(
                    instrument,
                    tuning_names=inst_cfg.get("tuning"),
                    capo=int(inst_cfg.get("capo", 0)),
                    max_fret=int(inst_cfg.get("max_fret", 24)),
                    prefer=inst_cfg.get("fingering", "compact"),
                )
                tab_metrics = attach_tablature(note_events, config)
                version.parameters = {**version.parameters, "tablature_metrics": tab_metrics}
            events += note_events
        if base_version is not None and regen:
            # Regeneración parcial (§5.2): conserva los eventos de la versión base fuera del
            # intervalo y sustituye solo los del intervalo por los recién inferidos.
            start, end = float(regen["start_seconds"]), float(regen["end_seconds"])
            base_events = await load_version_events(ctx.session, base_version.id)
            kept = [
                e
                for e in base_events
                if e.type not in (EventType.TEMPO, EventType.TIME_SIGNATURE)
                and not (start <= e.time_seconds < end)
            ]
            regenerated = [
                e
                for e in events
                if e.type in (EventType.TEMPO, EventType.TIME_SIGNATURE)
                or start <= e.time_seconds < end
            ]
            events = sorted(kept + regenerated, key=lambda e: e.time_seconds)
        ctx.session.add_all(_row(e, version.id, track.id) for e in events)
        await ctx.session.flush()
        versions[instrument] = {
            "track_id": track_id,
            "score_version_id": str(version.id),
            "revision": version.revision,
            "n_events": len(events),
            # Se purgan únicamente después de que los nuevos MIDI/MusicXML se hayan publicado.
            "replaced_score_version_ids": (
                [str(latest.id)] if latest is not None and base_version is None else []
            ),
        }
        ctx.log.info(
            "postprocess.version_created",
            instrument=instrument,
            revision=version.revision,
            n_events=len(events),
        )
    return {
        "versions": versions,
        "tempo_bpm": grid.tempo_bpm,
        "numerator": grid.numerator,
        "denominator": grid.denominator,
    }


register_stage(StageSpec("postprocess", key_inputs, run))

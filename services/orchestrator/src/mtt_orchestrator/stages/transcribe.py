"""Etapa 5 — Inferencia (§5.1): notas y golpes en tiempo absoluto con confianza, por instrumento."""

import asyncio
import contextlib
from typing import Any

from mtt_core.config import MUSCRIPTOR_MODEL
from mtt_core.jobs import ModelOutputError

from mtt_orchestrator.muscriptor_client import (
    MUSCRIPTOR_CONDITIONING_BY_FAMILY,
    MUSCRIPTOR_IDENTITY_VERSION,
    MUSCRIPTOR_PACKAGE_VERSION,
    PIANO_TRANSCRIPTION_CHECKPOINT_MD5,
    PIANO_TRANSCRIPTION_MODEL,
    PIANO_TRANSCRIPTION_PACKAGE_VERSION,
    MuScriptorResult,
    apply_audio_velocities,
    instrument_family,
    stabilize_instrument_identities,
    transcribe_piano_stem,
    transcribe_with_muscriptor,
)
from mtt_orchestrator.pipeline import StageContext, StageSpec, register_stage
from mtt_orchestrator.stages.common import (
    download_asset,
    get_asset,
    object_key,
    put_json,
    requested_instruments,
)

MUSCRIPTOR_STEM_OUTPUT_POLICY = "selected-stem-family-1"
PIANO_TRANSCRIPTION_BACKEND = "high_resolution_piano"
MUSCRIPTOR_FAMILY_BY_STEM = {
    "vocals": "voice",
    "piano": "piano",
    "bass": "bass",
    "drums": "drums",
    "guitar": "guitar",
    "lead_guitar": "guitar",
    "rhythm_guitar": "guitar",
}


def _muscriptor_conditioning(ctx: StageContext) -> list[str] | None:
    """Usa identidad conocida de un stem o familias pedidas explícitamente.

    La mezcla completa conserva la detección automática: condicionar con una lista incompleta
    es una restricción dura en MuScriptor y podría eliminar instrumentos reales.
    """

    families = [str(item.get("type", "")) for item in requested_instruments(ctx)]
    source_stem = str(ctx.params.get("source_stem_name") or "")
    source_family = MUSCRIPTOR_FAMILY_BY_STEM.get(source_stem, source_stem)
    if source_family and source_family != "other":
        families = [source_family]
    conditioned: list[str] = []
    for family in families:
        for instrument in MUSCRIPTOR_CONDITIONING_BY_FAMILY.get(family, []):
            if instrument not in conditioned:
                conditioned.append(instrument)
    return conditioned or None


def _select_muscriptor_stem_output(
    result: MuScriptorResult, source_stem_name: str | None
) -> dict[str, Any]:
    """Limita una transcripción de stem a una sola familia instrumental.

    Los stems conocidos conservan todas las variantes de su familia; la estabilización previa
    ya las ha unido bajo un único timbre. ``other`` no representa una familia musical concreta,
    por lo que se conserva únicamente el instrumento con más eventos detectados.
    """

    source_stem = str(source_stem_name or "").strip().lower()
    if not source_stem:
        return {
            "applied": False,
            "policy": MUSCRIPTOR_STEM_OUTPUT_POLICY,
            "source_stem": None,
            "selection": "full_mix",
            "selected_instruments": sorted(result.instruments),
            "discarded_instruments": [],
        }

    available = dict(result.instruments)
    target_family = MUSCRIPTOR_FAMILY_BY_STEM.get(source_stem)
    if target_family:
        selected_names = [name for name in available if instrument_family(name) == target_family]
        selection = "matching_family"
    else:
        selected_names = []
        if available:
            selected_names = [
                max(
                    available,
                    key=lambda name: (
                        len(available[name].get("notes", []))
                        + len(available[name].get("hits", [])),
                        name,
                    ),
                )
            ]
        selection = "dominant_detected_instrument"

    result.instruments = {name: available[name] for name in selected_names if name in available}
    if source_stem in {"lead_guitar", "rhythm_guitar"} and result.instruments:
        merged_notes = [
            note
            for events in result.instruments.values()
            for note in events.get("notes", [])
        ]
        merged_hits = [
            hit
            for events in result.instruments.values()
            for hit in events.get("hits", [])
        ]
        result.instruments = {
            source_stem: {
                "notes": sorted(
                    merged_notes,
                    key=lambda note: float(note.get("start_seconds", note.get("start", 0.0))),
                ),
                "hits": sorted(
                    merged_hits,
                    key=lambda hit: float(hit.get("time_seconds", hit.get("time", 0.0))),
                ),
            }
        }
    return {
        "applied": True,
        "policy": MUSCRIPTOR_STEM_OUTPUT_POLICY,
        "source_stem": source_stem,
        "target_family": target_family,
        "selection": selection,
        "selected_instruments": sorted(result.instruments),
        "discarded_instruments": sorted(set(available) - set(result.instruments)),
    }


async def key_inputs(ctx: StageContext) -> dict[str, Any]:
    device = str(ctx.params.get("muscriptor_device", ctx.settings.muscriptor_device))
    specialized_piano = _uses_specialized_piano(ctx)
    return {
        "original": ctx.params["audio_asset_id"],
        "normalized": ctx.results["preprocess"]["normalized_asset_id"],
        "engine": PIANO_TRANSCRIPTION_BACKEND if specialized_piano else "muscriptor",
        "generation_id": ctx.params.get("generation_id"),
        "model": PIANO_TRANSCRIPTION_MODEL if specialized_piano else MUSCRIPTOR_MODEL,
        "model_version": (
            PIANO_TRANSCRIPTION_PACKAGE_VERSION
            if specialized_piano
            else MUSCRIPTOR_PACKAGE_VERSION
        ),
        "device": device,
        "detect_tempo": "best-effort",
        "instrument_conditioning": None if specialized_piano else _muscriptor_conditioning(ctx),
        "identity_stabilization": None if specialized_piano else MUSCRIPTOR_IDENTITY_VERSION,
        "stem_output_policy": None if specialized_piano else MUSCRIPTOR_STEM_OUTPUT_POLICY,
        "source_stem_name": ctx.params.get("source_stem_name"),
        "segment": ctx.params.get("segment"),
    }


async def run(ctx: StageContext) -> dict[str, Any]:
    if _uses_specialized_piano(ctx):
        return await _run_specialized_piano(ctx)
    return await _run_muscriptor(ctx)


def _uses_specialized_piano(ctx: StageContext) -> bool:
    source_stem = str(ctx.params.get("source_stem_name") or "").strip().lower()
    backend = str(ctx.params.get("transcription_backend") or "").strip().lower()
    return source_stem == "piano" and backend in {"", PIANO_TRANSCRIPTION_BACKEND}


async def _run_specialized_piano(ctx: StageContext) -> dict[str, Any]:
    if ctx.params.get("segment"):
        raise ModelOutputError(
            "Partial regeneration is not available with specialized piano transcription"
        )
    normalized_id = ctx.results["preprocess"]["normalized_asset_id"]
    normalized = await get_asset(ctx, normalized_id)
    path = await download_asset(ctx, normalized, "piano-transcription-normalized.wav")
    base_url = str(ctx.settings.muscriptor_base_url)
    device = str(ctx.params.get("muscriptor_device", ctx.settings.muscriptor_device))
    source_url = (
        await ctx.storage.presign_get(normalized.uri)
        if ctx.settings.remote_gpu_token and base_url.startswith("https://")
        else None
    )
    await ctx.report("Analyzing piano attacks, releases and sustain pedal…", 50)
    await ctx.record_compute_event(
        "inference_started",
        details={"model": PIANO_TRANSCRIPTION_MODEL, "device": device},
    )
    transcription = asyncio.create_task(
        transcribe_piano_stem(
            path,
            base_url=base_url,
            timeout_seconds=ctx.settings.muscriptor_timeout_seconds,
            client_id=str(ctx.job.id),
            auth_token=ctx.settings.remote_gpu_token,
            source_url=source_url,
        )
    )
    try:
        while not transcription.done():
            await asyncio.wait({transcription}, timeout=0.75)
            if not transcription.done():
                await ctx.check_cancelled()
        result = await transcription
        await ctx.check_cancelled()
    finally:
        if not transcription.done():
            transcription.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await transcription

    if not result.notes:
        raise ModelOutputError(
            "The specialized piano model did not detect any notes in the selected piano track"
        )
    await ctx.report(
        f"Piano transcription: {len(result.notes)} notes detected",
        66,
    )
    instrument = "acoustic_piano"
    parameters = {
        "model": PIANO_TRANSCRIPTION_MODEL,
        "sample_rate": 16_000,
        "onset_threshold": 0.3,
        "offset_threshold": 0.3,
        "frame_threshold": 0.1,
        "pedal_offset_threshold": 0.2,
    }
    diagnostics = {
        **result.diagnostics,
        "direct_audio": True,
        "separation_skipped": True,
        "confidence_available": False,
        "source_selection": {
            "applied": True,
            "source_stem": "piano",
            "selection": "specialized_piano_model",
            "selected_instruments": [instrument],
            "discarded_instruments": [],
        },
        "pedal_event_count": len(result.pedal_events),
    }
    raw = {
        "model_name": PIANO_TRANSCRIPTION_MODEL,
        "model_version": PIANO_TRANSCRIPTION_PACKAGE_VERSION,
        "instrument": instrument,
        "notes": result.notes,
        "hits": [],
        "pedal_events": result.pedal_events,
        "diagnostics": diagnostics,
        "requested_profile": "direct",
        "effective_profile": "direct",
        "downgrade_reason": None,
        "device": device,
        "weights_sha256": None,
        "weights_md5": PIANO_TRANSCRIPTION_CHECKPOINT_MD5,
        "parameters": parameters,
        "source_asset_id": normalized_id,
    }
    key = await put_json(
        ctx,
        object_key(
            ctx.project.id,
            "jobs",
            str(ctx.job.id),
            "raw_high_resolution_piano.json",
        ),
        raw,
    )
    output = {
        "raw_key": key,
        "model": raw["model_name"],
        "model_version": raw["model_version"],
        "requested_profile": "direct",
        "effective_profile": "direct",
        "downgrade_reason": None,
        "device": device,
        "weights_sha256": None,
        "weights_md5": PIANO_TRANSCRIPTION_CHECKPOINT_MD5,
        "parameters": parameters,
        "source_asset_id": normalized_id,
        "n_notes": len(result.notes),
        "n_hits": 0,
        "diagnostics": diagnostics,
    }
    ctx.log.info(
        "transcribe.specialized_piano_done",
        instrument=instrument,
        n_notes=len(result.notes),
        n_pedal_events=len(result.pedal_events),
    )
    return {
        "engine": PIANO_TRANSCRIPTION_BACKEND,
        "model": PIANO_TRANSCRIPTION_MODEL,
        "device": device,
        "beat_grid": None,
        "source_selection": diagnostics["source_selection"],
        "pedal_events": result.pedal_events,
        "instruments": {instrument: output},
    }


async def _run_muscriptor(ctx: StageContext) -> dict[str, Any]:
    if ctx.params.get("segment"):
        raise ModelOutputError(
            "Partial regeneration is not yet available with direct MuScriptor transcription"
        )
    normalized_id = ctx.results["preprocess"]["normalized_asset_id"]
    normalized = await get_asset(ctx, normalized_id)
    path = await download_asset(ctx, normalized, "muscriptor-normalized.wav")
    model = MUSCRIPTOR_MODEL
    base_url = str(ctx.settings.muscriptor_base_url)
    device = str(ctx.params.get("muscriptor_device", ctx.settings.muscriptor_device))
    instrument_conditioning = _muscriptor_conditioning(ctx)
    source_stem_name = str(ctx.params.get("source_stem_name") or "").strip().lower()
    source_url = (
        await ctx.storage.presign_get(normalized.uri)
        if ctx.settings.remote_gpu_token
        and base_url.startswith("https://")
        else None
    )
    source_label = f"selected {source_stem_name} track" if source_stem_name else "full mix"
    await ctx.report(
        f"Transcribing the {source_label} with MuScriptor {model} on {device.upper()}…"
    )

    async def report_progress(completed: int, total: int) -> None:
        await ctx.check_cancelled()
        fraction = min(1.0, max(0.0, completed / max(1, total)))
        await ctx.report(
            f"MuScriptor {model}: block {completed}/{max(1, total)} ({fraction:.0%})",
            50 + round(16 * fraction),
        )

    await ctx.record_compute_event(
        "inference_started",
        details={"model": model, "device": device},
    )
    transcription = asyncio.create_task(
        transcribe_with_muscriptor(
            path,
            base_url=base_url,
            timeout_seconds=ctx.settings.muscriptor_timeout_seconds,
            client_id=str(ctx.job.id),
            auth_token=ctx.settings.remote_gpu_token,
            source_url=source_url,
            instruments=instrument_conditioning,
            on_progress=report_progress,
        )
    )
    try:
        # MuScriptor puede tardar varios minutos en emitir el siguiente bloque. Este sondeo
        # cancela el stream HTTP en menos de un segundo cuando la API recibe la solicitud.
        while not transcription.done():
            await asyncio.wait({transcription}, timeout=0.75)
            if not transcription.done():
                await ctx.check_cancelled()
        result = await transcription
        await ctx.check_cancelled()
    finally:
        if not transcription.done():
            transcription.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await transcription
    audio_duration = float(ctx.results["preprocess"].get("duration") or 0.0)
    if audio_duration <= 0:
        raise ModelOutputError("The normalized audio duration is not available")
    identity_diagnostics = stabilize_instrument_identities(result, audio_duration)
    source_selection = _select_muscriptor_stem_output(result, source_stem_name)
    velocity_diagnostics = await asyncio.to_thread(apply_audio_velocities, path, result)
    if not result.instruments:
        source_description = (
            f" for the selected '{source_stem_name}' audio track" if source_stem_name else ""
        )
        raise ModelOutputError(
            f"MuScriptor did not detect any notes{source_description} within the audio duration"
        )

    outputs: dict[str, Any] = {}
    for instrument, events in result.instruments.items():
        raw = {
            "model_name": f"muscriptor-{model}",
            "model_version": MUSCRIPTOR_PACKAGE_VERSION,
            "instrument": instrument,
            "notes": events["notes"],
            "hits": events["hits"],
            "diagnostics": {
                "beat_grid": result.beat_grid,
                "direct_audio": True,
                "separation_skipped": True,
                "confidence_available": False,
                "velocity": velocity_diagnostics,
                "instrument_identity": identity_diagnostics,
                "source_selection": source_selection,
            },
            "requested_profile": "direct",
            "effective_profile": "direct",
            "downgrade_reason": None,
            "device": device,
            "weights_sha256": None,
            "parameters": {
                "model": model,
                "detect_tempo": "best-effort",
                "instrument_conditioning": instrument_conditioning,
                "identity_stabilization": MUSCRIPTOR_IDENTITY_VERSION,
                "stem_output_policy": MUSCRIPTOR_STEM_OUTPUT_POLICY,
            },
            "source_asset_id": normalized_id,
        }
        key = await put_json(
            ctx,
            object_key(
                ctx.project.id,
                "jobs",
                str(ctx.job.id),
                f"raw_muscriptor_{instrument}.json",
            ),
            raw,
        )
        outputs[instrument] = {
            "raw_key": key,
            "model": raw["model_name"],
            "model_version": raw["model_version"],
            "requested_profile": "direct",
            "effective_profile": "direct",
            "downgrade_reason": None,
            "device": device,
            "weights_sha256": None,
            "parameters": raw["parameters"],
            "source_asset_id": normalized_id,
            "n_notes": len(raw["notes"]),
            "n_hits": len(raw["hits"]),
            "diagnostics": raw["diagnostics"],
        }
        ctx.log.info(
            "transcribe.muscriptor_instrument_done",
            instrument=instrument,
            n_notes=len(raw["notes"]),
            n_hits=len(raw["hits"]),
        )
    return {
        "engine": "muscriptor",
        "model": model,
        "device": device,
        "beat_grid": result.beat_grid,
        "instrument_conditioning": instrument_conditioning,
        "identity_stabilization": identity_diagnostics,
        "source_selection": source_selection,
        "instruments": outputs,
    }


register_stage(StageSpec("transcribe", key_inputs, run))

"""Etapa 2 — Preproceso (§5.1): decodificación, validación, hash, normalización,
forma de onda y preview."""

import asyncio
from typing import Any

from model_adapters.audio import (
    load_audio,
    normalize_loudness,
    quality_report,
    save_flac,
    save_wav,
    to_mono,
    waveform_peaks,
)
from mtt_core.jobs import InvalidInputError
from mtt_core.storage import sha256_file

from mtt_orchestrator.pipeline import StageContext, StageSpec, register_stage
from mtt_orchestrator.stages.common import (
    download_asset,
    get_asset,
    object_key,
    put_json,
    store_asset,
)

TARGET_SR = 44100
PREVIEW_SR = 16000  # preview mono comprimido (FLAC) para el reproductor del editor


async def key_inputs(ctx: StageContext) -> dict[str, Any]:
    asset = await get_asset(ctx, ctx.params["audio_asset_id"])
    return {"asset": str(asset.id), "size": asset.size_bytes, "version": "preprocess-1"}


def _process(path: str, out_wav: str, out_preview: str, max_duration: float) -> dict[str, Any]:
    y, sr = load_audio(path)
    duration = y.shape[1] / sr
    if duration < 0.5:
        raise InvalidInputError(f"Audio is too short ({duration:.2f}s)")
    if duration > max_duration:
        raise InvalidInputError(f"Audio is too long ({duration:.0f}s > {max_duration:.0f}s)")
    report = quality_report(y, sr)
    if not report["has_signal"]:
        raise InvalidInputError("The audio contains no usable signal (silence)")

    normalized, loudness = normalize_loudness(y, sr)
    from model_adapters.audio import resample

    if sr != TARGET_SR:
        normalized = resample(normalized, sr, TARGET_SR)
    save_wav(out_wav, normalized, TARGET_SR)
    preview = resample(to_mono(normalized), TARGET_SR, PREVIEW_SR)
    save_flac(out_preview, preview, PREVIEW_SR)
    return {
        "original_sr": sr,
        "channels": int(y.shape[0]),
        "duration": float(duration),
        "quality": report,
        "loudness": loudness,
        "waveform": waveform_peaks(normalized, 1000),
    }


async def run(ctx: StageContext) -> dict[str, Any]:
    original = await get_asset(ctx, ctx.params["audio_asset_id"])
    src = await download_asset(ctx, original, "original" + _ext(original))
    file_hash = await asyncio.to_thread(sha256_file, src)
    original.hash = file_hash
    await ctx.check_cancelled()

    out_wav = ctx.workdir / "normalized.wav"
    out_preview = ctx.workdir / "preview.flac"
    info = await asyncio.to_thread(
        _process, str(src), str(out_wav), str(out_preview), ctx.settings.max_duration_seconds
    )
    original.duration_seconds = info["duration"]
    original.sample_rate = info["original_sr"]
    original.channels = info["channels"]
    original.meta = {**original.meta, "quality": info["quality"]}

    base = object_key(ctx.project.id, "assets", str(original.id))
    normalized = await store_asset(
        ctx,
        out_wav,
        f"{base}/normalized.wav",
        kind="normalized",
        mime="audio/wav",
        parent=original,
        duration=info["duration"],
        sample_rate=TARGET_SR,
        channels=info["channels"],
        meta={"loudness": info["loudness"]},
    )
    preview = await store_asset(
        ctx,
        out_preview,
        f"{base}/preview.flac",
        kind="preview",
        mime="audio/flac",
        parent=original,
        duration=info["duration"],
        sample_rate=PREVIEW_SR,
        channels=1,
    )
    waveform_key = await put_json(ctx, f"{base}/waveform.json", info["waveform"])
    return {
        "original_asset_id": str(original.id),
        "normalized_asset_id": str(normalized.id),
        "preview_asset_id": str(preview.id),
        "waveform_key": waveform_key,
        "hash": file_hash,
        "duration": info["duration"],
        "quality": info["quality"],
    }


def _ext(asset: Any) -> str:
    name = asset.original_filename or ""
    return name[name.rfind(".") :] if "." in name else ".bin"


register_stage(StageSpec("preprocess", key_inputs, run))

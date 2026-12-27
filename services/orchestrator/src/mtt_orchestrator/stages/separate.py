"""Etapa 3 — separación completa y reutilizable de fuentes (§5.1).

El perfil quality materializa siempre seis stems: voz, piano, bajo, batería, guitarra y resto.
La selección del usuario decide qué instrumentos se transcriben, nunca qué fuentes se separan.
"""

import asyncio
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from model_adapters import (
    ModelUnavailableError,
    get_lead_rhythm_guitar_separator,
    get_separator,
    lead_rhythm_guitar_separator_metadata,
    separator_metadata,
)
from model_adapters.audio import load_audio, save_wav
from mtt_core.config import MUSCRIPTOR_MODEL
from mtt_core.jobs import COMPUTE_PREPARATION_END_PROGRESS, ModelUnavailablePipelineError
from mtt_core.models import AudioAsset
from sqlalchemy import select

from mtt_orchestrator.pipeline import StageContext, StageSpec, register_stage
from mtt_orchestrator.remote_separation_client import (
    remote_separate,
    remote_separation_metadata,
)
from mtt_orchestrator.stages.common import (
    download_asset,
    get_asset,
    model_profile_policy,
    object_key,
    store_asset,
    transcription_engine,
)


async def key_inputs(ctx: StageContext) -> dict[str, Any]:
    if ctx.params.get("separation_variant") == "lead_rhythm_guitar":
        if ctx.settings.remote_separation_base_url:
            model = remote_separation_metadata("lead_rhythm_guitar")
        else:
            try:
                model = lead_rhythm_guitar_separator_metadata()
            except ModelUnavailableError as exc:
                raise ModelUnavailablePipelineError(str(exc)) from exc
        return {
            "original": ctx.params["audio_asset_id"],
            "generation_id": ctx.params.get("generation_id"),
            "model": model["model"],
            "model_version": model["model_version"],
            "weights_sha256": model["weights_sha256"],
            "device": model["device"],
            "variant": "lead_rhythm_guitar",
        }
    engine = transcription_engine(ctx)
    if engine == "muscriptor":
        device = str(
            ctx.params.get("muscriptor_device", getattr(ctx.settings, "muscriptor_device", "cpu"))
        )
        return {
            "original": ctx.params["audio_asset_id"],
            "engine": engine,
            "generation_id": ctx.params.get("generation_id"),
            "model": MUSCRIPTOR_MODEL,
            "version": "direct-no-separation-2",
            "device": device,
        }
    requested_profile, adapter_profile, allow_fallback, policy_reason = model_profile_policy(ctx)
    if ctx.settings.remote_separation_base_url and adapter_profile == "quality":
        model = remote_separation_metadata()
    else:
        try:
            model = separator_metadata(adapter_profile, allow_fallback=allow_fallback)
        except ModelUnavailableError as exc:
            raise ModelUnavailablePipelineError(str(exc)) from exc
    options = ctx.params.get("separation_options", {"overlap": 0.25})
    return {
        "original": ctx.params["audio_asset_id"],
        "generation_id": ctx.params.get("generation_id"),
        "preprocess_version": "preprocess-1",
        "model": model["model"],
        "model_version": model["model_version"],
        "weights_sha256": model["weights_sha256"],
        "model_revision": model["model_revision"],
        "requested_profile": requested_profile,
        "effective_profile": model["effective_profile"],
        "device": model["device"],
        "allow_fallback": allow_fallback,
        "downgrade_reason": policy_reason,
        "options": options,
    }


def _separate(
    path: str,
    adapter_profile: str,
    requested_profile: str,
    allow_fallback: bool,
    policy_reason: str | None,
    workdir: str,
    options: dict[str, Any],
    progress_callback: Callable[[int, int, float], None] | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    model = get_separator(adapter_profile, allow_fallback=allow_fallback)
    y, sr = load_audio(path)
    runtime_options = dict(options)
    if progress_callback is not None:
        runtime_options["_progress_callback"] = progress_callback
    result = model.separate(y, sr, options=runtime_options)
    source_stems = result.stems
    source_metrics = result.metrics
    quality_checks = dict(getattr(model, "last_run_metadata", {}))
    derivations = {name: "model_output" for name in result.stems}
    if "other" in derivations and quality_checks.get("correction_target") == "other":
        derivations["other"] = "model_output_plus_mixture_consistency"
    wanted = set(result.stems)
    paths: dict[str, str] = {}
    for name in wanted:
        out = f"{workdir}/stem_{name}.wav"
        save_wav(out, source_stems[name], result.sr)
        paths[name] = out
    info = {
        "model": model.model_name,
        "model_version": model.model_version,
        "requested_profile": requested_profile,
        "effective_profile": getattr(model, "profile", adapter_profile),
        "downgrade_reason": policy_reason
        or (
            "runtime_unavailable"
            if getattr(model, "profile", adapter_profile) != requested_profile
            else None
        ),
        "device": getattr(model, "device", "cpu"),
        "weights_sha256": getattr(model, "weights_sha256", None),
        "parameters": options,
        "sr": result.sr,
        "metrics": {k: v for k, v in source_metrics.items() if k in wanted},
        "channels": {k: int(source_stems[k].shape[0]) for k in wanted},
        "derivations": {k: derivations[k] for k in wanted},
        "quality_checks": quality_checks,
    }
    return paths, info


def _separate_lead_rhythm(
    path: str,
    workdir: str,
    progress_callback: Callable[[int, int, float], None] | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    model = get_lead_rhythm_guitar_separator()
    y, sr = load_audio(path)
    options: dict[str, Any] = {}
    if progress_callback is not None:
        options["_progress_callback"] = progress_callback
    result = model.separate(y, sr, options=options)
    paths: dict[str, str] = {}
    for name, stem in result.stems.items():
        out = f"{workdir}/stem_{name}.wav"
        save_wav(out, stem, result.sr)
        paths[name] = out
    return paths, {
        "model": model.model_name,
        "model_version": model.model_version,
        "requested_profile": "quality",
        "effective_profile": "quality",
        "downgrade_reason": None,
        "device": getattr(model, "device", "cpu"),
        "weights_sha256": getattr(model, "weights_sha256", None),
        "parameters": {"target": "lead_guitar", "residual": "rhythm_guitar"},
        "sr": result.sr,
        "metrics": result.metrics,
        "channels": {name: int(stem.shape[0]) for name, stem in result.stems.items()},
        "derivations": {
            "lead_guitar": "model_output",
            "rhythm_guitar": "mixture_minus_lead",
        },
        "quality_checks": dict(getattr(model, "last_run_metadata", {})),
    }


def _separation_progress(
    completed: int,
    total: int,
    elapsed_seconds: float,
    *,
    standalone: bool = False,
    start_progress: int = 0,
) -> tuple[str, int]:
    """Calcula el avance exclusivamente desde ventanas terminadas y restantes."""
    safe_total = max(1, total)
    fraction = min(1.0, max(0.0, completed / safe_total))
    remaining = max(0, safe_total - max(0, completed))
    progress = (
        start_progress + round((100 - start_progress) * fraction)
        if standalone
        else 17 + round(16 * fraction)
    )
    remaining_text = "1 window remaining" if remaining == 1 else f"{remaining} windows remaining"
    detail = (
        f"Separating six sources: window {completed}/{safe_total} "
        f"({fraction:.0%}) · {remaining_text} · {elapsed_seconds:.0f}s"
    )
    return detail, progress


async def _existing_stems(
    ctx: StageContext,
    normalized: AudioAsset,
    model_info: dict[str, Any],
    options: dict[str, Any],
) -> dict[str, AudioAsset]:
    """Stems del mismo modelo/pesos/parámetros, seguros para reutilizar sin duplicar."""
    rows = (
        await ctx.session.scalars(
            select(AudioAsset).where(
                AudioAsset.parent_asset_id == normalized.id,
                AudioAsset.kind == "stem",
                AudioAsset.status == "ready",
            )
        )
    ).all()
    return {
        a.stem_name: a
        for a in rows
        if a.stem_name
        and (a.meta or {}).get("model") == model_info["model"]
        and (a.meta or {}).get("model_version") == model_info["model_version"]
        and (a.meta or {}).get("weights_sha256") == model_info["weights_sha256"]
        and (a.meta or {}).get("parameters") == options
    }


async def _run_lead_rhythm_guitar(ctx: StageContext) -> dict[str, Any]:
    normalized = await get_asset(ctx, ctx.results["preprocess"]["normalized_asset_id"])
    source_guitar = await get_asset(ctx, ctx.params["audio_asset_id"])
    remote_url = ctx.settings.remote_separation_base_url
    if remote_url:
        model_info = remote_separation_metadata("lead_rhythm_guitar")
    else:
        try:
            model_info = lead_rhythm_guitar_separator_metadata()
        except ModelUnavailableError as exc:
            raise ModelUnavailablePipelineError(str(exc)) from exc

    source_url = await ctx.storage.presign_get(normalized.uri) if remote_url else None
    src = (
        None
        if remote_url
        else await download_asset(ctx, normalized, "guitar-normalized.wav")
    )
    await ctx.check_cancelled()
    await ctx.report("Separating lead and rhythm guitars with Mel-Band RoFormer…", 50)
    loop = asyncio.get_running_loop()

    def report_window(completed: int, total: int, elapsed_seconds: float) -> None:
        safe_total = max(1, total)
        fraction = min(1.0, max(0.0, completed / safe_total))
        remaining = max(0, safe_total - completed)
        detail = (
            f"Separating lead and rhythm guitars: window {completed}/{safe_total} "
            f"({fraction:.0%}) · {remaining} windows remaining · {elapsed_seconds:.0f}s"
        )

        async def report_if_active() -> None:
            await ctx.check_cancelled()
            await ctx.report(detail, 50 + round(50 * fraction))

        asyncio.run_coroutine_threadsafe(report_if_active(), loop).result()

    async def report_remote_window(completed: int, total: int, elapsed_seconds: float) -> None:
        safe_total = max(1, total)
        fraction = min(1.0, max(0.0, completed / safe_total))
        remaining = max(0, safe_total - completed)
        await ctx.check_cancelled()
        await ctx.report(
            f"Separating lead and rhythm guitars: window {completed}/{safe_total} "
            f"({fraction:.0%}) · {remaining} windows remaining · {elapsed_seconds:.0f}s",
            50 + round(50 * fraction),
        )

    try:
        await ctx.record_compute_event(
            "inference_started",
            details={"model": model_info["model"], "device": model_info["device"]},
        )
        if remote_url:
            if not ctx.settings.remote_gpu_token:
                raise ModelUnavailablePipelineError("Remote GPU credential is not configured")
            paths, info = await remote_separate(
                src,
                base_url=remote_url,
                token=ctx.settings.remote_gpu_token,
                client_id=str(ctx.job.id),
                output_dir=ctx.workdir / "remote-lead-rhythm",
                variant="lead_rhythm_guitar",
                source_url=source_url,
                timeout_seconds=ctx.settings.worker_job_timeout_seconds,
                on_progress=report_remote_window,
            )
        else:
            paths, info = await asyncio.to_thread(
                _separate_lead_rhythm,
                str(src),
                str(ctx.workdir),
                report_window,
            )
    except ModelUnavailableError as exc:
        raise ModelUnavailablePipelineError(str(exc)) from exc
    await ctx.check_cancelled()

    variant_payload = json.dumps(
        {
            "model": info["model"],
            "model_version": info["model_version"],
            "weights_sha256": info["weights_sha256"],
            "generation_id": ctx.params.get("generation_id"),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    variant = hashlib.sha256(variant_payload.encode()).hexdigest()[:12]
    base = object_key(ctx.project.id, "assets", str(source_guitar.id), "guitars", variant)
    stem_assets: dict[str, str] = {}
    for name, path in paths.items():
        asset = await store_asset(
            ctx,
            Path(path),
            f"{base}/{name}.wav",
            kind="stem",
            mime="audio/wav",
            parent=source_guitar,
            stem_name=name,
            duration=source_guitar.duration_seconds,
            sample_rate=info["sr"],
            channels=info["channels"].get(name),
            meta={
                "transcription_engine": "guitar_separation",
                "generation_id": ctx.params.get("generation_id"),
                "model": info["model"],
                "model_version": info["model_version"],
                "requested_profile": "quality",
                "effective_profile": "quality",
                "device": info["device"],
                "weights_sha256": info["weights_sha256"],
                "parameters": info["parameters"],
                "metrics": info["metrics"].get(name, {}),
                "derivation": info["derivations"][name],
                "quality_checks": info["quality_checks"],
            },
        )
        stem_assets[name] = str(asset.id)
    return {
        "stems": stem_assets,
        **{key: value for key, value in info.items() if key != "metrics"},
        "metrics": {name: info["metrics"].get(name, {}) for name in stem_assets},
    }


async def run(ctx: StageContext) -> dict[str, Any]:
    if ctx.params.get("separation_variant") == "lead_rhythm_guitar":
        return await _run_lead_rhythm_guitar(ctx)
    engine = transcription_engine(ctx)
    if engine == "muscriptor":
        device = str(
            ctx.params.get("muscriptor_device", getattr(ctx.settings, "muscriptor_device", "cpu"))
        )
        await ctx.report("Direct transcription: track separation skipped")
        return {
            "skipped": True,
            "reason": "direct_transcription",
            "stems": {},
            "metrics": {},
            "derivations": {},
            "quality_checks": {},
            "model": f"muscriptor-{MUSCRIPTOR_MODEL}",
            "model_version": "direct-no-separation-2",
            "requested_profile": "direct",
            "effective_profile": "direct",
            "device": device,
            "weights_sha256": None,
            "parameters": {"separation": False},
        }
    normalized = await get_asset(ctx, ctx.results["preprocess"]["normalized_asset_id"])
    requested_profile, adapter_profile, allow_fallback, policy_reason = model_profile_policy(ctx)
    remote_url = ctx.settings.remote_separation_base_url
    if remote_url and adapter_profile == "quality":
        model_info = remote_separation_metadata()
    else:
        try:
            model_info = separator_metadata(adapter_profile, allow_fallback=allow_fallback)
        except ModelUnavailableError as exc:
            raise ModelUnavailablePipelineError(str(exc)) from exc
    model_name = model_info["model"]
    model_version = model_info["model_version"]
    produced = model_info["stem_names"]
    options = ctx.params.get("separation_options", {"overlap": 0.25})

    existing = await _existing_stems(ctx, normalized, model_info, options)
    consumed = set(produced)

    # Si todos los stems necesarios ya existen (trabajo/regeneración previos), se reutilizan sin
    # cargar el modelo ni volver a separar.
    if consumed and consumed <= set(existing):
        stems = {name: str(existing[name].id) for name in consumed}
        metrics = {name: dict((existing[name].meta or {}).get("metrics", {})) for name in consumed}
        ctx.log.info("separate.reused_all", stems=sorted(stems), model=model_name)
        return {
            "stems": stems,
            "model": model_name,
            "model_version": model_version,
            "requested_profile": requested_profile,
            "effective_profile": model_info["effective_profile"],
            "downgrade_reason": policy_reason
            or (
                "runtime_unavailable"
                if model_info["effective_profile"] != requested_profile
                else None
            ),
            "device": model_info["device"],
            "weights_sha256": model_info["weights_sha256"],
            "model_revision": model_info["model_revision"],
            "parameters": options,
            "sr": existing[next(iter(consumed))].sample_rate,
            "reused": True,
            "metrics": metrics,
            "derivations": {
                name: (existing[name].meta or {}).get("derivation", "model_output")
                for name in consumed
            },
            "quality_checks": dict(
                (existing[next(iter(consumed))].meta or {}).get("quality_checks", {})
            ),
        }

    source_url = await ctx.storage.presign_get(normalized.uri) if remote_url else None
    src = None if remote_url else await download_asset(ctx, normalized, "normalized.wav")
    await ctx.check_cancelled()
    quality = model_info["effective_profile"] == "quality"
    await ctx.report(
        "Separating six sources with BS-RoFormer on the remote GPU…"
        if quality and remote_url
        else "Separating six sources with BS-RoFormer (CPU-intensive process)…"
        if quality
        else "Separating sources (stems)…"
    )
    loop = asyncio.get_running_loop()

    def report_window(completed: int, total: int, elapsed_seconds: float) -> None:
        detail, progress = _separation_progress(
            completed,
            total,
            elapsed_seconds,
            standalone=ctx.job.kind == "separation",
            start_progress=(
                COMPUTE_PREPARATION_END_PROGRESS
                if ctx.params.get("execution_target") == "gpu"
                else 0
            ),
        )

        async def report_if_active() -> None:
            # El callback se ejecuta en el hilo de inferencia. Esperar aquí permite interrumpir
            # BS-RoFormer entre ventanas sin abandonar un hilo que siga consumiendo CPU.
            await ctx.check_cancelled()
            await ctx.report(detail, progress)

        asyncio.run_coroutine_threadsafe(report_if_active(), loop).result()

    async def report_remote_window(completed: int, total: int, elapsed_seconds: float) -> None:
        detail, progress = _separation_progress(
            completed,
            total,
            elapsed_seconds,
            standalone=ctx.job.kind == "separation",
            start_progress=(
                COMPUTE_PREPARATION_END_PROGRESS
                if ctx.params.get("execution_target") == "gpu"
                else 0
            ),
        )
        await ctx.check_cancelled()
        await ctx.report(detail, progress)

    try:
        await ctx.record_compute_event(
            "inference_started",
            details={"model": model_name, "device": model_info["device"]},
        )
        if quality and remote_url:
            if not ctx.settings.remote_gpu_token:
                raise ModelUnavailablePipelineError("Remote GPU credential is not configured")
            paths, info = await remote_separate(
                src,
                base_url=remote_url,
                token=ctx.settings.remote_gpu_token,
                client_id=str(ctx.job.id),
                output_dir=ctx.workdir / "remote-six-stem",
                variant="six_stem",
                options=options,
                source_url=source_url,
                timeout_seconds=ctx.settings.worker_job_timeout_seconds,
                on_progress=report_remote_window,
            )
        else:
            paths, info = await asyncio.to_thread(
                _separate,
                str(src),
                adapter_profile,
                requested_profile,
                allow_fallback,
                policy_reason,
                str(ctx.workdir),
                options,
                report_window if quality else None,
            )
    except ModelUnavailableError as exc:
        raise ModelUnavailablePipelineError(str(exc)) from exc
    await ctx.check_cancelled()

    variant_payload = json.dumps(
        {
            "model": info["model"],
            "model_version": info["model_version"],
            "weights_sha256": info["weights_sha256"],
            "parameters": info["parameters"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    variant = hashlib.sha256(variant_payload.encode()).hexdigest()[:12]
    base = object_key(ctx.project.id, "assets", str(normalized.id), "stems", variant)
    stem_assets: dict[str, str] = {}
    combined_metrics = {
        name: dict((asset.meta or {}).get("metrics", {})) for name, asset in existing.items()
    }
    combined_metrics.update(info["metrics"])
    for name, path in paths.items():
        if name in existing:  # ya existe con este modelo: reutiliza el asset, no dupliques
            stem_assets[name] = str(existing[name].id)
            continue
        asset = await store_asset(
            ctx,
            Path(path),
            f"{base}/{name}.wav",
            kind="stem",
            mime="audio/wav",
            parent=normalized,
            stem_name=name,
            duration=normalized.duration_seconds,
            sample_rate=info["sr"],
            channels=info["channels"].get(name),
            meta={
                "transcription_engine": "separation",
                "generation_id": ctx.params.get("generation_id"),
                "model": info["model"],
                "model_version": info["model_version"],
                "requested_profile": info["requested_profile"],
                "effective_profile": info["effective_profile"],
                "downgrade_reason": info["downgrade_reason"],
                "device": info["device"],
                "weights_sha256": info["weights_sha256"],
                "parameters": info["parameters"],
                "metrics": info["metrics"].get(name, {}),
                "derivation": info["derivations"].get(name),
                "quality_checks": info["quality_checks"],
            },
        )
        stem_assets[name] = str(asset.id)
    return {
        "stems": stem_assets,
        **{k: v for k, v in info.items() if k != "metrics"},
        "metrics": {name: combined_metrics.get(name, {}) for name in stem_assets},
    }


register_stage(StageSpec("separate", key_inputs, run))

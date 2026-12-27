"""Ayudas compartidas por las etapas: claves de objeto, persistencia de assets."""

import json
import uuid
from pathlib import Path
from typing import Any

from mtt_core.jobs import ModelUnavailablePipelineError
from mtt_core.models import AudioAsset

from mtt_orchestrator.pipeline import StageContext


def object_key(project_id: uuid.UUID | str, *parts: str) -> str:
    return "/".join(["projects", str(project_id), *parts])


async def get_asset(ctx: StageContext, asset_id: str) -> AudioAsset:
    asset = await ctx.session.get(AudioAsset, uuid.UUID(asset_id))
    if asset is None:
        raise LookupError(f"Audio asset not found: {asset_id}")
    return asset


async def download_asset(ctx: StageContext, asset: AudioAsset, filename: str) -> Path:
    target = ctx.workdir / filename
    await ctx.storage.download_file(asset.uri, target)
    return target


async def store_asset(
    ctx: StageContext,
    path: Path,
    key: str,
    *,
    kind: str,
    mime: str,
    parent: AudioAsset | None = None,
    stem_name: str | None = None,
    duration: float | None = None,
    sample_rate: int | None = None,
    channels: int | None = None,
    meta: dict[str, Any] | None = None,
    file_hash: str | None = None,
) -> AudioAsset:
    await ctx.storage.upload_file(path, key, content_type=mime)
    asset = AudioAsset(
        project_id=ctx.project.id,
        kind=kind,
        uri=key,
        status="ready",
        mime=mime,
        size_bytes=path.stat().st_size,
        hash=file_hash,
        duration_seconds=duration,
        sample_rate=sample_rate,
        channels=channels,
        stem_name=stem_name,
        parent_asset_id=parent.id if parent else None,
        meta=meta or {},
    )
    ctx.session.add(asset)
    await ctx.session.flush()
    return asset


async def put_json(ctx: StageContext, key: str, data: Any) -> str:
    await ctx.storage.put_bytes(
        key, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json"
    )
    return key


async def get_json(ctx: StageContext, key: str) -> Any:
    return json.loads((await ctx.storage.get_bytes(key)).decode("utf-8"))


def requested_instruments(ctx: StageContext) -> list[dict[str, Any]]:
    return list(ctx.params.get("instruments", []))


def transcription_engine(ctx: StageContext) -> str:
    return str(ctx.params.get("transcription_engine") or "separation")


def separation_profile(ctx: StageContext) -> str:
    return str(ctx.params.get("separation_profile") or ctx.settings.default_separation_profile)


def model_profile_policy(ctx: StageContext) -> tuple[str, str, bool, str | None]:
    """(solicitado, perfil para adaptador, fallback autorizado, motivo de downgrade)."""
    requested = separation_profile(ctx)
    allow_fallback = bool(ctx.params.get("allow_fallback", False))
    if requested == "quality" and not ctx.settings.quality_profile_enabled:
        if not allow_fallback:
            raise ModelUnavailablePipelineError(
                "This deployment has no quality worker enabled and fallback was not authorized"
            )
        return requested, "fast", True, "quality_worker_disabled"
    return requested, requested, allow_fallback, None

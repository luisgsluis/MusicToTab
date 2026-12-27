"""Cliente del servicio GPU remoto de separación.

El protocolo mantiene la base de datos y Azure Blob fuera de Google Cloud. La respuesta empieza
con eventos NDJSON de progreso y termina con un ``tar.gz`` binario precedido por un evento
``archive``. De esta forma una única petición conserva viva la instancia GPU y no hay límites de
respuesta no-streaming para los WAV de una canción de cinco minutos.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tarfile
from collections.abc import Awaitable, Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import httpx
from model_adapters.model_metadata import (
    BS_ROFORMER_ADAPTER_VERSION,
    BS_ROFORMER_CHECKPOINT_SHA256,
    BS_ROFORMER_MODEL_NAME,
    BS_ROFORMER_STEMS,
    LEAD_RHYTHM_GUITAR_ADAPTER_VERSION,
    LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
    LEAD_RHYTHM_GUITAR_MODEL_NAME,
    LEAD_RHYTHM_GUITAR_STEMS,
)
from mtt_core.jobs import ModelOutputError, RetryableError

ProgressCallback = Callable[[int, int, float], Awaitable[None]]


async def _file_chunks(path: Path):
    with path.open("rb") as source:
        while chunk := await asyncio.to_thread(source.read, 1024 * 1024):
            yield chunk


def _package_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        # El coordinador ligero no instala el runtime neuronal. La versión está fijada por el
        # lock de la imagen GPU y se verifica de nuevo en el manifiesto devuelto.
        return "0.1.5"


def remote_separation_metadata(variant: str = "six_stem") -> dict[str, Any]:
    """Identidad estática para idempotencia sin instalar Torch ni los pesos en Azure."""

    if variant == "lead_rhythm_guitar":
        digest = LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256
        return {
            "model": LEAD_RHYTHM_GUITAR_MODEL_NAME,
            "model_version": (
                f"{_package_version('melband-roformer-infer')}+ckpt.{digest[:12]}."
                f"{LEAD_RHYTHM_GUITAR_ADAPTER_VERSION}"
            ),
            "stem_names": LEAD_RHYTHM_GUITAR_STEMS,
            "requested_profile": "quality",
            "effective_profile": "quality",
            "weights_sha256": digest,
            "model_revision": digest,
            "device": "cuda",
        }
    if variant != "six_stem":
        raise ValueError(f"Unknown remote separation variant: {variant}")
    digest = BS_ROFORMER_CHECKPOINT_SHA256
    return {
        "model": BS_ROFORMER_MODEL_NAME,
        "model_version": (
            f"{_package_version('bs-roformer-infer')}+ckpt.{digest[:12]}."
            f"{BS_ROFORMER_ADAPTER_VERSION}"
        ),
        "stem_names": BS_ROFORMER_STEMS,
        "requested_profile": "quality",
        "effective_profile": "quality",
        "weights_sha256": digest,
        "model_revision": digest,
        "device": "cuda",
    }


def _safe_extract(archive: Path, output_dir: Path) -> None:
    root = output_dir.resolve()
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle.getmembers():
            if not member.isfile():
                continue
            target = (root / member.name).resolve()
            if root != target and root not in target.parents:
                raise ModelOutputError("The remote GPU returned an unsafe archive path")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = bundle.extractfile(member)
            if source is None:
                raise ModelOutputError(f"The remote GPU omitted {member.name}")
            with source, target.open("wb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)


async def remote_separate(
    audio_path: Path | None,
    *,
    base_url: str,
    token: str,
    client_id: str,
    output_dir: Path,
    variant: str = "six_stem",
    options: dict[str, Any] | None = None,
    source_url: str | None = None,
    timeout_seconds: float = 7200.0,
    on_progress: ProgressCallback | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Ejecuta una inferencia remota y materializa sus WAV en ``output_dir``."""

    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / "remote-separation.tar.gz"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json" if source_url else "audio/wav",
        "X-Client-Id": client_id,
        "X-MTT-Variant": variant,
        "X-MTT-Options": json.dumps(options or {}, separators=(",", ":")),
    }
    timeout = httpx.Timeout(timeout_seconds, connect=15.0, write=300.0, pool=15.0)
    archive_started = False
    prefix = bytearray()
    try:
        if source_url:
            request_content: Any = json.dumps(
                {"source_url": source_url}, separators=(",", ":")
            ).encode()
        else:
            if audio_path is None:
                raise ValueError("audio_path is required when source_url is not provided")
            request_content = _file_chunks(audio_path)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                f"{base_url.rstrip('/')}/v1/separate",
                headers=headers,
                content=request_content,
            ) as response:
                if response.status_code == 401:
                    raise RetryableError("The remote GPU rejected its service credential")
                if response.status_code == 409:
                    raise RetryableError("The remote GPU is already processing another job")
                if response.status_code >= 500:
                    raise RetryableError(f"The remote GPU returned HTTP {response.status_code}")
                if response.status_code >= 400:
                    body = (await response.aread()).decode(errors="replace")[:500]
                    raise ModelOutputError(
                        "The remote GPU rejected the audio "
                        f"(HTTP {response.status_code}): {body}"
                    )
                with archive.open("wb") as destination:
                    async for chunk in response.aiter_bytes():
                        if archive_started:
                            destination.write(chunk)
                            continue
                        prefix.extend(chunk)
                        while b"\n" in prefix and not archive_started:
                            raw_line, remainder = prefix.split(b"\n", 1)
                            prefix = bytearray(remainder)
                            if not raw_line:
                                continue
                            try:
                                event = json.loads(raw_line)
                            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                                raise ModelOutputError(
                                    "The remote GPU returned a malformed progress stream"
                                ) from exc
                            if event.get("type") == "progress" and on_progress is not None:
                                await on_progress(
                                    int(event.get("completed", 0)),
                                    max(1, int(event.get("total", 1))),
                                    float(event.get("elapsed_seconds", 0.0)),
                                )
                            elif event.get("type") == "error":
                                message = event.get("message", "unknown error")
                                raise RetryableError(f"Remote GPU inference failed: {message}")
                            elif event.get("type") == "archive":
                                archive_started = True
                                if prefix:
                                    destination.write(prefix)
                                    prefix.clear()
            if not archive_started or not archive.is_file() or archive.stat().st_size == 0:
                raise ModelOutputError("The remote GPU did not return a result archive")
    except BaseException:
        # Si el coordinador detecta Cancelar durante un evento de progreso, avisa al servidor
        # antes de propagar la excepción. El callback neuronal abortará en la siguiente ventana.
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.delete(
                    f"{base_url.rstrip('/')}/v1/inferences/{client_id}",
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError:
            pass
        raise

    _safe_extract(archive, output_dir)
    manifest_path = output_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ModelOutputError("The remote GPU result has no manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    info = manifest.get("info")
    stems = manifest.get("stems")
    if not isinstance(info, dict) or not isinstance(stems, dict) or not stems:
        raise ModelOutputError("The remote GPU manifest is incomplete")
    paths: dict[str, str] = {}
    for name, filename in stems.items():
        path = (output_dir / str(filename)).resolve()
        if output_dir.resolve() not in path.parents or not path.is_file():
            raise ModelOutputError(f"The remote GPU omitted the '{name}' stem")
        paths[str(name)] = str(path)
    return paths, info

"""Servicio HTTP GPU de separación para Cloud Run.

No conoce usuarios, PostgreSQL ni Azure. Acepta un WAV, ejecuta un modelo fijado y devuelve
progreso + resultados. La autenticación de aplicación usa un secreto rotatorio; Cloud Run puede
escalar a cero sin una red privada o una IP de salida fija.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import shutil
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from model_adapters import get_lead_rhythm_guitar_separator, get_separator
from model_adapters.audio import load_audio, save_wav

from mtt_orchestrator.remote_source import RemoteSourceError, download_remote_source

app = FastAPI(title="MusicToTab GPU inference", version="1.0")
_active: dict[str, threading.Event] = {}
_active_lock = threading.Lock()


def _authorize(authorization: str | None) -> None:
    expected = os.environ.get("MTT_REMOTE_GPU_TOKEN", "")
    supplied = (authorization or "").removeprefix("Bearer ")
    if not expected or not hmac.compare_digest(expected, supplied):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid service credential")


def _json_default(value: Any) -> Any:
    item = getattr(value, "item", None)
    if callable(item):
        return item()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Not JSON serializable: {type(value).__name__}")


def _run_model(
    input_path: Path,
    workdir: Path,
    variant: str,
    options: dict[str, Any],
    progress: Any,
) -> tuple[dict[str, Path], dict[str, Any]]:
    if variant == "lead_rhythm_guitar":
        model = get_lead_rhythm_guitar_separator()
        runtime_options: dict[str, Any] = {"_progress_callback": progress}
        parameters = {"target": "lead_guitar", "residual": "rhythm_guitar"}
        derivations = {
            "lead_guitar": "model_output",
            "rhythm_guitar": "mixture_minus_lead",
        }
        requested_profile = effective_profile = "quality"
    elif variant == "six_stem":
        model = get_separator("quality", allow_fallback=False)
        runtime_options = {**options, "_progress_callback": progress}
        parameters = options
        derivations = {}
        requested_profile = effective_profile = "quality"
    else:
        raise ValueError(f"Unknown separation variant: {variant}")

    audio, sample_rate = load_audio(str(input_path))
    result = model.separate(audio, sample_rate, options=runtime_options)
    quality_checks = dict(getattr(model, "last_run_metadata", {}))
    paths: dict[str, Path] = {}
    channels: dict[str, int] = {}
    for name, stem in result.stems.items():
        path = workdir / f"stem_{name}.wav"
        save_wav(str(path), stem, result.sr)
        paths[name] = path
        channels[name] = int(stem.shape[0])
        derivations.setdefault(name, "model_output")
    if "other" in derivations and quality_checks.get("correction_target") == "other":
        derivations["other"] = "model_output_plus_mixture_consistency"
    return paths, {
        "model": model.model_name,
        "model_version": model.model_version,
        "requested_profile": requested_profile,
        "effective_profile": effective_profile,
        "downgrade_reason": None,
        "device": getattr(model, "device", "cuda"),
        "weights_sha256": getattr(model, "weights_sha256", None),
        "parameters": parameters,
        "sr": result.sr,
        "metrics": result.metrics,
        "channels": channels,
        "derivations": derivations,
        "quality_checks": quality_checks,
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    import torch

    return {
        "status": "ok" if torch.cuda.is_available() else "degraded",
        "cuda": torch.cuda.is_available(),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
    }


@app.delete("/v1/inferences/{client_id}")
async def cancel_inference(
    client_id: str, authorization: str | None = Header(default=None)
) -> JSONResponse:
    _authorize(authorization)
    with _active_lock:
        cancellation = _active.get(client_id)
    if cancellation is not None:
        cancellation.set()
    return JSONResponse({"cancel_requested": cancellation is not None})


@app.post("/v1/separate")
async def separate(
    request: Request,
    authorization: str | None = Header(default=None),
    x_client_id: str = Header(alias="X-Client-Id"),
    x_mtt_variant: str = Header(default="six_stem", alias="X-MTT-Variant"),
    x_mtt_options: str = Header(default="{}", alias="X-MTT-Options"),
) -> StreamingResponse:
    _authorize(authorization)
    try:
        options = json.loads(x_mtt_options)
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid model options") from exc
    if not isinstance(options, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Model options must be an object")
    with _active_lock:
        if x_client_id in _active:
            raise HTTPException(status.HTTP_409_CONFLICT, "Inference id is already active")
        cancellation = threading.Event()
        _active[x_client_id] = cancellation

    temporary = Path(tempfile.mkdtemp(prefix="mtt-gpu-"))
    input_path = temporary / "input.audio"
    try:
        if request.headers.get("content-type", "").startswith("application/json"):
            payload = await request.json()
            source_url = payload.get("source_url") if isinstance(payload, dict) else None
            if not isinstance(source_url, str) or not source_url:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing signed source URL")
            await download_remote_source(source_url, input_path)
        else:
            received = 0
            with input_path.open("wb") as destination:
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > 200 * 1024 * 1024:
                        raise HTTPException(
                            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Audio too large"
                        )
                    destination.write(chunk)
    except RemoteSourceError as exc:
        with _active_lock:
            _active.pop(x_client_id, None)
        shutil.rmtree(temporary, ignore_errors=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except BaseException:
        with _active_lock:
            _active.pop(x_client_id, None)
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    async def stream():
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        started = time.perf_counter()

        def progress(completed: int, total: int, elapsed_seconds: float) -> None:
            if cancellation.is_set():
                raise RuntimeError("Inference cancelled")
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {
                    "type": "progress",
                    "completed": int(completed),
                    "total": max(1, int(total)),
                    "elapsed_seconds": float(elapsed_seconds),
                },
            )

        task = asyncio.create_task(
            asyncio.to_thread(
                _run_model,
                input_path,
                temporary,
                x_mtt_variant,
                options,
                progress,
            )
        )
        try:
            while not task.done() or not queue.empty():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.25)
                except TimeoutError:
                    continue
                yield (json.dumps(event, separators=(",", ":")) + "\n").encode()
            try:
                paths, info = await task
            except Exception as exc:  # noqa: BLE001 - el cliente recibe un error estable
                event = {"type": "error", "message": f"{type(exc).__name__}: {exc}"}
                yield (json.dumps(event, separators=(",", ":")) + "\n").encode()
                return

            manifest = {
                "schema_version": 1,
                "variant": x_mtt_variant,
                "elapsed_seconds": time.perf_counter() - started,
                "stems": {name: path.name for name, path in paths.items()},
                "info": info,
            }
            manifest_path = temporary / "manifest.json"
            manifest_path.write_text(
                json.dumps(manifest, default=_json_default, separators=(",", ":")),
                encoding="utf-8",
            )
            archive = temporary / "result.tar.gz"
            with tarfile.open(archive, "w:gz") as bundle:
                bundle.add(manifest_path, arcname="manifest.json")
                for path in paths.values():
                    bundle.add(path, arcname=path.name)
            marker = {"type": "archive", "size": archive.stat().st_size}
            yield (json.dumps(marker, separators=(",", ":")) + "\n").encode()
            with archive.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    yield chunk
        finally:
            cancellation.set()
            with _active_lock:
                _active.pop(x_client_id, None)
            shutil.rmtree(temporary, ignore_errors=True)

    return StreamingResponse(stream(), media_type="application/vnd.musictotab.inference-stream")

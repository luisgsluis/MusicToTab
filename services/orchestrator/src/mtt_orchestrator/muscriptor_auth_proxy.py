"""Proxy de autenticación en streaming para el servidor oficial de MuScriptor.

Cloud Run acepta tráfico público para permitir llamadas desde Azure, pero ningún byte de audio
llega al modelo sin el secreto de aplicación. El proxy no interpreta el multipart ni los eventos
SSE: los reenvía y conserva el comportamiento del servidor oficial.
"""

from __future__ import annotations

import asyncio
import hmac
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile

from mtt_orchestrator.remote_source import (
    MAX_REMOTE_AUDIO_BYTES,
    RemoteSourceError,
    download_remote_source,
)

INTERNAL_URL = os.environ.get("MTT_MUSCRIPTOR_INTERNAL_URL", "http://127.0.0.1:8222")
PIANO_CHECKPOINT = os.environ.get(
    "MTT_PIANO_TRANSCRIPTION_CHECKPOINT",
    "/models/piano/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth",
)
PIANO_MODEL_NAME = "high-resolution-piano-crnn"
PIANO_PACKAGE_VERSION = "0.0.6"


def _authorize(authorization: str | None) -> None:
    expected = os.environ.get("MTT_REMOTE_GPU_TOKEN", "")
    if not expected:
        return
    supplied = (authorization or "").removeprefix("Bearer ")
    if not hmac.compare_digest(expected, supplied):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid service credential")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.client = httpx.AsyncClient(timeout=None)
    app.state.piano_model = None
    app.state.piano_model_lock = asyncio.Lock()
    try:
        yield
    finally:
        await app.state.client.aclose()


app = FastAPI(title="MusicToTab MuScriptor proxy", lifespan=lifespan)


@app.get("/health")
async def health() -> JSONResponse:
    try:
        response = await app.state.client.get(f"{INTERNAL_URL}/health", timeout=3.0)
        payload: Any = response.json()
        if isinstance(payload, dict):
            payload = {
                **payload,
                "piano_transcription": {
                    "available": Path(PIANO_CHECKPOINT).is_file(),
                    "loaded": app.state.piano_model is not None,
                    "model": PIANO_MODEL_NAME,
                },
            }
        return JSONResponse(payload, status_code=response.status_code)
    except (httpx.HTTPError, ValueError) as exc:
        return JSONResponse(
            {"status": "starting", "reason": str(exc)},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/transcribe")
async def transcribe(
    request: Request,
    authorization: str | None = Header(default=None),
    x_client_id: str | None = Header(default=None, alias="X-Client-Id"),
) -> StreamingResponse:
    _authorize(authorization)
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid source request") from exc
        source_url = payload.get("source_url") if isinstance(payload, dict) else None
        if not isinstance(source_url, str) or not source_url:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing signed source URL")
        temporary = Path(tempfile.mkdtemp(prefix="mtt-muscriptor-"))
        audio_path = temporary / "input.audio"
        try:
            await download_remote_source(source_url, audio_path)
        except RemoteSourceError as exc:
            shutil.rmtree(temporary, ignore_errors=True)
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        audio = audio_path.open("rb")
        form: dict[str, Any] = {
            "detect_tempo": str(payload.get("detect_tempo") or "best-effort"),
            "instruments": payload.get("instruments") or [],
        }
        headers = {"X-Client-Id": x_client_id} if x_client_id else {}
        try:
            upstream_request = app.state.client.build_request(
                "POST",
                f"{INTERNAL_URL}/transcribe",
                headers=headers,
                data=form,
                files={"file": (audio_path.name, audio, "audio/wav")},
            )
            upstream = await app.state.client.send(upstream_request, stream=True)
        except BaseException:
            audio.close()
            shutil.rmtree(temporary, ignore_errors=True)
            raise

        async def close_remote_request() -> None:
            await upstream.aclose()
            audio.close()
            shutil.rmtree(temporary, ignore_errors=True)

        response_headers = {}
        if upstream.headers.get("content-type"):
            response_headers["Content-Type"] = upstream.headers["content-type"]
        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=response_headers,
            background=BackgroundTask(close_remote_request),
        )

    headers = {"Content-Type": request.headers.get("content-type", "application/octet-stream")}
    if x_client_id:
        headers["X-Client-Id"] = x_client_id
    upstream_request = app.state.client.build_request(
        "POST",
        f"{INTERNAL_URL}/transcribe",
        headers=headers,
        content=request.stream(),
    )
    upstream = await app.state.client.send(upstream_request, stream=True)
    response_headers = {}
    if upstream.headers.get("content-type"):
        response_headers["Content-Type"] = upstream.headers["content-type"]
    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        headers=response_headers,
        background=BackgroundTask(upstream.aclose),
    )


def _load_piano_model() -> Any:
    import torch
    from piano_transcription_inference import PianoTranscription

    device_name = os.environ.get("MTT_MUSCRIPTOR_DEVICE", "cuda")
    if device_name == "auto":
        device_name = "cuda" if torch.cuda.is_available() else "cpu"
    if device_name == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available for specialized piano transcription")
    return PianoTranscription(
        device=torch.device(device_name),
        checkpoint_path=PIANO_CHECKPOINT,
    )


async def _piano_model() -> Any:
    if app.state.piano_model is not None:
        return app.state.piano_model
    async with app.state.piano_model_lock:
        if app.state.piano_model is None:
            app.state.piano_model = await asyncio.to_thread(_load_piano_model)
    return app.state.piano_model


async def _receive_piano_audio(request: Request) -> tuple[Path, Path]:
    temporary = Path(tempfile.mkdtemp(prefix="mtt-piano-"))
    audio_path = temporary / "input.audio"
    try:
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                payload = await request.json()
            except ValueError as exc:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid source request") from exc
            source_url = payload.get("source_url") if isinstance(payload, dict) else None
            if not isinstance(source_url, str) or not source_url:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing signed source URL")
            try:
                await download_remote_source(source_url, audio_path)
            except RemoteSourceError as exc:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
            return temporary, audio_path

        form = await request.form()
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing audio file")
        size = 0
        with audio_path.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_REMOTE_AUDIO_BYTES:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        "The audio exceeds the 200 MB product limit",
                    )
                output.write(chunk)
        if size == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The audio file is empty")
        return temporary, audio_path
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _run_piano_inference(model: Any, audio_path: Path) -> dict[str, Any]:
    import librosa

    audio, _ = librosa.load(audio_path, sr=16_000, mono=True, dtype="float32")
    if audio.size == 0:
        raise ValueError("The decoded audio is empty")
    duration = float(audio.size / 16_000)
    result = model.transcribe(audio, midi_path=None)
    return _serialize_piano_result(result, duration)


def _serialize_piano_result(result: dict[str, Any], duration: float) -> dict[str, Any]:
    """Convierte escalares NumPy y elimina predicciones del padding final."""

    notes = []
    for event in result.get("est_note_events") or []:
        onset = max(0.0, float(event["onset_time"]))
        if onset >= duration:
            continue
        notes.append(
            {
                "onset": onset,
                "offset": min(duration, max(onset + 0.01, float(event["offset_time"]))),
                "pitch_midi": max(0, min(127, int(event["midi_note"]))),
                "velocity": max(1, min(127, int(event["velocity"]))),
            }
        )
    pedal_events = []
    for event in result.get("est_pedal_events") or []:
        onset = max(0.0, float(event["onset_time"]))
        if onset >= duration:
            continue
        pedal_events.append(
            {
                "onset": onset,
                "offset": min(duration, max(onset, float(event["offset_time"]))),
            }
        )
    return {
        "model": PIANO_MODEL_NAME,
        "package_version": PIANO_PACKAGE_VERSION,
        "notes": notes,
        "pedal_events": pedal_events,
        "diagnostics": {
            "sample_rate": 16_000,
            "duration_seconds": duration,
            "note_count": len(notes),
            "pedal_event_count": len(pedal_events),
            "pedal_modeled": True,
        },
    }


@app.post("/transcribe/piano")
async def transcribe_piano(
    request: Request,
    authorization: str | None = Header(default=None),
) -> JSONResponse:
    """Ejecuta el modelo de piano sólo para peticiones seleccionadas por el orquestador."""

    _authorize(authorization)
    temporary, audio_path = await _receive_piano_audio(request)
    try:
        model = await _piano_model()
        result = await asyncio.to_thread(_run_piano_inference, model, audio_path)
        return JSONResponse(result)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    finally:
        shutil.rmtree(temporary, ignore_errors=True)

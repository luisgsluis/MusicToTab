"""Smoke end-to-end de MuScriptor contra la aplicación local en ejecución.

Genera un arpegio original, lo sube por la API, solicita detección multipista directa,
espera a que el worker publique el resultado y comprueba pista, eventos y MIDI.

    uv run python tests/integration/live_muscriptor_smoke.py
"""

import argparse
import io
import math
import sys
import tempfile
import time
from pathlib import Path

import httpx
import mido
import numpy as np
import soundfile as sf

EMAIL, PASSWORD = "dev@example.com", "devpassword"


def _piano_fixture(path: Path) -> None:
    sample_rate = 22_050
    duration = 4.8
    audio = np.zeros(round(duration * sample_rate), dtype=np.float32)
    for index, midi_note in enumerate((60, 64, 67, 72, 67, 64)):
        onset = 0.25 + index * 0.65
        length = 0.55
        start = round(onset * sample_rate)
        count = min(round(length * sample_rate), len(audio) - start)
        t = np.arange(count, dtype=np.float32) / sample_rate
        frequency = 440.0 * 2 ** ((midi_note - 69) / 12)
        envelope = np.exp(-4.0 * t / length) * np.minimum(1.0, t / 0.012)
        note = sum(
            (1.0 / harmonic) * np.sin(2 * math.pi * frequency * harmonic * t)
            for harmonic in range(1, 7)
        )
        audio[start : start + count] += 0.16 * envelope * note
    sf.write(path, np.clip(audio, -0.95, 0.95), sample_rate, subtype="PCM_16")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()
    api = args.api.rstrip("/")
    client = httpx.Client(timeout=60.0)

    def check(step: str, ok: bool, detail: str = "") -> None:
        print(f"[{'OK' if ok else 'FAIL'}] {step} {detail}")
        if not ok:
            sys.exit(1)

    response = client.get(f"{api}/readyz")
    check("API lista", response.status_code == 200, response.text[:160])
    response = client.get(f"{api}/v1/system/capabilities")
    capability = response.json()["transcription_engines"]["muscriptor"]
    check(
        "MuScriptor medium disponible",
        response.status_code == 200 and capability["available"] and capability["model"] == "medium",
        str(capability),
    )

    response = client.post(
        f"{api}/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    if response.status_code == 401:
        client.post(f"{api}/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        response = client.post(
            f"{api}/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
    check("cuenta de prueba", response.status_code == 200, response.text[:120])
    access_token = response.json().get("access_token")
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    csrf_token = client.cookies.get("mtt_csrf")
    if csrf_token:
        headers["X-CSRF-Token"] = csrf_token

    response = client.post(
        f"{api}/v1/projects",
        json={"title": "Smoke MuScriptor medium", "rights_confirmed": True},
        headers=headers,
    )
    check("proyecto creado", response.status_code == 201, response.text[:120])
    project_id = response.json()["id"]

    with tempfile.TemporaryDirectory(prefix="mtt-muscriptor-live-") as directory:
        wav_path = Path(directory) / "piano-smoke.wav"
        _piano_fixture(wav_path)
        audio = wav_path.read_bytes()

    response = client.post(
        f"{api}/v1/projects/{project_id}/uploads",
        json={
            "filename": "piano-smoke.wav",
            "content_type": "audio/wav",
            "size_bytes": len(audio),
        },
        headers=headers,
    )
    check("subida preparada", response.status_code == 201, response.text[:160])
    upload = response.json()
    response = client.put(upload["upload_url"], content=audio, headers=upload["headers"])
    check("audio subido", response.status_code in (200, 201, 204), str(response.status_code))
    response = client.post(
        f"{api}/v1/projects/{project_id}/uploads/{upload['asset_id']}/complete",
        headers=headers,
    )
    check(
        "audio validado",
        response.status_code == 200 and response.json()["status"] == "ready",
        response.text[:160],
    )

    response = client.post(
        f"{api}/v1/projects/{project_id}/transcriptions",
        json={
            "audio_asset_id": upload["asset_id"],
            "transcription_engine": "muscriptor",
            "mode": "literal",
            "instruments": [],
            "notation": {"quantization": "adaptive"},
        },
        headers={**headers, "Idempotency-Key": f"muscriptor-smoke-{time.time_ns()}"},
    )
    check("trabajo MuScriptor creado", response.status_code == 202, response.text[:200])
    job_id = response.json()["job_id"]

    started = time.monotonic()
    last_snapshot = None
    job = {}
    while time.monotonic() - started < args.timeout:
        job = client.get(f"{api}/v1/jobs/{job_id}", headers=headers).json()
        snapshot = (job["state"], job["stage"], job["progress"], job.get("stage_message"))
        if snapshot != last_snapshot:
            print(
                f"      {job['state']:<10} {job['stage'] or '-':<12} "
                f"{job['progress']:>3}% {job.get('stage_message') or ''}"
            )
            last_snapshot = snapshot
        if job["state"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(1)
    elapsed = time.monotonic() - started
    check(
        "pipeline completado",
        job.get("state") == "completed",
        f"{elapsed:.1f}s; {job.get('error') or ''}",
    )
    check(
        "separación omitida",
        job["stage_results"]["separate"].get("skipped") is True,
        str(job["stage_results"]["separate"]),
    )

    tracks = client.get(f"{api}/v1/projects/{project_id}/tracks", headers=headers).json()
    detected = next((track for track in tracks if track["versions"]), None)
    check(
        "pista instrumental detectada",
        detected is not None,
        str([t["instrument"] for t in tracks]),
    )
    version = detected["versions"][0]
    events = client.get(
        f"{api}/v1/score-versions/{version['id']}/events", headers=headers
    ).json()["events"]
    notes = [event for event in events if event["type"] == "note"]
    check("notas persistidas para el player", bool(notes), f"{len(notes)} notas")

    stem_assets = client.get(
        f"{api}/v1/projects/{project_id}/assets?kind=stem", headers=headers
    ).json()
    check("sin stems artificiales", not stem_assets, str(stem_assets))
    exports = client.get(f"{api}/v1/projects/{project_id}/exports", headers=headers).json()
    midi_export = next((item for item in exports if item["format"] == "midi"), None)
    check("MIDI publicado", midi_export is not None, str([item["format"] for item in exports]))
    midi_bytes = client.get(midi_export["download_url"]).content
    midi = mido.MidiFile(file=io.BytesIO(midi_bytes))
    check("MIDI descargable y válido", bool(midi.tracks), f"{len(midi_bytes)} bytes")

    print(
        f"\nTodo correcto: proyecto {project_id}, {len(tracks)} pista(s), "
        f"{len(notes)} notas, {elapsed:.1f}s de pipeline."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

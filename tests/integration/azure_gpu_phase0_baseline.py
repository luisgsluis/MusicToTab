"""Recoge el baseline frío de fase 0 contra la VM T4 de Spain Central.

El script no arranca ni apaga la VM directamente: crea demanda real por la API y espera la
desasignación automática de cinco minutos. Así también valida el controlador de producción.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
import subprocess
import time
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

SUBSCRIPTION_ID = "f1613d01-b40d-4d5e-af7d-56e604a8a7f2"
RESOURCE_GROUP = "musictotab"
VM_NAME = "vm-musictotab-gpu"
ARM_INSTANCE_VIEW = (
    "https://management.azure.com/subscriptions/"
    f"{SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/Microsoft.Compute/"
    f"virtualMachines/{VM_NAME}/instanceView?api-version=2024-07-01"
)
ARM_DEALLOCATE = (
    "https://management.azure.com/subscriptions/"
    f"{SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/Microsoft.Compute/"
    f"virtualMachines/{VM_NAME}/deallocate?api-version=2024-07-01"
)
TERMINAL_STATES = {"completed", "failed", "cancelled"}
ENGINES = ("separation", "basic_pitch", "muscriptor")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--api-url",
        default="https://app-mtt-api-65tlvuvp.azurewebsites.net",
    )
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--engines", nargs="+", choices=ENGINES, default=list(ENGINES))
    parser.add_argument("--time-band", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--delete-projects", action="store_true")
    parser.add_argument(
        "--fixture-seconds",
        type=float,
        default=8.0,
        help="Duración del audio sintético; el valor por defecto conserva el baseline histórico.",
    )
    parser.add_argument(
        "--deallocate-after-job",
        action="store_true",
        help=(
            "Desasigna explícitamente la VM tras cada muestra. Úsese sólo después de "
            "validar por separado el apagado automático de cinco minutos."
        ),
    )
    parser.add_argument("--poll-seconds", type=float, default=3.0)
    return parser.parse_args()


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def write_fixture(path: Path, seconds: float = 8.0, sample_rate: int = 44100) -> None:
    """Audio sintético propio: acordes con envolvente y pulsos para ejercitar los tres motores."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frequencies = (110.0, 220.0, 261.63, 329.63, 392.0)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        frames = bytearray()
        for index in range(round(seconds * sample_rate)):
            t = index / sample_rate
            beat = t % 0.5
            envelope = min(1.0, beat / 0.015) * math.exp(-2.2 * beat)
            tone = sum(math.sin(2 * math.pi * hz * t) for hz in frequencies) / len(frequencies)
            pulse = math.sin(2 * math.pi * 65 * t) * math.exp(-35 * beat)
            value = max(-1.0, min(1.0, 0.55 * envelope * tone + 0.25 * pulse))
            sample = int(value * 32767)
            frames.extend(struct.pack("<hh", sample, sample))
        stream.writeframes(frames)


class ArmClient:
    def __init__(self) -> None:
        self._token = ""
        self._expires_at = datetime.min.replace(tzinfo=UTC)
        self._az = shutil.which("az") or shutil.which("az.cmd")
        if not self._az:
            raise RuntimeError("Azure CLI no está disponible")

    def _access_token(self) -> str:
        if self._token and datetime.now(UTC) < self._expires_at - timedelta(minutes=5):
            return self._token
        result = subprocess.run(
            [
                self._az,
                "account",
                "get-access-token",
                "--resource",
                "https://management.azure.com/",
                "--output",
                "json",
            ],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        payload = json.loads(result.stdout)
        self._token = str(payload["accessToken"])
        expires = payload.get("expiresOn")
        self._expires_at = (
            datetime.fromisoformat(str(expires)).astimezone(UTC)
            if expires
            else datetime.now(UTC) + timedelta(minutes=45)
        )
        return self._token

    def power_state(self) -> str:
        with httpx.Client(timeout=30) as client:
            response = client.get(
                ARM_INSTANCE_VIEW,
                headers={"Authorization": f"Bearer {self._access_token()}"},
            )
        response.raise_for_status()
        for status in response.json().get("statuses", []):
            code = str(status.get("code", ""))
            if code.startswith("PowerState/"):
                return code.split("/", 1)[1]
        return "unknown"

    def deallocate(self) -> None:
        with httpx.Client(timeout=30) as client:
            response = client.post(
                ARM_DEALLOCATE,
                headers={"Authorization": f"Bearer {self._access_token()}"},
            )
        if response.status_code not in {200, 202, 204}:
            response.raise_for_status()


def wait_for_deallocated(arm: ArmClient, poll_seconds: float, timeout: float = 1800) -> None:
    started = time.monotonic()
    last = "unknown"
    while time.monotonic() - started < timeout:
        last = arm.power_state()
        if last == "deallocated":
            return
        print(f"[{utc_now()}] esperando deallocated; estado={last}", flush=True)
        time.sleep(max(5.0, poll_seconds))
    raise TimeoutError(f"La VM no quedó deallocated; último estado={last}")


def api_json(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    attempts = 5 if method.upper() == "GET" else 1
    for attempt in range(1, attempts + 1):
        response = client.request(method, path, json=body)
        if response.status_code not in {502, 503, 504} or attempt == attempts:
            response.raise_for_status()
            return dict(response.json()) if response.content else {}
        time.sleep(float(attempt))
    raise RuntimeError("Bucle de reintentos HTTP agotado sin respuesta")


def create_project_with_audio(
    client: httpx.Client,
    engine: str,
    audio: bytes,
    time_band: str,
) -> tuple[str, str]:
    project_type = "separation" if engine == "separation" else "transcription"
    project = api_json(
        client,
        "POST",
        "/v1/projects",
        body={
            "title": f"PHASE0 {time_band} {engine}",
            "project_type": project_type,
            "rights_confirmed": True,
            "analytics_consent": False,
        },
    )
    project_id = str(project["id"])
    upload = api_json(
        client,
        "POST",
        f"/v1/projects/{project_id}/uploads",
        body={
            "filename": "phase0-synthetic.wav",
            "content_type": "audio/wav",
            "size_bytes": len(audio),
        },
    )
    response = client.put(
        str(upload["upload_url"]),
        headers=dict(upload["headers"]),
        content=audio,
        timeout=180,
    )
    response.raise_for_status()
    asset = api_json(
        client,
        "POST",
        f"/v1/projects/{project_id}/uploads/{upload['asset_id']}/complete",
    )
    return project_id, str(asset["id"])


def create_job(
    client: httpx.Client,
    engine: str,
    project_id: str,
    asset_id: str,
) -> dict[str, Any]:
    if engine == "separation":
        return api_json(
            client,
            "POST",
            f"/v1/projects/{project_id}/separations",
            body={"audio_asset_id": asset_id},
        )
    transcription_engine = "specialized" if engine == "basic_pitch" else "muscriptor"
    instruments = [{"type": "piano"}] if engine == "basic_pitch" else []
    return api_json(
        client,
        "POST",
        f"/v1/projects/{project_id}/transcriptions",
        body={
            "audio_asset_id": asset_id,
            "transcription_engine": transcription_engine,
            "instruments": instruments,
        },
    )


def wait_for_job(
    client: httpx.Client,
    job_id: str,
    poll_seconds: float,
    timeout: float = 10800,
) -> dict[str, Any]:
    started = time.monotonic()
    last_phase = ""
    while time.monotonic() - started < timeout:
        job = api_json(client, "GET", f"/v1/jobs/{job_id}")
        phase = str(job.get("compute_phase") or job.get("stage") or job.get("state"))
        if phase != last_phase:
            print(
                f"[{utc_now()}] job={job_id[:8]} phase={phase} progress={job['progress']}%",
                flush=True,
            )
            last_phase = phase
        if str(job["state"]) in TERMINAL_STATES:
            return job
        time.sleep(poll_seconds)
    raise TimeoutError(f"El trabajo {job_id} no alcanzó estado terminal")


def append_result(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    args = parse_args()
    fixture = args.output.with_suffix(".wav")
    write_fixture(fixture, seconds=args.fixture_seconds)
    audio = fixture.read_bytes()
    arm = ArmClient()
    document: dict[str, Any] = {
        "schema_version": 1,
        "started_at": utc_now(),
        "time_band": args.time_band,
        "requested_runs_per_engine": args.runs,
        "engines": args.engines,
        "fixture_seconds": args.fixture_seconds,
        "samples": [],
        "projects": {},
    }
    append_result(args.output, document)

    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=120) as client:
        health = api_json(client, "GET", "/healthz")
        before_health_state = arm.power_state()
        document["health_probe"] = {"response": health, "vm_state": before_health_state}
        if before_health_state != "deallocated":
            raise RuntimeError("La prueba debe comenzar con la VM deallocated")

        try:
            for engine in args.engines:
                project_id, asset_id = create_project_with_audio(
                    client, engine, audio, args.time_band
                )
                document["projects"][engine] = {
                    "project_id": project_id,
                    "asset_id": asset_id,
                }
                append_result(args.output, document)
                for run_index in range(1, args.runs + 1):
                    wait_for_deallocated(arm, args.poll_seconds)
                    submitted_at = utc_now()
                    created = create_job(client, engine, project_id, asset_id)
                    job = wait_for_job(client, str(created["job_id"]), args.poll_seconds)
                    sample = {
                        "engine": engine,
                        "run": run_index,
                        "time_band": args.time_band,
                        "client_submitted_at": submitted_at,
                        "terminal_observed_at": utc_now(),
                        "job_id": job["job_id"],
                        "state": job["state"],
                        "error": job.get("error"),
                        "boot_id": job.get("compute_boot_id"),
                        "timeline": job.get("compute_timeline", []),
                    }
                    document["samples"].append(sample)
                    append_result(args.output, document)
                    if job["state"] != "completed":
                        raise RuntimeError(f"Baseline falló: {engine} {job['error']}")
                    if args.deallocate_after_job:
                        arm.deallocate()
                        wait_for_deallocated(arm, args.poll_seconds)
        finally:
            if args.delete_projects:
                for project in document["projects"].values():
                    try:
                        client.delete(f"/v1/projects/{project['project_id']}").raise_for_status()
                    except Exception as exc:  # noqa: BLE001
                        print(f"No se pudo borrar proyecto baseline: {exc}", flush=True)
            document["finished_at"] = utc_now()
            append_result(args.output, document)


if __name__ == "__main__":
    main()

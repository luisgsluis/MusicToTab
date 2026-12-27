"""Valida cancelación en las cuatro fases críticas del arranque GPU de Azure.

Usa únicamente audio sintético propio y empieza cada escenario con la VM desasignada. La
desasignación posterior es explícita porque el apagado automático de 300 s se valida en una
prueba separada.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from azure_gpu_phase0_baseline import (
    ArmClient,
    api_json,
    create_job,
    create_project_with_audio,
    utc_now,
    wait_for_deallocated,
    wait_for_job,
    write_fixture,
)

SCENARIOS = (
    ("allocation", "arm_start_accepted"),
    ("boot", "vm_running"),
    ("model_load", "model_load_started"),
    ("inference", "inference_started"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--api-url",
        default="https://app-mtt-api-65tlvuvp.azurewebsites.net",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--delete-projects", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=0.25)
    return parser.parse_args()


def save(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")


def timeline_names(job: dict[str, Any]) -> set[str]:
    return {str(event.get("name")) for event in job.get("compute_timeline", [])}


def wait_for_phase(
    client: httpx.Client,
    job_id: str,
    target: str,
    poll_seconds: float,
    timeout: float = 900,
) -> dict[str, Any]:
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        job = api_json(client, "GET", f"/v1/jobs/{job_id}")
        if target in timeline_names(job):
            return job
        if str(job["state"]) in {"completed", "failed", "cancelled"}:
            raise RuntimeError(
                f"El trabajo {job_id} terminó en {job['state']} antes de {target}"
            )
        time.sleep(poll_seconds)
    raise TimeoutError(f"El trabajo {job_id} no alcanzó {target}")


def seconds_between(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def force_deallocated(arm: ArmClient, timeout: float = 600) -> None:
    """Cierra la carrera en la que un start ARM termina después del primer deallocate."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = arm.power_state()
        if state == "deallocated":
            return
        if state != "deallocating":
            arm.deallocate()
        time.sleep(5)
    raise TimeoutError("Azure no estabilizó la VM en deallocated")


def main() -> None:
    args = parse_args()
    fixture = args.output.with_suffix(".wav")
    write_fixture(fixture, seconds=45.0)
    audio = fixture.read_bytes()
    arm = ArmClient()
    document: dict[str, Any] = {
        "schema_version": 1,
        "started_at": utc_now(),
        "scenarios": [],
        "projects": [],
    }
    save(args.output, document)

    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=180) as client:
        try:
            for scenario, target in SCENARIOS:
                wait_for_deallocated(arm, 2.0)
                project_id, asset_id = create_project_with_audio(
                    client,
                    "separation",
                    audio,
                    f"phase7-cancel-{scenario}",
                )
                document["projects"].append(project_id)
                created = create_job(client, "separation", project_id, asset_id)
                job_id = str(created["job_id"])
                reached = wait_for_phase(client, job_id, target, args.poll_seconds)
                cancel_sent_at = utc_now()
                api_json(client, "POST", f"/v1/jobs/{job_id}/cancel")
                final = wait_for_job(client, job_id, args.poll_seconds, timeout=300)
                terminal_at = utc_now()
                result = {
                    "scenario": scenario,
                    "target_event": target,
                    "job_id": job_id,
                    "state_at_cancel": reached["state"],
                    "terminal_state": final["state"],
                    "cancel_sent_at": cancel_sent_at,
                    "terminal_at": terminal_at,
                    "cancel_latency_seconds": round(
                        seconds_between(cancel_sent_at, terminal_at), 3
                    ),
                    "timeline": final.get("compute_timeline", []),
                    "pass": final["state"] == "cancelled",
                }
                document["scenarios"].append(result)
                save(args.output, document)
                if not result["pass"]:
                    raise RuntimeError(f"Cancelación {scenario} terminó en {final['state']}")
                force_deallocated(arm)
        finally:
            try:
                force_deallocated(arm)
            except Exception as exc:  # noqa: BLE001
                document["vm_cleanup_error"] = str(exc)
            if args.delete_projects:
                for project_id in document["projects"]:
                    try:
                        client.delete(f"/v1/projects/{project_id}").raise_for_status()
                    except Exception as exc:  # noqa: BLE001
                        print(f"No se pudo borrar proyecto de resiliencia: {exc}", flush=True)
            document["finished_at"] = utc_now()
            document["phase_gate_pass"] = len(document["scenarios"]) == len(SCENARIOS) and all(
                item["pass"] for item in document["scenarios"]
            )
            save(args.output, document)


if __name__ == "__main__":
    main()

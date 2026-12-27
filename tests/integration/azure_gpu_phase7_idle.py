"""Comprueba la desasignación natural tras 300 s sin demanda GPU."""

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
    create_job,
    create_project_with_audio,
    utc_now,
    wait_for_deallocated,
    wait_for_job,
    write_fixture,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--api-url",
        default="https://app-mtt-api-65tlvuvp.azurewebsites.net",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--delete-project", action="store_true")
    return parser.parse_args()


def save(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    args = parse_args()
    fixture = args.output.with_suffix(".wav")
    write_fixture(fixture)
    audio = fixture.read_bytes()
    arm = ArmClient()
    wait_for_deallocated(arm, 2.0)
    document: dict[str, Any] = {"schema_version": 1, "started_at": utc_now()}
    save(args.output, document)

    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=180) as client:
        project_id = ""
        try:
            project_id, asset_id = create_project_with_audio(
                client, "basic_pitch", audio, "phase7-idle"
            )
            created = create_job(client, "basic_pitch", project_id, asset_id)
            final = wait_for_job(client, str(created["job_id"]), 1.0)
            if final["state"] != "completed":
                raise RuntimeError(f"El trabajo de idle terminó en {final['state']}")
            completed_at = utc_now()
            observations: list[dict[str, Any]] = []
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                state = arm.power_state()
                observed_at = utc_now()
                if not observations or observations[-1]["state"] != state:
                    observations.append({"observed_at": observed_at, "state": state})
                    save(
                        args.output,
                        {
                            **document,
                            "job_id": final["job_id"],
                            "completed_at": completed_at,
                            "observations": observations,
                        },
                    )
                if state == "deallocated":
                    elapsed = (
                        datetime.fromisoformat(observed_at)
                        - datetime.fromisoformat(completed_at)
                    ).total_seconds()
                    document.update(
                        {
                            "job_id": final["job_id"],
                            "completed_at": completed_at,
                            "deallocated_at": observed_at,
                            "completed_to_deallocated_seconds": round(elapsed, 3),
                            "observations": observations,
                            "phase_gate_pass": 300 <= elapsed <= 450,
                        }
                    )
                    return
                time.sleep(10)
            raise TimeoutError("La VM no se desasignó automáticamente en 900 s")
        finally:
            if args.delete_project and project_id:
                try:
                    client.delete(f"/v1/projects/{project_id}").raise_for_status()
                except Exception as exc:  # noqa: BLE001
                    document["project_delete_error"] = str(exc)
            document["finished_at"] = utc_now()
            save(args.output, document)


if __name__ == "__main__":
    main()

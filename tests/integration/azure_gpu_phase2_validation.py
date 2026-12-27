"""Valida en Azure el runtime GPU selectivo de fase 2 con audio sintético propio.

Ejecuta tres escenarios: arranques fríos por engine, reutilización caliente del mismo engine y
una cola mixta que obliga al supervisor a cambiar de runtime sin que un worker reclame trabajos
incompatibles. La desasignación entre escenarios es explícita para no añadir cinco minutos de
espera a cada muestra; el apagado automático ya se valida de forma independiente.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import httpx
from azure_gpu_phase0_baseline import (
    ENGINES,
    ArmClient,
    api_json,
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
    parser.add_argument("--poll-seconds", type=float, default=3.0)
    parser.add_argument("--delete-projects", action="store_true")
    parser.add_argument("--phase-label", default="phase2")
    return parser.parse_args()


def save(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")


def sample(scenario: str, engine: str, job: dict[str, Any], submitted_at: str) -> dict[str, Any]:
    return {
        "scenario": scenario,
        "engine": engine,
        "job_id": job["job_id"],
        "state": job["state"],
        "error": job.get("error"),
        "boot_id": job.get("compute_boot_id"),
        "client_submitted_at": submitted_at,
        "terminal_observed_at": utc_now(),
        "timeline": job.get("compute_timeline", []),
    }


def assert_completed(result: dict[str, Any]) -> None:
    if result["state"] != "completed":
        raise RuntimeError(
            f"Fase 2 falló: {result['scenario']} / {result['engine']}: {result['error']}"
        )


def main() -> None:
    args = parse_args()
    fixture = args.output.with_suffix(".wav")
    write_fixture(fixture)
    audio = fixture.read_bytes()
    arm = ArmClient()
    document: dict[str, Any] = {
        "schema_version": 2,
        "phase": args.phase_label,
        "started_at": utc_now(),
        "samples": [],
        "projects": [],
    }
    save(args.output, document)

    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=120) as client:
        document["health_probe"] = {
            "response": api_json(client, "GET", "/healthz"),
            "vm_state": arm.power_state(),
        }
        if document["health_probe"]["vm_state"] != "deallocated":
            raise RuntimeError("La validación debe comenzar con la VM deallocated")

        def make_project(engine: str, label: str) -> tuple[str, str]:
            project = create_project_with_audio(
                client, engine, audio, f"{args.phase_label}-{label}"
            )
            document["projects"].append(
                {"engine": engine, "scenario": label, "project_id": project[0]}
            )
            save(args.output, document)
            return project

        def run_one(scenario: str, engine: str, project_id: str, asset_id: str) -> dict[str, Any]:
            submitted_at = utc_now()
            created = create_job(client, engine, project_id, asset_id)
            finished = wait_for_job(client, str(created["job_id"]), args.poll_seconds)
            result = sample(scenario, engine, finished, submitted_at)
            document["samples"].append(result)
            save(args.output, document)
            assert_completed(result)
            return result

        try:
            # Un arranque frío por runtime preparado, incluyendo ambos instrumentos mono.
            for engine in (*ENGINES, "basic_pitch"):
                instrument_label = (
                    "guitar"
                    if engine == "basic_pitch"
                    and any(item["engine"] == "basic_pitch" for item in document["projects"])
                    else "piano"
                )
                wait_for_deallocated(arm, args.poll_seconds)
                project_id, asset_id = make_project(engine, f"cold-{engine}-{instrument_label}")
                if instrument_label == "guitar":
                    created_at = utc_now()
                    created = api_json(
                        client,
                        "POST",
                        f"/v1/projects/{project_id}/transcriptions",
                        body={
                            "audio_asset_id": asset_id,
                            "transcription_engine": "specialized",
                            "instruments": [{"type": "guitar"}],
                        },
                    )
                    finished = wait_for_job(client, str(created["job_id"]), args.poll_seconds)
                    result = sample(
                        "cold-basic_pitch-guitar", "basic_pitch:guitar", finished, created_at
                    )
                    document["samples"].append(result)
                    save(args.output, document)
                    assert_completed(result)
                else:
                    run_one(f"cold-{engine}-{instrument_label}", engine, project_id, asset_id)
                arm.deallocate()
                wait_for_deallocated(arm, args.poll_seconds)

            # Dos trabajos Basic Pitch piano: el segundo debe reutilizar VM, proceso y modelo.
            project_id, asset_id = make_project("basic_pitch", "warm-basic-pitch-piano")
            run_one("warm-primer", "basic_pitch", project_id, asset_id)
            run_one("warm-reuse", "basic_pitch", project_id, asset_id)
            arm.deallocate()
            wait_for_deallocated(arm, args.poll_seconds)

            # Tres engines simultáneos; la antigüedad persistida determina el orden de selección.
            mixed: list[tuple[str, str, str]] = []
            for engine in ("separation", "basic_pitch", "muscriptor"):
                project_id, asset_id = make_project(engine, f"mixed-{engine}")
                mixed.append((engine, project_id, asset_id))
            pending: list[tuple[str, str, str]] = []
            for engine, project_id, asset_id in mixed:
                submitted_at = utc_now()
                created = create_job(client, engine, project_id, asset_id)
                pending.append((engine, str(created["job_id"]), submitted_at))
            for engine, job_id, submitted_at in pending:
                finished = wait_for_job(client, job_id, args.poll_seconds)
                result = sample("mixed", engine, finished, submitted_at)
                document["samples"].append(result)
                save(args.output, document)
                assert_completed(result)
            arm.deallocate()
            wait_for_deallocated(arm, args.poll_seconds)
        finally:
            if args.delete_projects:
                for project in document["projects"]:
                    try:
                        client.delete(f"/v1/projects/{project['project_id']}").raise_for_status()
                    except Exception as exc:  # noqa: BLE001
                        print(f"No se pudo borrar proyecto phase2: {exc}", flush=True)
            document["finished_at"] = utc_now()
            save(args.output, document)


if __name__ == "__main__":
    main()

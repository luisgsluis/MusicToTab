import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import controller_core  # noqa: E402


@pytest.mark.asyncio
async def test_activation_correlates_api_timestamp_arm_acceptance_and_boot(monkeypatch) -> None:
    monkeypatch.setenv("MTT_COMPUTE_CONTROL_TOKEN", "controller-test-token")
    monkeypatch.setattr(controller_core, "_power_state", lambda: "deallocated")
    monkeypatch.setattr(controller_core, "_begin_start", lambda _state=None: True)
    callbacks: list[tuple[str, dict[str, Any]]] = []

    async def capture(state: str, **kwargs: Any) -> None:
        callbacks.append((state, kwargs))

    monkeypatch.setattr(controller_core, "_safe_notify_api", capture)
    sent_at = "2026-08-27T09:00:00+00:00"
    status, response = await controller_core.activate_request(
        "Bearer controller-test-token",
        {
            "schema_version": 1,
            "action": "ensure_running",
            "job_ids": ["job-1"],
            "activation_sent_at": sent_at,
        },
    )

    assert status == 202
    assert response["start_requested"] is True
    assert callbacks[0][1]["event"] == "activation_sent"
    assert callbacks[0][1]["occurred_at"] == sent_at
    assert callbacks[1][1]["event"] == "arm_start_accepted"
    assert callbacks[0][1]["boot_id"] == response["boot_id"]
    assert callbacks[1][1]["boot_id"] == response["boot_id"]


@pytest.mark.asyncio
async def test_duplicate_activation_reuses_boot_id_while_arm_still_reports_deallocated(
    monkeypatch,
) -> None:
    monkeypatch.setenv("MTT_COMPUTE_CONTROL_TOKEN", "controller-test-token")
    monkeypatch.setattr(controller_core, "_power_state", lambda: "deallocated")
    monkeypatch.setattr(controller_core, "_begin_start", lambda _state=None: True)
    callbacks: list[tuple[str, dict[str, Any]]] = []

    async def capture(state: str, **kwargs: Any) -> None:
        callbacks.append((state, kwargs))

    monkeypatch.setattr(controller_core, "_safe_notify_api", capture)
    status, response = await controller_core.activate_request(
        "Bearer controller-test-token",
        {
            "schema_version": 1,
            "action": "ensure_running",
            "job_ids": ["job-1"],
            "boot_id": "existing-boot",
        },
    )

    assert status == 202
    assert response["boot_id"] == "existing-boot"
    assert {item[1]["boot_id"] for item in callbacks} == {"existing-boot"}


@pytest.mark.asyncio
async def test_reconcile_reports_running_vm_for_demand_boot(monkeypatch) -> None:
    monkeypatch.setattr(
        controller_core,
        "_read_demand",
        lambda: _async_value(
            {
                "demanded": True,
                "job_ids": ["job-1"],
                "boot_id": "e3c1be13-12d4-4bfb-9e14-128e3fc60dd5",
            }
        ),
    )
    monkeypatch.setattr(controller_core, "_power_state", lambda: "running")
    callbacks: list[tuple[str, dict[str, Any]]] = []

    async def capture(state: str, **kwargs: Any) -> None:
        callbacks.append((state, kwargs))

    monkeypatch.setattr(controller_core, "_safe_notify_api", capture)
    await controller_core.reconcile_once()

    assert callbacks == [
        (
            "booting",
            {
                "job_ids": ["job-1"],
                "event": "vm_running",
                "boot_id": "e3c1be13-12d4-4bfb-9e14-128e3fc60dd5",
                "details": {"power_state": "running"},
            },
        )
    ]


async def _async_value(value: Any) -> Any:
    return value

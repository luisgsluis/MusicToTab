import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))

import azure_gpu_phase0_baseline as baseline  # noqa: E402
from azure_gpu_phase0_report import sample_intervals  # noqa: E402


def test_intervals_use_events_correlated_to_the_final_boot() -> None:
    sample = {
        "engine": "separation",
        "boot_id": "accepted-boot",
        "timeline": [
            {
                "name": "job_committed",
                "boot_id": "stale-boot",
                "occurred_at": "2026-08-28T00:00:00+00:00",
            },
            {
                "name": "arm_start_accepted",
                "boot_id": "stale-boot",
                "occurred_at": "2026-08-28T00:00:02+00:00",
            },
            {
                "name": "arm_start_accepted",
                "boot_id": "accepted-boot",
                "occurred_at": "2026-08-28T00:00:05+00:00",
            },
            {
                "name": "vm_running",
                "boot_id": "accepted-boot",
                "occurred_at": "2026-08-28T00:00:35+00:00",
            },
        ],
    }

    intervals, _missing = sample_intervals(sample)

    assert intervals["commit_to_arm"] == 5
    assert intervals["arm_to_vm"] == 30


def test_api_get_retries_transient_gateway_errors(monkeypatch) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(502 if calls < 3 else 200, json={"status": "ok"})

    monkeypatch.setattr(baseline.time, "sleep", lambda _seconds: None)
    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, base_url="https://api.test") as client:
        result = baseline.api_json(client, "GET", "/healthz")

    assert result == {"status": "ok"}
    assert calls == 3

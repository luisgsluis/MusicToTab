import json
import subprocess
import sys
from typing import Any

from httpx import AsyncClient
from mtt_core.config import Settings


def test_api_import_does_not_load_inference_runtime():
    probe = (
        "import sys; import api.main; "
        "forbidden={'mtt_orchestrator','model_adapters','librosa','scipy','numba','torch'}; "
        "loaded={name.split('.')[0] for name in sys.modules}; "
        "assert not forbidden & loaded, forbidden & loaded"
    )
    subprocess.run([sys.executable, "-c", probe], check=True, timeout=30)


async def test_healthz(client: AsyncClient):
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_model_capabilities_are_explicit(client: AsyncClient):
    response = await client.get("/v1/system/capabilities")
    assert response.status_code == 200
    body = response.json()
    assert body["policy"]["strict_default"] is True
    assert body["profiles"]["fast"]["available"] is True
    assert body["profiles"]["quality"]["available"] is False
    assert body["worker_summary"] == {"connected": 0, "quality_ready": 0}
    assert body["authentication"] == {"enabled": True, "mode": "google_session"}
    assert body["transcription_engines"]["muscriptor"] == {
        "available": False,
        "ready": False,
        "state": "unavailable",
        "configured": False,
        "reason": "MuScriptor is not enabled",
        "model": "medium",
        "device": "cpu",
        "direct_audio": True,
    }


async def test_elastic_capability_is_cold_but_available(
    client: AsyncClient, test_settings: Settings
):
    test_settings.quality_profile_enabled = True
    test_settings.compute_control_backend = "webhook"
    test_settings.compute_control_url = "http://controller.test/activate"
    test_settings.compute_control_token = "test-compute-token-with-24-characters"

    response = await client.get("/v1/system/capabilities")

    quality = response.json()["profiles"]["quality"]
    assert quality["available"] is True
    assert quality["ready"] is False
    assert quality["state"] == "cold"
    assert quality["separation"]["device"]["type"] == "cuda"


async def test_serverless_capabilities_do_not_wake_muscriptor(
    client: AsyncClient, test_settings: Settings, monkeypatch
):
    async def unexpected_probe(_url: str):
        raise AssertionError("la lectura de capacidades no debe despertar la GPU")

    monkeypatch.setattr("api.routers.system.probe_muscriptor", unexpected_probe)
    test_settings.quality_profile_enabled = True
    test_settings.compute_backend = "cuda"
    test_settings.compute_control_backend = "serverless"
    test_settings.compute_control_token = "test-compute-token-with-24-characters"
    test_settings.muscriptor_enabled = True
    test_settings.muscriptor_device = "cuda"
    test_settings.muscriptor_capability_probe_enabled = False

    response = await client.get("/v1/system/capabilities")

    assert response.status_code == 200
    muscriptor = response.json()["transcription_engines"]["muscriptor"]
    assert muscriptor["available"] is True
    assert muscriptor["ready"] is False
    assert muscriptor["state"] == "cold"
    assert muscriptor["model"] == "medium"
    assert "models" not in muscriptor


async def test_model_capabilities_require_a_live_ready_worker(
    client: AsyncClient, fake_pool: Any, test_settings: Settings
):
    test_settings.quality_profile_enabled = True
    fake_pool.values["mtt:worker-capabilities:quality-1"] = json.dumps(
        {
            "schema_version": 1,
            "worker_id": "quality-1",
            "queue_name": "mtt:queue:quality",
            "observed_at": "2026-08-23T00:00:00+00:00",
            "ttl_seconds": 45,
            "capabilities": {"profiles": {"quality": {"available": True}}},
        }
    )

    response = await client.get("/v1/system/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["profiles"]["quality"]["available"] is True
    assert body["worker_summary"] == {"connected": 1, "quality_ready": 1}
    assert body["workers"][0]["worker_id"] == "quality-1"


async def test_model_capabilities_do_not_route_to_unconfigured_worker(
    client: AsyncClient, fake_pool: Any
):
    fake_pool.values["mtt:worker-capabilities:rogue-quality"] = json.dumps(
        {
            "schema_version": 1,
            "worker_id": "rogue-quality",
            "capabilities": {"profiles": {"quality": {"available": True}}},
        }
    )

    response = await client.get("/v1/system/capabilities")

    assert response.json()["profiles"]["quality"]["available"] is False
    assert "has not enabled" in response.json()["profiles"]["quality"]["reason"]


async def test_quality_capability_requires_worker_on_quality_queue(
    client: AsyncClient, fake_pool: Any, test_settings: Settings
):
    test_settings.quality_profile_enabled = True
    fake_pool.values["mtt:worker-capabilities:wrong-queue"] = json.dumps(
        {
            "schema_version": 1,
            "worker_id": "wrong-queue",
            "queue_name": "mtt:queue:fast",
            "capabilities": {"profiles": {"quality": {"available": True}}},
        }
    )
    response = await client.get("/v1/system/capabilities")
    assert response.json()["profiles"]["quality"]["available"] is False


async def test_trace_id_header_returned(client: AsyncClient):
    response = await client.get("/healthz")
    assert response.headers.get("x-trace-id")

    response = await client.get("/healthz", headers={"X-Trace-Id": "abc123"})
    assert response.headers["x-trace-id"] == "abc123"


async def test_readyz_reports_db_ok_and_redis_down(client: AsyncClient):
    """Con SQLite en memoria la BD responde; Redis apunta a un puerto inválido."""
    response = await client.get("/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"] == "unavailable"
    assert body["ready"] is False
    assert body["capabilities"]["profiles"]["quality"]["available"] is False


async def test_ping_is_routed_to_fast_queue(client: AsyncClient, auth_headers, fake_pool: Any):
    response = await client.post(
        "/v1/system/jobs/ping", json={"message": "queue-check"}, headers=auth_headers
    )
    assert response.status_code == 202
    assert fake_pool.jobs[-1][1]["_queue_name"] == "mtt:queue:fast"

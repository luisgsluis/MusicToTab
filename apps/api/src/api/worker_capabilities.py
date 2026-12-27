"""Registro efímero de capacidades publicadas por los workers.

La configuración expresa intención de despliegue; sólo un heartbeat vigente demuestra que un
worker capaz de ejecutar el perfil está realmente conectado a la cola.
"""

import json
from typing import Any

from mtt_core.queues import QUALITY_PROCESSING_QUEUES

from api.capability_contract import declared_capability_matrix

WORKER_CAPABILITY_KEY_PREFIX = "mtt:worker-capabilities:"


def _worker_device(worker: dict[str, Any]) -> str | None:
    return (
        worker.get("capabilities", {})
        .get("profiles", {})
        .get("quality", {})
        .get("runtime_probe", {})
        .get("process_device", {})
        .get("type")
    )


def _is_ready_quality_worker(
    worker: dict[str, Any],
    *,
    required_device: str | None = None,
    required_engine: str | None = None,
) -> bool:
    ready = (
        worker.get("queue_name") in QUALITY_PROCESSING_QUEUES
        and worker.get("capabilities", {}).get("profiles", {}).get("quality", {}).get("available")
        is True
    )
    if not ready:
        return False
    device_ready = required_device is None or _worker_device(worker) == required_device
    engine = worker.get("engine")
    engine_ready = required_engine is None or engine in {None, required_engine}
    return device_ready and engine_ready


async def read_worker_capabilities(redis: Any) -> list[dict[str, Any]]:
    """Lee heartbeats vigentes. Redis elimina automáticamente los que superan su TTL."""
    if not hasattr(redis, "scan_iter") or not hasattr(redis, "get"):
        return []

    workers: list[dict[str, Any]] = []
    async for key in redis.scan_iter(match=f"{WORKER_CAPABILITY_KEY_PREFIX}*"):
        raw = await redis.get(key)
        if raw is None:
            continue
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and payload.get("schema_version") == 1:
            workers.append(payload)
    return sorted(workers, key=lambda item: str(item.get("worker_id", "")))


def build_capability_snapshot(
    *,
    quality_configured: bool,
    workers: list[dict[str, Any]],
    elastic_compute_enabled: bool = False,
    expected_device: str | None = None,
) -> dict[str, Any]:
    """Combina contrato estático y sondas autoritativas de workers vivos."""
    quality_workers = [worker for worker in workers if _is_ready_quality_worker(worker)]
    quality_ready = quality_configured and bool(quality_workers)
    effective_quality_available = quality_configured and (quality_ready or elastic_compute_enabled)
    snapshot = declared_capability_matrix(quality_configured=effective_quality_available)
    quality = snapshot["profiles"]["quality"]
    if quality_workers:
        worker_quality = (
            quality_workers[0].get("capabilities", {}).get("profiles", {}).get("quality", {})
        )
        for key in ("runtime_probe", "separation", "guitar_separation", "transcription"):
            if worker_quality.get(key):
                quality[key] = worker_quality[key]
    elif elastic_compute_enabled and expected_device:
        expected = {"type": expected_device, "requested": expected_device}
        quality["runtime_probe"]["process_device"] = expected
        quality["separation"]["device"] = expected
        quality["guitar_separation"]["device"] = expected
    quality["configured"] = quality_configured
    quality["ready"] = quality_ready
    quality["state"] = (
        "ready"
        if quality_ready
        else "cold"
        if quality_configured and elastic_compute_enabled
        else "unavailable"
    )
    if quality_configured and not quality_workers and elastic_compute_enabled:
        quality["reason"] = "The accelerated worker is cold and will start when a job is requested"
    elif quality_configured and not quality_workers:
        quality["reason"] = "No current heartbeat from a ready quality worker"
    elif quality_workers and not quality_configured:
        quality["reason"] = "The API has not enabled routing to the quality profile"
    snapshot["policy"]["capability_source"] = (
        "deployment_config+worker_heartbeat" if elastic_compute_enabled else "worker_heartbeat"
    )
    snapshot["policy"]["elastic_compute"] = elastic_compute_enabled
    snapshot["workers"] = workers
    snapshot["worker_summary"] = {
        "connected": len(workers),
        "quality_ready": len(quality_workers),
    }
    snapshot["engine_readiness"] = {
        engine: {
            "ready": any(
                _is_ready_quality_worker(worker, required_engine=engine) for worker in workers
            ),
            "workers": [
                str(worker.get("worker_id"))
                for worker in workers
                if _is_ready_quality_worker(worker, required_engine=engine)
            ],
        }
        for engine in ("separation", "muscriptor")
    }
    return snapshot


async def live_capability_snapshot(
    redis: Any,
    *,
    quality_configured: bool,
    elastic_compute_enabled: bool = False,
    expected_device: str | None = None,
) -> dict[str, Any]:
    workers = await read_worker_capabilities(redis)
    return build_capability_snapshot(
        quality_configured=quality_configured,
        workers=workers,
        elastic_compute_enabled=elastic_compute_enabled,
        expected_device=expected_device,
    )


async def quality_worker_available(
    redis: Any,
    *,
    quality_configured: bool,
    required_device: str | None = None,
    required_engine: str | None = None,
) -> bool:
    if not quality_configured:
        return False
    workers = await read_worker_capabilities(redis)
    return any(
        _is_ready_quality_worker(
            worker,
            required_device=required_device,
            required_engine=required_engine,
        )
        for worker in workers
    )

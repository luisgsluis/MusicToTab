"""Contrato de observabilidad del arranque de cómputo elástico.

La línea temporal vive en ``ProcessingJob.params`` para que acompañe al trabajo y no requiera
una infraestructura de telemetría adicional. Sólo admite hitos técnicos y metadatos pequeños;
no debe contener audio, eventos musicales ni nombres de ficheros.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Final

COMPUTE_TIMELINE_KEY: Final = "compute_timeline"
COMPUTE_BOOT_ID_KEY: Final = "compute_boot_id"
COMPUTE_ENGINE_CLASSES: Final[tuple[str, ...]] = (
    "separation",
    "muscriptor",
)

COMPUTE_EVENT_NAMES: Final[tuple[str, ...]] = (
    "job_committed",
    "activation_sent",
    "arm_start_accepted",
    "vm_running",
    "guest_agent_ready",
    "data_disk_mounted",
    "nvidia_ready",
    "docker_ready",
    "engine_process_started",
    "model_load_started",
    "model_ready",
    "job_claimed",
    "inference_started",
)

_ALLOWED_DETAIL_KEYS: Final = {
    "elapsed_seconds",
    "power_state",
    "model",
    "instrument",
    "instruments",
    "runtime",
    "device",
    "image",
    "service",
    "checkpoint_seconds",
    "torch_import_seconds",
    "first_cuda_kernel_seconds",
}


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def compute_engine(params: dict[str, Any] | None) -> str:
    values = params or {}
    if values.get("workflow") in {"separation", "guitar_separation"} or values.get(
        "transcription_engine"
    ) == "separation":
        return "separation"
    return "muscriptor"


def compute_engine_class(params: dict[str, Any] | None) -> str:
    """Clase persistida que permite seleccionar el runtime sin interpretar el workflow."""
    values = params or {}
    persisted = values.get("engine_class")
    if persisted in COMPUTE_ENGINE_CLASSES:
        return str(persisted)
    return compute_engine(values)


def sanitized_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Conserva sólo campos técnicos escalares/listas cortas del contrato."""
    clean: dict[str, Any] = {}
    for key, value in (details or {}).items():
        if key not in _ALLOWED_DETAIL_KEYS:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[key] = value
        elif isinstance(value, list):
            clean[key] = [item for item in value[:12] if isinstance(item, (str, int, float, bool))]
    return clean


def new_compute_event(
    name: str,
    *,
    source: str,
    boot_id: str | None = None,
    engine: str | None = None,
    occurred_at: str | None = None,
    event_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if name not in COMPUTE_EVENT_NAMES:
        raise ValueError(f"Hito de cómputo no reconocido: {name}")
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "name": name,
        "occurred_at": occurred_at or utc_now_iso(),
        "source": source[:32],
        "boot_id": boot_id,
        "engine": engine,
        "details": sanitized_details(details),
    }


def append_compute_event(
    params: dict[str, Any] | None,
    event: dict[str, Any],
    *,
    once_per_boot: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Devuelve una copia de params con el evento añadido de forma idempotente."""
    values = dict(params or {})
    timeline = [
        dict(item) for item in values.get(COMPUTE_TIMELINE_KEY, []) if isinstance(item, dict)
    ]
    event_id = str(event.get("event_id") or "")
    if event_id and any(str(item.get("event_id")) == event_id for item in timeline):
        return values, False

    boot_id = str(event.get("boot_id") or "") or None
    if once_per_boot and any(
        item.get("name") == event.get("name")
        and item.get("source") == event.get("source")
        and item.get("engine") == event.get("engine")
        and (item.get("boot_id") or None) == boot_id
        for item in timeline
    ):
        return values, False

    if boot_id:
        values[COMPUTE_BOOT_ID_KEY] = boot_id
        # El commit precede a la creación del boot; se enlaza retrospectivamente al recibirlo.
        for item in timeline:
            if item.get("name") == "job_committed" and not item.get("boot_id"):
                item["boot_id"] = boot_id
    timeline.append(dict(event))
    values[COMPUTE_TIMELINE_KEY] = timeline[-200:]
    return values, True


def compute_timeline(params: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [
        dict(item)
        for item in (params or {}).get(COMPUTE_TIMELINE_KEY, [])
        if isinstance(item, dict)
    ]

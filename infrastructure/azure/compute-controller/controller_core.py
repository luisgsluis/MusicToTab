"""Lógica del controlador elástico de la VM GPU, independiente del servidor HTTP."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

log = logging.getLogger("mtt.compute_controller")


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Falta la variable {name}")
    return value


_token_cache: dict[str, str | float] = {}
_token_lock = threading.Lock()


def _json_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    request_headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=request_headers, method=method)
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - URLs son configuración fija
        body = response.read()
    return dict(json.loads(body)) if body else {}


def _management_token() -> str:
    with _token_lock:
        now = time.time()
        cached = str(_token_cache.get("access_token", ""))
        if cached and float(_token_cache.get("expires_on", 0.0)) > now + 60:
            return cached

        endpoint = _required("IDENTITY_ENDPOINT")
        separator = "&" if "?" in endpoint else "?"
        query = urlencode(
            {
                "api-version": "2019-08-01",
                "resource": "https://management.azure.com/",
            }
        )
        token = _json_request(
            "GET",
            f"{endpoint}{separator}{query}",
            headers={"X-IDENTITY-HEADER": _required("IDENTITY_HEADER")},
        )
        access_token = str(token["access_token"])
        _token_cache["access_token"] = access_token
        _token_cache["expires_on"] = float(token.get("expires_on", now + 300))
        return access_token


def _vm_url(operation: str | None = None) -> str:
    group = _required("MTT_GPU_RESOURCE_GROUP")
    vm_name = _required("MTT_GPU_VM_NAME")
    base = (
        "https://management.azure.com/subscriptions/"
        f"{_required('AZURE_SUBSCRIPTION_ID')}/resourceGroups/{group}"
        f"/providers/Microsoft.Compute/virtualMachines/{vm_name}"
    )
    suffix = f"/{operation}" if operation else ""
    return f"{base}{suffix}?api-version=2024-07-01"


def _arm_request(method: str, operation: str) -> dict[str, Any]:
    return _json_request(
        method,
        _vm_url(operation),
        headers={"Authorization": f"Bearer {_management_token()}"},
        timeout=20.0,
    )


def _authorized(header: str | None) -> bool:
    scheme, _, supplied = (header or "").partition(" ")
    expected = _required("MTT_COMPUTE_CONTROL_TOKEN")
    return scheme.lower() == "bearer" and hmac.compare_digest(supplied, expected)


def _power_state() -> str:
    view = _arm_request("GET", "instanceView")
    for item in view.get("statuses", []):
        code = str(item.get("code", ""))
        if code.startswith("PowerState/"):
            return code.split("/", 1)[1]
    return "unknown"


def _begin_start(state: str | None = None) -> bool:
    state = state or _power_state()
    if state in {"running", "starting"}:
        return False
    if state == "deallocating":
        log.info("vm.start_deferred", extra={"power_state": state})
        return False
    _arm_request("POST", "start")
    return True


def _begin_deallocate() -> None:
    _arm_request("POST", "deallocate")


async def _notify_api(
    state: str,
    *,
    job_ids: list[str] | None = None,
    message: str | None = None,
    event: str | None = None,
    event_id: str | None = None,
    boot_id: str | None = None,
    occurred_at: str | None = None,
    source: str = "compute_controller",
    details: dict[str, Any] | None = None,
) -> None:
    url = os.environ.get("MTT_API_COMPUTE_STATUS_URL")
    if not url:
        return
    payload: dict[str, Any] = {"state": state, "job_ids": job_ids or []}
    if message:
        payload["message"] = message
    if event:
        payload.update(
            {
                "event": event,
                "event_id": event_id or str(uuid.uuid4()),
                "boot_id": boot_id,
                "occurred_at": occurred_at or datetime.now(UTC).isoformat(),
                "source": source,
                "details": details or {},
            }
        )
    headers = {"Authorization": f"Bearer {_required('MTT_COMPUTE_CONTROL_TOKEN')}"}
    await asyncio.to_thread(
        _json_request,
        "POST",
        url,
        headers=headers,
        payload=payload,
        timeout=10.0,
    )


async def _safe_notify_api(
    state: str,
    *,
    job_ids: list[str] | None = None,
    message: str | None = None,
    event: str | None = None,
    event_id: str | None = None,
    boot_id: str | None = None,
    occurred_at: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        await _notify_api(
            state,
            job_ids=job_ids,
            message=message,
            event=event,
            event_id=event_id,
            boot_id=boot_id,
            occurred_at=occurred_at,
            details=details,
        )
    except Exception:
        log.exception("api.status_callback_failed")


async def _read_demand() -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {_required('MTT_COMPUTE_CONTROL_TOKEN')}"}
    return await asyncio.to_thread(
        _json_request,
        "GET",
        _required("MTT_API_COMPUTE_DEMAND_URL"),
        headers=headers,
        timeout=10.0,
    )


async def activate_request(
    authorization: str | None,
    body: Any,
) -> tuple[int, dict[str, Any]]:
    if not _authorized(authorization):
        return 401, {"detail": "Unauthorized"}
    if not isinstance(body, dict):
        return 400, {"detail": "Invalid JSON"}
    if body.get("schema_version") != 1 or body.get("action") != "ensure_running":
        return 400, {"detail": "Invalid compute-control contract"}
    supplied_job_ids = body.get("job_ids", [])
    if not isinstance(supplied_job_ids, list):
        return 400, {"detail": "job_ids must be an array"}
    job_ids = [str(value) for value in supplied_job_ids[:100]]
    try:
        power_state = await asyncio.to_thread(_power_state)
        # `ensure_running` es idempotente. ARM puede seguir devolviendo `deallocated` durante unos
        # segundos después de aceptar start; el reconciliador no debe convertir ese retardo de
        # consistencia en un segundo boot lógico. La API elimina/cambia el identificador cuando
        # abre una demanda nueva.
        supplied_boot_id = str(body.get("boot_id") or "") or None
        boot_id = supplied_boot_id or str(uuid.uuid4())
        await _safe_notify_api(
            "requested",
            job_ids=job_ids,
            event="activation_sent",
            boot_id=boot_id,
            occurred_at=str(body.get("activation_sent_at") or datetime.now(UTC).isoformat()),
            details={"power_state": power_state},
        )
        started = await asyncio.to_thread(_begin_start, power_state)
        await _safe_notify_api(
            "allocating" if started else "booting",
            job_ids=job_ids,
            event="arm_start_accepted" if started else None,
            boot_id=boot_id,
            details={"power_state": power_state},
        )
    except Exception:
        log.exception("vm.activation_failed")
        await _safe_notify_api(
            "error",
            job_ids=job_ids,
            message="Azure no pudo arrancar la VM GPU; se reintentará automáticamente.",
        )
        return 503, {"detail": "Activation failed"}
    return 202, {"accepted": True, "start_requested": started, "boot_id": boot_id}


async def reconcile_once() -> None:
    try:
        demand = await _read_demand()
    except Exception:
        # Fallo seguro: si la API no puede demostrar inactividad, no se apaga la VM.
        log.exception("demand.read_failed")
        return

    if bool(demand.get("demanded")):
        job_ids = [str(value) for value in demand.get("job_ids", [])[:100]]
        boot_id = str(demand.get("boot_id") or "") or None
        power_state = await asyncio.to_thread(_power_state)
        if power_state == "running":
            if boot_id:
                await _safe_notify_api(
                    "booting",
                    job_ids=job_ids,
                    event="vm_running",
                    boot_id=boot_id,
                    details={"power_state": power_state},
                )
            return
        if not boot_id:
            boot_id = str(uuid.uuid4())
            await _safe_notify_api(
                "requested",
                job_ids=job_ids,
                event="activation_sent",
                boot_id=boot_id,
                details={"power_state": power_state},
            )
        if await asyncio.to_thread(_begin_start, power_state):
            await _safe_notify_api(
                "allocating",
                job_ids=job_ids,
                event="arm_start_accepted",
                boot_id=boot_id,
                details={"power_state": power_state},
            )
        return

    if not bool(demand.get("safe_to_deallocate")):
        return
    if await asyncio.to_thread(_power_state) != "running":
        return

    elapsed = float(demand.get("idle_for_seconds", 0.0))
    idle_after = int(demand.get("idle_after_seconds", 300))
    if elapsed < idle_after:
        log.info("vm.idle_grace", extra={"elapsed": elapsed, "idle_after": idle_after})
        return

    # Segunda lectura justo antes de desasignar para reducir la ventana de carrera con un alta.
    latest = await _read_demand()
    if not bool(latest.get("safe_to_deallocate")) or float(
        latest.get("idle_for_seconds", 0.0)
    ) < idle_after:
        return
    await asyncio.to_thread(_begin_deallocate)
    log.info("vm.deallocation_requested")

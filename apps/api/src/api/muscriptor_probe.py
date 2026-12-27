"""Sonda HTTP ligera de MuScriptor para el plano de control del API."""

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class MuScriptorCapability:
    available: bool
    reason: str | None = None


async def probe_muscriptor(
    base_url: str, *, timeout_seconds: float = 2.0
) -> MuScriptorCapability:
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(f"{base_url.rstrip('/')}/health")
        if response.status_code == 200 and response.json().get("status") == "ok":
            return MuScriptorCapability(True)
        return MuScriptorCapability(False, f"salud HTTP {response.status_code}")
    except (httpx.HTTPError, ValueError) as exc:
        return MuScriptorCapability(False, f"local service is not accessible: {exc}")

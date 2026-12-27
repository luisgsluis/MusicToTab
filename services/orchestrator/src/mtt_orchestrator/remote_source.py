"""Descarga acotada de audio desde Azure Blob para los runtimes GPU remotos."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import httpx

MAX_REMOTE_AUDIO_BYTES = 200 * 1024 * 1024


class RemoteSourceError(ValueError):
    """La referencia remota no es segura, accesible o tiene un tamano valido."""


def validate_remote_source_url(source_url: str) -> None:
    parsed = urlparse(source_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host.endswith(".blob.core.windows.net"):
        raise RemoteSourceError("Only signed HTTPS Azure Blob sources are accepted")


async def download_remote_source(source_url: str, destination: Path) -> None:
    """Descarga un SAS de Azure sin redirecciones y sin superar el limite de subida del producto."""

    validate_remote_source_url(source_url)
    size = 0
    timeout = httpx.Timeout(300.0, connect=15.0, pool=15.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream("GET", source_url) as response:
                if response.status_code >= 400:
                    raise RemoteSourceError(
                        f"Azure Blob returned HTTP {response.status_code} for the signed source"
                    )
                declared = int(response.headers.get("content-length") or 0)
                if declared > MAX_REMOTE_AUDIO_BYTES:
                    raise RemoteSourceError("The signed audio exceeds the 200 MB product limit")
                with destination.open("wb") as output:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_REMOTE_AUDIO_BYTES:
                            raise RemoteSourceError(
                                "The signed audio exceeds the 200 MB product limit"
                            )
                        output.write(chunk)
    except httpx.HTTPError as exc:
        raise RemoteSourceError("Could not download the signed audio source") from exc
    if size == 0:
        raise RemoteSourceError("The signed audio source is empty")

"""Acceso intercambiable a la entrega de trabajos.

Redis + ARQ sigue siendo el backend local. En Azure, donde sólo hay un worker GPU y el estado de
cada etapa ya vive en PostgreSQL, ``database`` evita mantener un Redis Enterprise: la API conserva
el mismo contrato de enqueue y el worker frío sondea la máquina de estados persistida.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.constants import abort_jobs_ss, job_key_prefix, retry_key_prefix
from arq.jobs import deserialize_job
from fastapi import FastAPI, HTTPException, Request, status
from mtt_core.queues import ALL_QUEUES


@dataclass(frozen=True)
class DatabaseJobRef:
    job_id: str


class DatabaseQueuePool:
    """Adaptador mínimo sobre la máquina de estados durable de ``ProcessingJob``."""

    backend = "database"

    async def enqueue_job(self, *_args: Any, **kwargs: Any) -> DatabaseJobRef:
        return DatabaseJobRef(str(kwargs.get("_job_id") or uuid.uuid4()))

    async def zcard(self, _queue_name: str) -> int:
        # compute-demand calcula la demanda real desde ProcessingJob. Cero evita contar dos veces.
        return 0

    async def ping(self) -> bool:
        return True

    async def scan_iter(self, match: str = "*") -> AsyncIterator[str]:
        del match
        if False:  # pragma: no cover - generador asíncrono vacío
            yield ""

    async def get(self, _key: str) -> None:
        return None

    async def delete(self, *_keys: str) -> int:
        return 0

    async def zrem(self, _key: str, *_members: str) -> int:
        return 0

    async def aclose(self) -> None:
        return None


QueuePool = ArqRedis | DatabaseQueuePool


async def ensure_arq_pool(app: FastAPI) -> QueuePool:
    pool: QueuePool | None = getattr(app.state, "arq_pool", None)
    if pool is not None:
        return pool
    settings = app.state.settings
    if settings.queue_backend == "database":
        pool = DatabaseQueuePool()
    else:
        try:
            pool = await asyncio.wait_for(
                create_pool(RedisSettings.from_dsn(settings.redis_url), retry=1),
                timeout=5.0,
            )
        except (OSError, TimeoutError, ConnectionError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The job queue is not available",
            ) from exc
    app.state.arq_pool = pool
    return pool


async def get_arq_pool(request: Request) -> QueuePool:
    return await ensure_arq_pool(request.app)


async def close_arq_pool(app: FastAPI) -> None:
    pool: QueuePool | None = getattr(app.state, "arq_pool", None)
    if pool is not None:
        await pool.aclose()
        app.state.arq_pool = None


async def purge_queued_stage_messages(pool: QueuePool, application_job_id: str) -> int:
    """Retira entregas ARQ; con backend database basta el estado cancelado autoritativo."""
    if isinstance(pool, DatabaseQueuePool):
        return 0

    matched: list[tuple[str | bytes, str]] = []
    async for key in pool.scan_iter(match=f"{job_key_prefix}*"):
        raw = await pool.get(key)
        if not isinstance(raw, bytes):
            continue
        try:
            definition = deserialize_job(raw)
        except Exception:  # noqa: BLE001 — un payload ajeno/corrupto nunca rompe Cancelar
            continue
        if application_job_id not in {str(value) for value in definition.args}:
            continue
        key_text = key.decode(errors="replace") if isinstance(key, bytes) else key
        matched.append((key, key_text.removeprefix(job_key_prefix)))

    for key, arq_job_id in matched:
        for queue_name in ALL_QUEUES:
            await pool.zrem(queue_name, arq_job_id)
        await pool.zrem(abort_jobs_ss, arq_job_id)
        await pool.delete(key, f"{retry_key_prefix}{arq_job_id}")
    return len(matched)

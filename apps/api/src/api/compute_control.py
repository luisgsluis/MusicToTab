"""Solicitud idempotente de capacidad para workers elásticos.

La API no conoce Azure Resource Manager. Publica un contrato HTTP pequeño que puede implementar
una Azure Function con identidad administrada. El reconciliador vuelve a solicitar capacidad
mientras existan trabajos persistidos en ``waiting_for_compute``; por tanto, una caída entre el
commit de PostgreSQL y el webhook no deja un trabajo olvidado.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import FastAPI
from mtt_core.compute_timeline import (
    COMPUTE_BOOT_ID_KEY,
    compute_engine,
    compute_engine_class,
)
from mtt_core.jobs import JobState, backoff_seconds
from mtt_core.models import ProcessingJob
from mtt_core.queues import stage_dispatch_id, stage_queue
from observability import get_logger
from sqlalchemy import select

from api.queue import ensure_arq_pool
from api.worker_capabilities import read_worker_capabilities

log = get_logger("api.compute_control")


def _headers(token: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


async def request_compute(
    settings: Any,
    jobs: list[ProcessingJob],
    *,
    reason: str,
) -> bool:
    """Pide al controlador que garantice capacidad; las llamadas repetidas son intencionadas."""
    if settings.compute_control_backend == "none":
        return False
    if settings.compute_control_backend == "serverless":
        # La fila persistida es el evento: KEDA observa PostgreSQL y crea la réplica GPU.
        # No hay plano de control que invocar ni error transitorio entre commit y activación.
        log.info("compute.serverless_demand_persisted", jobs=len(jobs), reason=reason)
        return True
    if not settings.compute_control_url:
        log.error("compute.activation_not_configured")
        return False

    payload = {
        "schema_version": 1,
        "action": "ensure_running",
        "reason": reason,
        "queue": stage_queue(
            (jobs[0].params or {}).get("execution_profile")
            or (jobs[0].params or {}).get("separation_profile"),
            str(jobs[0].stage),
            execution_target="gpu",
            engine=compute_engine(jobs[0].params),
        ),
        "required_compute": "gpu",
        "required_engine": compute_engine(jobs[0].params),
        "engine_class": compute_engine_class(jobs[0].params),
        "required_instrument": None,
        "job_ids": [str(job.id) for job in jobs[:100]],
        "activation_sent_at": datetime.now(UTC).isoformat(),
        "boot_id": next(
            (
                str((job.params or {}).get(COMPUTE_BOOT_ID_KEY))
                for job in jobs
                if (job.params or {}).get(COMPUTE_BOOT_ID_KEY)
            ),
            None,
        ),
    }
    try:
        timeout = httpx.Timeout(settings.compute_control_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                settings.compute_control_url,
                json=payload,
                headers=_headers(settings.compute_control_token),
            )
        response.raise_for_status()
        log.info("compute.activation_requested", jobs=len(jobs), reason=reason)
        return True
    except httpx.HTTPError as exc:
        log.warning(
            "compute.activation_failed",
            jobs=len(jobs),
            reason=reason,
            error=str(exc),
        )
        return False


async def request_compute_for_job(settings: Any, job: ProcessingJob) -> bool:
    if job.state != JobState.WAITING_FOR_COMPUTE:
        return False
    return await request_compute(settings, [job], reason="job_submitted")


async def reconcile_compute(app: FastAPI) -> None:
    """Recupera tanto el webhook como un enqueue perdido usando identificadores estables."""
    settings = app.state.settings
    interval = settings.compute_reconcile_interval_seconds
    while True:
        try:
            pool = await ensure_arq_pool(app)
            workers = await read_worker_capabilities(pool)
            active_job_ids = {
                str(job_id) for worker in workers for job_id in worker.get("active_job_ids", [])
            }
            now = datetime.now(UTC)
            async with app.state.sessionmaker() as session:
                jobs = list(
                    (
                        await session.scalars(
                            select(ProcessingJob)
                            .where(
                                ProcessingJob.state.in_(
                                    (
                                        JobState.WAITING_FOR_COMPUTE,
                                        JobState.QUEUED,
                                        JobState.RETRYING,
                                        JobState.RUNNING,
                                        JobState.REVIEWABLE,
                                    )
                                ),
                                ProcessingJob.cancel_requested.is_(False),
                            )
                            .order_by(ProcessingJob.created_at)
                            .limit(100)
                        )
                    ).all()
                )
                jobs = [job for job in jobs if (job.params or {}).get("execution_target") == "gpu"]
                recovered = 0
                for job in jobs:
                    updated_at = job.updated_at
                    if updated_at is None:
                        continue
                    if updated_at.tzinfo is None:
                        updated_at = updated_at.replace(tzinfo=UTC)
                    age = (now - updated_at).total_seconds()
                    retry_due = (
                        job.state == JobState.RETRYING
                        and age >= backoff_seconds(job.retries) + interval
                    )
                    running_orphaned = (
                        job.state == JobState.RUNNING
                        and age >= settings.worker_stage_stale_seconds
                        and str(job.id) not in active_job_ids
                    )
                    if not retry_due and not running_orphaned:
                        continue
                    job.state = JobState.QUEUED
                    job.detail = "Recovering an interrupted stage…"
                    job.params = {
                        **(job.params or {}),
                        "dispatch_generation": int((job.params or {}).get("dispatch_generation", 0))
                        + 1,
                    }
                    recovered += 1
                if recovered:
                    await session.commit()
                    log.warning("compute.jobs_recovered", jobs=recovered)
                jobs = [
                    job
                    for job in jobs
                    if job.state
                    in {
                        JobState.WAITING_FOR_COMPUTE,
                        JobState.QUEUED,
                        JobState.REVIEWABLE,
                    }
                ]
            if jobs:
                for job in jobs:
                    profile = (job.params or {}).get("execution_profile") or (job.params or {}).get(
                        "separation_profile"
                    )
                    await pool.enqueue_job(
                        "run_stage",
                        str(job.id),
                        job.stage,
                        job.trace_id,
                        _queue_name=stage_queue(
                            profile,
                            str(job.stage),
                            execution_target=(job.params or {}).get("execution_target"),
                            engine=compute_engine(job.params),
                        ),
                        _job_id=stage_dispatch_id(
                            str(job.id),
                            str(job.stage),
                            int((job.params or {}).get("dispatch_generation", 0)),
                        ),
                    )
                await request_compute(
                    settings,
                    jobs,
                    reason="pending_reconciliation",
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - el reconciliador nunca tumba la API
            log.warning("compute.reconciliation_failed", error=str(exc))
        await asyncio.sleep(interval)

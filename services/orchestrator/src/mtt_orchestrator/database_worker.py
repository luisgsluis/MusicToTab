"""Worker Azure de una sola GPU sobre la máquina de estados PostgreSQL.

El backend local continúa usando ARQ. Este bucle sólo se activa en la imagen GPU y evita añadir
Redis Enterprise a un despliegue preliminar: toma una etapa persistida, la ejecuta y deja que
``pipeline.run_stage`` confirme de forma transaccional el siguiente estado.
"""

import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mtt_core.compute_timeline import compute_engine
from mtt_core.jobs import JobState, backoff_seconds
from mtt_core.models import ProcessingJob
from observability import get_logger
from sqlalchemy import select

from mtt_orchestrator.pipeline import record_job_compute_event
from mtt_orchestrator.pipeline import run_stage as run_pipeline_stage
from mtt_orchestrator.worker import shutdown, startup

log = get_logger("database-worker")
READY_MARKER = Path("/tmp/mtt-worker-ready")
POLL_SECONDS = max(0.25, float(os.environ.get("MTT_DATABASE_QUEUE_POLL_SECONDS", "1")))
JOB_FILTERS = {
    "all",
    "separation",
    "muscriptor",
    "non_muscriptor",
}


def _job_filter_mode() -> str:
    mode = os.environ.get("MTT_DATABASE_WORKER_JOB_FILTER", "all").strip().lower()
    if mode not in JOB_FILTERS:
        raise RuntimeError(
            "MTT_DATABASE_WORKER_JOB_FILTER debe seleccionar all, separation, "
            "muscriptor o non_muscriptor"
        )
    return mode


def _matches_job_filter(params: dict[str, Any], mode: str) -> bool:
    engine = compute_engine(params)
    if mode == "muscriptor":
        return engine == "muscriptor"
    if mode == "non_muscriptor":
        return engine != "muscriptor"
    if mode == "separation":
        return engine == mode
    return True


class NullRedis:
    """Satisface el heartbeat compartido; Azure informa disponibilidad mediante callback HTTP."""

    async def set(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def delete(self, *_args: Any, **_kwargs: Any) -> int:
        return 0


class DatabaseEnqueuer:
    async def enqueue_stage(
        self,
        job_id: str,
        stage: str,
        trace_id: str | None,
        defer_seconds: float = 0.0,
        dispatch_generation: int | None = None,
    ) -> None:
        # run_stage ya confirmó job.stage/state. El bucle volverá a observarlo; para RETRYING
        # respeta backoff_seconds antes de seleccionarlo.
        log.info(
            "database_queue.stage_visible",
            job_id=job_id,
            stage=stage,
            trace_id=trace_id,
            defer_seconds=defer_seconds,
            dispatch_generation=dispatch_generation,
        )


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=UTC)
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _next_job(ctx: dict[str, Any]) -> tuple[str, str, str | None] | None:
    now = datetime.now(UTC)
    async with ctx["sessionmaker"]() as session:
        candidates = list(
            (
                await session.scalars(
                    select(ProcessingJob)
                    .where(
                        ProcessingJob.state.in_(
                            (
                                JobState.WAITING_FOR_COMPUTE,
                                JobState.QUEUED,
                                JobState.RETRYING,
                                JobState.REVIEWABLE,
                                JobState.RUNNING,
                            )
                        ),
                        ProcessingJob.cancel_requested.is_(False),
                    )
                    .order_by(ProcessingJob.created_at)
                    .limit(100)
                )
            ).all()
        )
    for job in candidates:
        params = job.params or {}
        if params.get("execution_target") != "gpu" or not job.stage:
            continue
        if not _matches_job_filter(params, ctx["job_filter"]):
            continue
        age = max(0.0, (now - _utc(job.updated_at)).total_seconds())
        if job.state == JobState.RETRYING and age < backoff_seconds(job.retries):
            continue
        if job.state == JobState.RUNNING and age < ctx["settings"].worker_stage_stale_seconds:
            continue
        return str(job.id), str(job.stage), job.trace_id
    return None


async def run() -> None:
    if os.environ.get("MTT_QUEUE_BACKEND", "redis") != "database":
        raise RuntimeError("database_worker exige MTT_QUEUE_BACKEND=database")
    ctx: dict[str, Any] = {"redis": NullRedis(), "job_filter": _job_filter_mode()}
    await startup(ctx)
    enqueuer = DatabaseEnqueuer()
    try:
        while True:
            READY_MARKER.touch()
            candidate = await _next_job(ctx)
            if candidate is None:
                await asyncio.sleep(POLL_SECONDS)
                continue
            job_id, stage, trace_id = candidate
            await record_job_compute_event(
                ctx["sessionmaker"],
                job_id,
                "job_claimed",
                source="database_worker",
            )
            active_jobs: set[str] = ctx["active_job_ids"]
            active_jobs.add(job_id)
            try:
                await run_pipeline_stage(
                    job_id,
                    stage,
                    sessionmaker=ctx["sessionmaker"],
                    storage=ctx["storage"],
                    settings=ctx["settings"],
                    enqueuer=enqueuer,
                    trace_id=trace_id,
                )
            finally:
                active_jobs.discard(job_id)
    finally:
        await shutdown(ctx)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()

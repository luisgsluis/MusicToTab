"""Salud del servicio, métricas y trabajo de prueba de la cola (F0.9, F0.12, T8)."""

import asyncio
import hmac
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import redis.asyncio as aioredis
from arq.connections import ArqRedis
from arq.jobs import Job
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from mtt_core.compute_timeline import (
    COMPUTE_BOOT_ID_KEY,
    COMPUTE_EVENT_NAMES,
    append_compute_event,
    compute_engine,
    compute_engine_class,
    new_compute_event,
)
from mtt_core.config import MUSCRIPTOR_MODEL
from mtt_core.jobs import COMPUTE_PREPARATION_END_PROGRESS, TERMINAL_STATES
from mtt_core.models import AudioAsset, Export, ProcessingJob, ProductEvent, Project, Track
from mtt_core.queues import ALL_QUEUES, FAST_QUEUE, GPU_QUEUES, gpu_engine_queue
from observability import current_trace_id
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from api.muscriptor_probe import probe_muscriptor
from api.queue import DatabaseQueuePool, ensure_arq_pool, get_arq_pool
from api.worker_capabilities import live_capability_snapshot

router = APIRouter(tags=["system"])

ArqPoolDep = Annotated[ArqRedis, Depends(get_arq_pool)]


def _require_compute_token(authorization: str | None, expected: str | None) -> None:
    if not expected:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Compute control is not configured")
    scheme, _, supplied = (authorization or "").partition(" ")
    valid = scheme.lower() == "bearer" and hmac.compare_digest(supplied, expected)
    if not valid:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid compute-control credential",
        )


class ComputeStatusUpdate(BaseModel):
    state: Literal[
        "requested",
        "allocating",
        "booting",
        "preparing_models",
        "ready",
        "error",
    ]
    phase_progress: float | None = Field(default=None, ge=0.0, le=1.0)
    message: str | None = Field(default=None, max_length=240)
    job_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    event: (
        Literal[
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
        ]
        | None
    ) = None
    event_id: uuid.UUID | None = None
    boot_id: uuid.UUID | None = None
    occurred_at: datetime | None = None
    source: str = Field(default="unknown", min_length=1, max_length=32)
    engine: Literal["separation", "muscriptor"] | None = None
    details: dict[str, Any] = Field(default_factory=dict)


def _compute_progress(update: ComputeStatusUpdate) -> tuple[int, str]:
    labels = {
        "requested": (1, "Preparing engines…"),
        "allocating": (3, "Checking signal paths…"),
        "booting": (6, "Analyzing curvature…"),
        "preparing_models": (7, "Calibrating harmonics…"),
        "ready": (
            COMPUTE_PREPARATION_END_PROGRESS,
            "Tuning the workspace…",
        ),
        "error": (0, "Preparation was interrupted; retrying…"),
    }
    progress, detail = labels[update.state]
    if update.state == "preparing_models" and update.phase_progress is not None:
        progress = 7 + round(7 * update.phase_progress)
        detail = f"Calibrating harmonics ({update.phase_progress:.0%})…"
    event_labels = {
        "activation_sent": (1, "Preparing engines…"),
        "arm_start_accepted": (3, "Checking signal paths…"),
        "vm_running": (5, "Analyzing curvature…"),
        "guest_agent_ready": (7, "Aligning time signatures…"),
        "data_disk_mounted": (8, "Loading the sound palette…"),
        "nvidia_ready": (10, "Balancing harmonics…"),
        "docker_ready": (11, "Calibrating resonance…"),
        "engine_process_started": (12, "Warming up the studio…"),
        "model_load_started": (13, "Tuning the workspace…"),
        "model_ready": (COMPUTE_PREPARATION_END_PROGRESS, "Finalizing preparation…"),
        "job_claimed": (COMPUTE_PREPARATION_END_PROGRESS, "Finalizing preparation…"),
        "inference_started": (COMPUTE_PREPARATION_END_PROGRESS, "Starting musical analysis…"),
    }
    if update.event in event_labels:
        progress, detail = event_labels[update.event]
    return progress, update.message or detail


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness: el proceso responde."""
    return {"status": "ok"}


@router.get("/v1/system/compute-demand")
async def compute_demand(
    request: Request,
    pool: ArqPoolDep,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Contrato protegido para que el controlador decida arranque o desasignación de la VM.

    PostgreSQL y Redis se consultan juntos: nunca se considera segura la desasignación si queda
    un trabajo GPU activo en la base de datos o un mensaje en la cola quality.
    """
    settings = request.app.state.settings
    if not settings.elastic_compute_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Elastic compute is not enabled")
    _require_compute_token(authorization, settings.compute_control_token)

    async with request.app.state.sessionmaker() as session:
        active = list(
            (
                await session.scalars(
                    select(ProcessingJob)
                    .where(
                        ProcessingJob.state.not_in(TERMINAL_STATES),
                        ProcessingJob.cancel_requested.is_(False),
                    )
                    .order_by(ProcessingJob.created_at)
                )
            ).all()
        )
        recent = list(
            (
                await session.scalars(
                    select(ProcessingJob).order_by(ProcessingJob.updated_at.desc()).limit(250)
                )
            ).all()
        )
    gpu_jobs = [job for job in active if (job.params or {}).get("execution_target") == "gpu"]
    state_counts: dict[str, int] = {}
    for job in gpu_jobs:
        state_counts[str(job.state)] = state_counts.get(str(job.state), 0) + 1
    job_ids = [str(job.id) for job in gpu_jobs[:100]]
    boot_id = next(
        (
            str((job.params or {}).get(COMPUTE_BOOT_ID_KEY))
            for job in gpu_jobs
            if (job.params or {}).get(COMPUTE_BOOT_ID_KEY)
        ),
        None,
    )
    try:
        queue_depths = {queue: int(await pool.zcard(queue)) for queue in GPU_QUEUES}
        queue_depth = sum(queue_depths.values())
    except Exception as exc:  # noqa: BLE001 - ante duda, impide apagar capacidad
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "GPU queue demand cannot be determined safely",
        ) from exc

    demanded = bool(gpu_jobs) or queue_depth > 0
    last_activity = next(
        (
            job.updated_at
            for job in recent
            if (job.params or {}).get("execution_target") == "gpu" and job.updated_at is not None
        ),
        None,
    )
    if last_activity is not None and last_activity.tzinfo is None:
        last_activity = last_activity.replace(tzinfo=UTC)
    idle_for_seconds = (
        max(0.0, (datetime.now(UTC) - last_activity).total_seconds())
        if not demanded and last_activity is not None
        else settings.compute_idle_seconds
        if not demanded
        else 0.0
    )
    required_job = gpu_jobs[0] if gpu_jobs else None
    engines_in_order = list(dict.fromkeys(compute_engine(job.params) for job in gpu_jobs))
    return {
        "schema_version": 2,
        "required_state": "running" if demanded else "deallocated",
        "demanded": demanded,
        "safe_to_deallocate": not demanded,
        "active_jobs": len(gpu_jobs),
        "job_ids": job_ids,
        "boot_id": boot_id,
        "required_engine": compute_engine(required_job.params) if required_job else None,
        "engine_class": compute_engine_class(required_job.params) if required_job else None,
        "required_instrument": None,
        "engines": engines_in_order,
        "engine_classes": list(dict.fromkeys(compute_engine_class(job.params) for job in gpu_jobs)),
        "states": state_counts,
        "queue": gpu_engine_queue(compute_engine(required_job.params)) if required_job else None,
        "queue_depth": queue_depth,
        "queue_depths": queue_depths,
        "idle_after_seconds": settings.compute_idle_seconds,
        "idle_for_seconds": idle_for_seconds,
        "last_activity_at": last_activity.isoformat() if last_activity else None,
    }


@router.post("/v1/system/compute-status")
async def update_compute_status(
    body: ComputeStatusUpdate,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Recibe progreso de ARM/cloud-init/worker y lo hace visible por REST y SSE."""
    settings = request.app.state.settings
    if not settings.elastic_compute_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Elastic compute is not enabled")
    _require_compute_token(authorization, settings.compute_control_token)
    mapped_progress, detail = _compute_progress(body)

    async with request.app.state.sessionmaker() as session:
        query = (
            select(ProcessingJob)
            .where(
                ProcessingJob.state.not_in(TERMINAL_STATES),
                ProcessingJob.cancel_requested.is_(False),
            )
            .with_for_update()
        )
        if body.job_ids:
            query = query.where(ProcessingJob.id.in_(body.job_ids))
        jobs = [
            job
            for job in (await session.scalars(query)).all()
            if (job.params or {}).get("execution_target") == "gpu"
            and (body.engine is None or compute_engine(job.params) == body.engine)
        ]
        for job in jobs:
            job.progress = max(int(job.progress), mapped_progress)
            job.detail = detail
            if body.event:
                boot_id = (
                    str(body.boot_id or (job.params or {}).get(COMPUTE_BOOT_ID_KEY) or "") or None
                )
                event = new_compute_event(
                    body.event,
                    source=body.source,
                    boot_id=boot_id,
                    engine=body.engine or compute_engine(job.params),
                    occurred_at=body.occurred_at.isoformat() if body.occurred_at else None,
                    event_id=str(body.event_id) if body.event_id else None,
                    details=body.details,
                )
                job.params, _ = append_compute_event(job.params, event, once_per_boot=True)
        await session.commit()
    return {
        "updated_jobs": len(jobs),
        "state": body.state,
        "progress": mapped_progress,
        "event": body.event,
        "allowed_events": len(COMPUTE_EVENT_NAMES),
    }


@router.get("/v1/system/capabilities")
async def model_capabilities(request: Request, pool: ArqPoolDep) -> dict[str, Any]:
    """Matriz de perfiles/modelos para preflight de API/UI (IM-103/106)."""
    settings = request.app.state.settings
    snapshot = await live_capability_snapshot(
        pool,
        quality_configured=settings.quality_profile_enabled,
        elastic_compute_enabled=settings.elastic_compute_enabled,
        expected_device="cuda" if settings.elastic_compute_enabled else settings.compute_backend,
    )
    muscriptor_probe = None
    if settings.muscriptor_enabled and settings.muscriptor_capability_probe_enabled:
        muscriptor_probe = await probe_muscriptor(settings.muscriptor_base_url)
    available = settings.muscriptor_enabled and bool(
        (muscriptor_probe and muscriptor_probe.available) or settings.elastic_compute_enabled
    )
    ready = bool(muscriptor_probe and muscriptor_probe.available)
    state = (
        "ready"
        if ready
        else "cold"
        if settings.muscriptor_enabled and settings.elastic_compute_enabled
        else "unavailable"
    )
    reason = (
        muscriptor_probe.reason
        if muscriptor_probe and not muscriptor_probe.available
        else None
        if settings.muscriptor_enabled
        else "MuScriptor is not enabled"
    )
    snapshot["transcription_engines"] = {
        "muscriptor": {
            "available": available,
            "ready": ready,
            "state": state,
            "configured": settings.muscriptor_enabled,
            "reason": reason,
            "model": MUSCRIPTOR_MODEL,
            "device": settings.muscriptor_device,
            "direct_audio": True,
        },
    }
    snapshot["authentication"] = {
        "enabled": not settings.auth_disabled,
        "mode": "google_session" if not settings.auth_disabled else "local_test_bypass",
    }
    return snapshot


@router.get("/metrics")
async def metrics(request: Request, pool: ArqPoolDep) -> Response:
    """Métricas en formato de texto Prometheus (T8): trabajos por estado y etapa, minutos de
    audio procesados, y recuentos de entidades. Los scrapers de Prometheus lo consumen; sirve de
    base para el dashboard de coste (T11) y las alertas (T10)."""
    sessionmaker = request.app.state.sessionmaker
    lines: list[str] = []

    def gauge(name: str, value: float, labels: dict[str, str] | None = None, help_text: str = ""):
        if help_text:
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} gauge")
        label_str = ""
        if labels:
            inner = ",".join(f'{k}="{v}"' for k, v in labels.items())
            label_str = f"{{{inner}}}"
        lines.append(f"{name}{label_str} {value}")

    async with sessionmaker() as session:
        by_state = await session.execute(
            select(ProcessingJob.state, func.count()).group_by(ProcessingJob.state)
        )
        states = dict(by_state.all())
        for state in (
            "created",
            "queued",
            "running",
            "retrying",
            "waiting_for_compute",
            "reviewable",
            "completed",
            "failed",
            "cancelled",
        ):
            gauge(
                "mtt_jobs",
                float(states.get(state, 0)),
                {"state": state},
                "Trabajos por estado" if state == "created" else "",
            )

        by_stage = await session.execute(
            select(ProcessingJob.stage, func.count())
            .where(ProcessingJob.state.in_(("running", "queued", "retrying")))
            .group_by(ProcessingJob.stage)
        )
        for stage, count in by_stage.all():
            if stage:
                gauge("mtt_jobs_in_stage", float(count), {"stage": stage})

        total_seconds = await session.scalar(
            select(func.coalesce(func.sum(AudioAsset.duration_seconds), 0.0)).where(
                AudioAsset.kind == "original"
            )
        )
        gauge(
            "mtt_audio_minutes_total",
            float(total_seconds or 0.0) / 60.0,
            None,
            "Minutos de audio original ingeridos",
        )

        for name, model in (("projects", Project), ("tracks", Track), ("exports", Export)):
            count = await session.scalar(select(func.count()).select_from(model))
            gauge(f"mtt_{name}_total", float(count or 0), None, f"Total de {name}")

        stored = await session.scalar(
            select(func.coalesce(func.sum(AudioAsset.size_bytes), 0)).where(
                AudioAsset.status == "ready"
            )
        )
        gauge("mtt_storage_bytes", float(stored or 0), None, "Bytes de audio almacenados")

        product_events = await session.execute(
            select(
                ProductEvent.name,
                ProductEvent.instrument,
                ProductEvent.effective_profile,
                func.count(),
                func.sum(ProductEvent.value),
            ).group_by(
                ProductEvent.name,
                ProductEvent.instrument,
                ProductEvent.effective_profile,
            )
        )
        for index, (event_name, instrument, profile, count, value_sum) in enumerate(
            product_events.all()
        ):
            labels = {
                "event": event_name,
                "instrument": instrument,
                "profile": profile,
            }
            gauge(
                "mtt_product_events_total",
                float(count),
                labels,
                "Eventos de producto anónimos y consentidos" if index == 0 else "",
            )
            gauge("mtt_product_event_value_sum", float(value_sum or 0.0), labels)

    for queue_name in ALL_QUEUES:
        try:
            depth = await pool.zcard(queue_name)
        except Exception:  # noqa: BLE001 - métricas best effort si Redis no responde
            depth = -1
        gauge(
            "mtt_queue_depth",
            float(depth),
            {"queue": queue_name},
            "Profundidad ARQ; -1 indica Redis no disponible" if queue_name == ALL_QUEUES[0] else "",
        )

    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict[str, Any]:
    """Readiness: comprueba PostgreSQL y el backend de entrega configurado."""
    checks: dict[str, str] = {}

    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"

    capabilities: dict[str, Any]
    if request.app.state.settings.queue_backend == "database":
        pool = await ensure_arq_pool(request.app)
        checks["queue"] = "ok"
        capabilities = await live_capability_snapshot(
            pool,
            quality_configured=request.app.state.settings.quality_profile_enabled,
            elastic_compute_enabled=request.app.state.settings.elastic_compute_enabled,
            expected_device=(
                "cuda"
                if request.app.state.settings.elastic_compute_enabled
                else request.app.state.settings.compute_backend
            ),
        )
    else:
        client = aioredis.from_url(
            request.app.state.settings.redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        try:
            await asyncio.wait_for(client.ping(), timeout=2.0)
            checks["redis"] = "ok"
            capabilities = await live_capability_snapshot(
                client,
                quality_configured=request.app.state.settings.quality_profile_enabled,
                elastic_compute_enabled=request.app.state.settings.elastic_compute_enabled,
                expected_device=(
                    "cuda"
                    if request.app.state.settings.elastic_compute_enabled
                    else request.app.state.settings.compute_backend
                ),
            )
        except Exception:
            checks["redis"] = "unavailable"
            capabilities = await live_capability_snapshot(
                object(),
                quality_configured=request.app.state.settings.quality_profile_enabled,
                elastic_compute_enabled=request.app.state.settings.elastic_compute_enabled,
                expected_device=(
                    "cuda"
                    if request.app.state.settings.elastic_compute_enabled
                    else request.app.state.settings.compute_backend
                ),
            )
        finally:
            await client.aclose()

    ready = all(v == "ok" for v in checks.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "ready": ready,
        "checks": checks,
        "capabilities": capabilities,
    }


class PingJobRequest(BaseModel):
    message: str = "ping"


class PingJobResponse(BaseModel):
    job_id: str


@router.post(
    "/v1/system/jobs/ping",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PingJobResponse,
)
async def enqueue_ping(body: PingJobRequest, pool: ArqPoolDep) -> PingJobResponse:
    """Encola una tarea dummy que el worker ejecuta, propagando el trace_id."""
    job = await pool.enqueue_job(
        "ping",
        message=body.message,
        trace_id=current_trace_id(),
        _queue_name=FAST_QUEUE,
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The job was already queued"
        )
    return PingJobResponse(job_id=job.job_id)


@router.get("/v1/system/jobs/{job_id}")
async def job_status(job_id: str, pool: ArqPoolDep) -> dict[str, Any]:
    if isinstance(pool, DatabaseQueuePool):
        return {
            "job_id": job_id,
            "status": "accepted",
            "success": None,
            "result": None,
        }
    job = Job(job_id, pool)
    job_state = await job.status()
    info = await job.result_info()
    return {
        "job_id": job_id,
        "status": job_state.value,
        "success": info.success if info else None,
        "result": info.result if info and info.success else None,
    }

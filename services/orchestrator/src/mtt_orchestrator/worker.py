"""Worker ARQ CPU enrutable por perfil; publicación usa una cola independiente (IM-501)."""

# La afinidad se configura antes de importar NumPy/Torch/ONNX; por eso los imports de aplicación
# aparecen después de este bloque intencionadamente.
# ruff: noqa: E402

import asyncio
import contextlib
import json
import os
import socket
import time
from datetime import UTC, datetime, timedelta
from typing import Any


def _available_cpu_count() -> int:
    get_affinity = getattr(os, "sched_getaffinity", None)
    if get_affinity is not None:
        return len(get_affinity(0))
    return os.cpu_count() or 1


def _configured_cpu_threads() -> int:
    configured = int(os.environ.get("MTT_CPU_THREADS", "0"))
    return configured if configured > 0 else _available_cpu_count()


CPU_THREADS = _configured_cpu_threads()
for thread_variable in (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ.setdefault(thread_variable, str(CPU_THREADS))

import httpx
from arq.connections import ArqRedis, RedisSettings
from model_adapters import capability_matrix, get_separator
from mtt_core.config import MUSCRIPTOR_MODEL, get_settings
from mtt_core.db import create_engine, create_sessionmaker
from mtt_core.queues import PUBLISH_QUEUE, stage_dispatch_id
from mtt_core.storage import build_storage, close_storage, ensure_storage_ready
from observability import bind_trace_id, clear_context, configure_logging, get_logger

from mtt_orchestrator.muscriptor_client import probe_muscriptor
from mtt_orchestrator.pipeline import purge_orphan_workdirs
from mtt_orchestrator.pipeline import run_stage as _run_stage
from mtt_orchestrator.stages import register_all_stages

register_all_stages()

log = get_logger("worker")

STAGE_TASK = "run_stage"
WORKER_CAPABILITY_KEY_PREFIX = "mtt:worker-capabilities:"
WORKER_CAPABILITY_TTL_SECONDS = 45
WORKER_CAPABILITY_INTERVAL_SECONDS = 15


class ArqEnqueuer:
    def __init__(
        self,
        redis: ArqRedis,
        queue_name: str,
        *,
        route_publish_to_current: bool = False,
    ):
        self.redis = redis
        self.queue_name = queue_name
        self.route_publish_to_current = route_publish_to_current

    async def enqueue_stage(
        self,
        job_id: str,
        stage: str,
        trace_id: str | None,
        defer_seconds: float = 0.0,
        dispatch_generation: int | None = None,
    ) -> None:
        arq_job_id = (
            stage_dispatch_id(job_id, stage, dispatch_generation)
            if dispatch_generation is not None
            else None
        )
        await self.redis.enqueue_job(
            STAGE_TASK,
            job_id,
            stage,
            trace_id,
            _queue_name=(
                self.queue_name
                if stage != "publish" or self.route_publish_to_current
                else PUBLISH_QUEUE
            ),
            _defer_by=timedelta(seconds=defer_seconds) if defer_seconds else None,
            _job_id=arq_job_id,
        )


async def ping(
    ctx: dict[str, Any], message: str = "ping", trace_id: str | None = None
) -> dict[str, Any]:
    clear_context()
    if trace_id:
        bind_trace_id(trace_id)
    log.info("ping.received", message=message, job_id=ctx.get("job_id"))
    return {"pong": True, "echo": message}


async def run_stage(
    ctx: dict[str, Any], job_id: str, stage: str, trace_id: str | None = None
) -> dict[str, Any]:
    active_jobs: set[str] = ctx.setdefault("active_job_ids", set())
    active_jobs.add(job_id)
    try:
        return await _run_stage(
            job_id,
            stage,
            sessionmaker=ctx["sessionmaker"],
            storage=ctx["storage"],
            settings=ctx["settings"],
            enqueuer=ArqEnqueuer(
                ctx["redis"],
                ctx["queue_name"],
                route_publish_to_current=(
                    ctx["settings"].elastic_compute_enabled
                    and ctx["settings"].compute_backend == "cuda"
                ),
            ),
            trace_id=trace_id,
        )
    finally:
        active_jobs.discard(job_id)


def _worker_id() -> str:
    return os.environ.get("MTT_WORKER_ID", f"{socket.gethostname()}-{os.getpid()}")


def _capability_probe_enabled() -> bool:
    return os.environ.get("MTT_WORKER_CAPABILITY_PROBE_ENABLED", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


async def publish_capabilities(ctx: dict[str, Any]) -> None:
    worker_id = ctx["worker_id"]
    settings = ctx["settings"]
    payload = {
        "schema_version": 1,
        "worker_id": worker_id,
        "queue_name": ctx["queue_name"],
        "engine": os.environ.get("MTT_WORKER_ENGINE") or None,
        "engine_class": os.environ.get("MTT_WORKER_ENGINE_CLASS") or None,
        "instrument": os.environ.get("MTT_WORKER_PREWARM_INSTRUMENT") or None,
        "observed_at": datetime.now(UTC).isoformat(),
        "ttl_seconds": WORKER_CAPABILITY_TTL_SECONDS,
        "active_job_ids": sorted(ctx.get("active_job_ids", set())),
        "capabilities": capability_matrix(
            quality_configured=settings.quality_profile_enabled,
            runtime_authoritative=True,
        ),
    }
    await ctx["redis"].set(
        f"{WORKER_CAPABILITY_KEY_PREFIX}{worker_id}",
        json.dumps(payload, sort_keys=True),
        ex=WORKER_CAPABILITY_TTL_SECONDS,
    )


async def capability_heartbeat(ctx: dict[str, Any]) -> None:
    while True:
        try:
            await publish_capabilities(ctx)
        except Exception as exc:  # noqa: BLE001 - heartbeat best effort, no tumba trabajos
            log.warning("worker.capability_heartbeat_failed", error=str(exc))
        await asyncio.sleep(WORKER_CAPABILITY_INTERVAL_SECONDS)


async def report_compute_status(
    settings: Any,
    state: str,
    *,
    phase_progress: float | None = None,
    message: str | None = None,
    event: str | None = None,
    engine: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Informa a la API del arranque GPU; no bloquea el worker si el callback falla."""
    if not settings.compute_status_url or not settings.elastic_compute_enabled:
        return
    payload: dict[str, Any] = {"state": state}
    if engine:
        payload["engine"] = engine
    if phase_progress is not None:
        payload["phase_progress"] = phase_progress
    if message:
        payload["message"] = message
    if event:
        payload.update(
            {
                "event": event,
                "source": "worker",
                "occurred_at": datetime.now(UTC).isoformat(),
                "details": details or {},
            }
        )
    headers = (
        {"Authorization": f"Bearer {settings.compute_control_token}"}
        if settings.compute_control_token
        else {}
    )
    try:
        timeout = httpx.Timeout(settings.compute_control_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                settings.compute_status_url,
                json=payload,
                headers=headers,
            )
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - telemetría best effort
        log.warning("worker.compute_status_failed", state=state, error=str(exc))


async def wait_for_muscriptor(settings: Any, *, progress_start: float = 0.7) -> None:
    """Espera la carga del daemon en Azure para no declarar listo un worker incompleto."""
    started = time.monotonic()
    timeout = float(settings.muscriptor_startup_timeout_seconds)
    last_reason = "service is not accessible yet"
    while True:
        capability = await probe_muscriptor(settings.muscriptor_base_url)
        if capability.available:
            await report_compute_status(
                settings,
                "preparing_models",
                phase_progress=1.0,
                message=f"MuScriptor {MUSCRIPTOR_MODEL} loaded on the GPU…",
                event="model_ready",
                engine="muscriptor",
                details={
                    "model": MUSCRIPTOR_MODEL,
                    "device": settings.muscriptor_device,
                    "elapsed_seconds": time.monotonic() - started,
                },
            )
            return
        last_reason = capability.reason or last_reason
        elapsed = time.monotonic() - started
        if elapsed >= timeout:
            raise RuntimeError(f"MuScriptor was not ready: {last_reason}")
        fraction = progress_start + (0.95 - progress_start) * min(1.0, elapsed / timeout)
        await report_compute_status(
            settings,
            "preparing_models",
            phase_progress=fraction,
            message=f"Loading MuScriptor {MUSCRIPTOR_MODEL} on the GPU…",
        )
        await asyncio.sleep(5.0)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging("worker", settings.log_level)
    await report_compute_status(settings, "booting")
    purged_workdirs = purge_orphan_workdirs(settings.work_dir)
    if purged_workdirs:
        log.info("worker.orphan_workdirs_purged", directories=purged_workdirs)
    ctx["settings"] = settings
    ctx["active_job_ids"] = set()
    ctx["queue_name"] = WorkerSettings.queue_name
    ctx["engine"] = create_engine(settings.database_url)
    ctx["sessionmaker"] = create_sessionmaker(ctx["engine"])
    storage = build_storage(settings)
    try:
        await ensure_storage_ready(storage)
    except Exception as exc:  # noqa: BLE001
        if settings.environment.lower() not in {"local", "test", "dev", "development"}:
            raise
        log.warning("storage.backend_unavailable", error=str(exc))
    ctx["storage"] = storage
    configured_prewarm_mode = os.environ.get("MTT_WORKER_PREWARM_MODE")
    prewarm_mode = (configured_prewarm_mode or "all").strip().lower()
    if prewarm_mode not in {
        "all",
        "adapters",
        "separation",
        "muscriptor",
        "none",
    }:
        raise RuntimeError(
            "MTT_WORKER_PREWARM_MODE must be all, adapters, separation, muscriptor, or none"
        )
    # Importar Torch hace que Artifact Streaming materialice gran parte del runtime CUDA. En el
    # worker serverless sin precarga se difiere hasta la etapa neuronal, una vez que el trabajo ya
    # ha dejado `waiting_for_compute` y la UI puede mostrar el progreso real.
    torch_timings: dict[str, float] = {}
    torch_prewarm = prewarm_mode in {"all", "adapters", "separation"}
    if torch_prewarm:
        try:
            torch_import_started = time.perf_counter()
            import torch

            torch_timings["torch_import_seconds"] = time.perf_counter() - torch_import_started

            torch.set_num_threads(CPU_THREADS)
            torch.set_num_interop_threads(max(1, min(4, CPU_THREADS // 2)))
            if settings.compute_backend == "cuda" and torch.cuda.is_available():
                first_kernel_started = time.perf_counter()
                torch.empty(1, device="cuda").add_(1)
                torch.cuda.synchronize()
                torch_timings["first_cuda_kernel_seconds"] = (
                    time.perf_counter() - first_kernel_started
                )
        except (ImportError, RuntimeError):
            pass
    if settings.quality_profile_enabled and prewarm_mode != "none":
        prewarm_started = time.perf_counter()
        prewarm_separator = prewarm_mode in {"all", "adapters", "separation"}
        prewarm_adapters = prewarm_separator
        wait_for_muscriptor_gpu = settings.muscriptor_enabled and (
            prewarm_mode == "muscriptor"
            or (prewarm_mode == "all" and settings.elastic_compute_enabled)
        )
        adapter_progress_end = 0.7 if prewarm_adapters and wait_for_muscriptor_gpu else 1.0
        separator_progress_end = adapter_progress_end
        try:
            await report_compute_status(settings, "preparing_models", phase_progress=0.0)
            if prewarm_separator:
                separator_started = time.perf_counter()
                await report_compute_status(
                    settings,
                    "preparing_models",
                    phase_progress=0.0,
                    event="model_load_started",
                    engine="separation",
                    details={
                        "model": "bs-roformer",
                        "device": settings.compute_backend,
                        **torch_timings,
                    },
                )
                get_separator("quality")
                await report_compute_status(
                    settings,
                    "preparing_models",
                    phase_progress=separator_progress_end,
                    event="model_ready",
                    engine="separation",
                    details={
                        "model": "bs-roformer",
                        "device": settings.compute_backend,
                        "elapsed_seconds": time.perf_counter() - separator_started,
                    },
                )
            if wait_for_muscriptor_gpu:
                await report_compute_status(
                    settings,
                    "preparing_models",
                    phase_progress=adapter_progress_end if prewarm_adapters else 0.0,
                    event="model_load_started",
                    engine="muscriptor",
                    details={
                        "model": MUSCRIPTOR_MODEL,
                        "device": settings.muscriptor_device,
                        **torch_timings,
                    },
                )
                await wait_for_muscriptor(
                    settings,
                    progress_start=adapter_progress_end if prewarm_adapters else 0.0,
                )
        except Exception as exc:
            await report_compute_status(
                settings,
                "error",
                message=f"GPU models could not be prepared: {type(exc).__name__}",
            )
            raise
        ctx["model_prewarm_seconds"] = time.perf_counter() - prewarm_started
        log.info(
            "worker.models_prewarmed",
            profile="quality",
            mode=prewarm_mode,
            seconds=ctx["model_prewarm_seconds"],
            compute_backend=settings.compute_backend,
        )
    ctx["worker_id"] = _worker_id()
    capability_probe_enabled = _capability_probe_enabled()
    if capability_probe_enabled:
        await publish_capabilities(ctx)
    await report_compute_status(
        settings,
        "ready",
        phase_progress=1.0,
        engine=os.environ.get("MTT_WORKER_ENGINE") or None,
    )
    ctx["capability_heartbeat_task"] = (
        asyncio.create_task(capability_heartbeat(ctx)) if capability_probe_enabled else None
    )
    log.info(
        "worker.startup",
        environment=settings.environment,
        worker_id=ctx["worker_id"],
        cpu_threads=CPU_THREADS,
        max_jobs=WorkerSettings.max_jobs,
        queue_name=WorkerSettings.queue_name,
        capability_probe_enabled=capability_probe_enabled,
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    task = ctx.get("capability_heartbeat_task")
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    worker_id = ctx.get("worker_id")
    if worker_id and ctx.get("redis") is not None:
        with contextlib.suppress(Exception):
            await ctx["redis"].delete(f"{WORKER_CAPABILITY_KEY_PREFIX}{worker_id}")
    engine = ctx.get("engine")
    if engine is not None:
        await engine.dispose()
    storage = ctx.get("storage")
    if storage is not None:
        await close_storage(storage)
    log.info("worker.shutdown")


class WorkerSettings:
    functions = [ping, run_stage]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(
        os.environ.get("MTT_REDIS_URL", "redis://localhost:6379/0")
    )
    queue_name = os.environ.get("MTT_QUEUE_NAME", "mtt:queue:fast")
    max_jobs = max(1, int(os.environ.get("MTT_WORKER_MAX_JOBS", "4")))
    job_timeout = max(60, int(os.environ.get("MTT_WORKER_JOB_TIMEOUT_SECONDS", "7500")))
    max_tries = 1  # los reintentos los gestiona el orquestador (§10.2), no arq

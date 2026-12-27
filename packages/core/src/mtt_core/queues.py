"""Nombres, enrutamiento y entrega idempotente de las colas de procesamiento."""

FAST_QUEUE = "mtt:queue:fast"
QUALITY_QUEUE = "mtt:queue:quality"
PUBLISH_QUEUE = "mtt:queue:publish"
GPU_SEPARATION_QUEUE = "mtt:queue:gpu:separation"
GPU_MUSCRIPTOR_QUEUE = "mtt:queue:gpu:muscriptor"
GPU_QUEUES = (GPU_SEPARATION_QUEUE, GPU_MUSCRIPTOR_QUEUE)
QUALITY_PROCESSING_QUEUES = (QUALITY_QUEUE, *GPU_QUEUES)
ALL_QUEUES = (FAST_QUEUE, QUALITY_QUEUE, *GPU_QUEUES, PUBLISH_QUEUE)


def stage_dispatch_id(job_id: str, stage: str, generation: int = 0) -> str:
    """Identidad estable para recuperar un enqueue perdido sin duplicar la misma etapa."""
    return f"mtt-stage:{job_id}:{generation}:{stage}"


def gpu_engine_queue(engine: str | None) -> str:
    if engine is None:
        return QUALITY_QUEUE
    return {
        "separation": GPU_SEPARATION_QUEUE,
        "muscriptor": GPU_MUSCRIPTOR_QUEUE,
    }.get(engine, QUALITY_QUEUE)


def processing_queue(
    profile: str | None,
    execution_target: str | None = None,
    engine: str | None = None,
) -> str:
    if execution_target == "gpu":
        return gpu_engine_queue(engine)
    return QUALITY_QUEUE if profile == "quality" else FAST_QUEUE


def stage_queue(
    profile: str | None,
    stage: str,
    execution_target: str | None = None,
    engine: str | None = None,
) -> str:
    return (
        PUBLISH_QUEUE
        if stage == "publish" and execution_target != "gpu"
        else processing_queue(profile, execution_target=execution_target, engine=engine)
    )

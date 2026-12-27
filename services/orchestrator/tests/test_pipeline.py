"""Pruebas de la máquina de estados: reintentos, fallo, cancelación, duplicados, idempotencia,
reanudación (F1.6–F1.10, F1.24). Usan etapas falsas registradas ad hoc."""

import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import pytest
from mtt_core.config import Settings
from mtt_core.db import Base, create_engine, create_sessionmaker
from mtt_core.jobs import STAGES, InvalidInputError, JobState, RetryableError
from mtt_core.models import ProcessingJob, Project, StageArtifact, User
from mtt_core.storage import LocalStorage
from mtt_orchestrator import pipeline
from mtt_orchestrator.pipeline import (
    WORKDIR_MARKER,
    StageContext,
    StageSpec,
    purge_orphan_workdirs,
    register_stage,
    run_stage,
)
from sqlalchemy import func, select


class RecordingEnqueuer:
    def __init__(self):
        self.calls: list[tuple[str, str, float]] = []

    async def enqueue_stage(
        self,
        job_id,
        stage,
        trace_id,
        defer_seconds=0.0,
        dispatch_generation=None,
    ):
        self.calls.append((job_id, stage, defer_seconds))


def test_gpu_separation_keeps_machine_preparation_progress_after_preprocess():
    job = ProcessingJob(kind="separation", params={"execution_target": "gpu"})
    assert pipeline._job_stage_progress(job, "preprocess") == 15


@pytest.fixture
async def env(tmp_path: Path):
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        storage_backend="local",
        local_storage_dir=str(tmp_path / "storage"),
        work_dir=str(tmp_path / "work"),
        _env_file=None,
    )
    engine = create_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        user = User(email="u@example.com", password_hash="x")
        session.add(user)
        await session.flush()
        project = Project(owner_id=user.id, title="t")
        session.add(project)
        await session.commit()
        project_id = project.id
    saved = dict(pipeline._REGISTRY)
    pipeline._REGISTRY.clear()
    yield {
        "settings": settings,
        "sessionmaker": sessionmaker,
        "storage": LocalStorage(tmp_path / "storage"),
        "project_id": project_id,
        "enqueuer": RecordingEnqueuer(),
    }
    pipeline._REGISTRY.clear()
    pipeline._REGISTRY.update(saved)
    await engine.dispose()


def _register_all(behaviour: dict[str, object] | None = None, calls: dict[str, int] | None = None):
    behaviour = behaviour or {}
    calls = calls if calls is not None else {}

    for name in STAGES:

        async def key_inputs(ctx: StageContext, _n=name) -> dict:
            return {"project": str(ctx.project.id), "stage": _n, "p": ctx.params.get("seed")}

        async def run(ctx: StageContext, _n=name) -> dict:
            calls[_n] = calls.get(_n, 0) + 1
            action = behaviour.get(_n)
            if action == "cancel_check":
                await ctx.check_cancelled()
            if isinstance(action, Exception):
                raise action
            if callable(action):
                return await action(ctx)
            return {"ok": _n}

        register_stage(StageSpec(name, key_inputs, run))
    return calls


async def _new_job(env, **overrides) -> str:
    fields = {
        "project_id": env["project_id"],
        "state": JobState.QUEUED,
        "stage": STAGES[0],
        "params": {"seed": 1},
        "max_retries": 2,
        **overrides,
    }
    async with env["sessionmaker"]() as session:
        job = ProcessingJob(**fields)
        session.add(job)
        await session.commit()
        return str(job.id)


async def _get_job(env, job_id: str) -> ProcessingJob:
    async with env["sessionmaker"]() as session:
        job = await session.get(ProcessingJob, uuid.UUID(job_id))
        assert job is not None
        return job


async def _run(env, job_id: str, stage: str):
    return await run_stage(
        job_id,
        stage,
        sessionmaker=env["sessionmaker"],
        storage=env["storage"],
        settings=env["settings"],
        enqueuer=env["enqueuer"],
        trace_id="trace-1",
    )


async def _drain(env, job_id: str, first: str = STAGES[0]):
    """Ejecuta etapas siguiendo la cola simulada hasta que no haya más encolados."""
    pending = [first]
    while pending:
        stage = pending.pop(0)
        await _run(env, job_id, stage)
        while env["enqueuer"].calls:
            _, next_stage, _ = env["enqueuer"].calls.pop(0)
            pending.append(next_stage)


async def test_happy_path_runs_all_stages_and_completes(env):
    calls = _register_all()
    job_id = await _new_job(env)
    await _drain(env, job_id)
    job = await _get_job(env, job_id)
    assert job.state == JobState.COMPLETED
    assert job.progress == 100
    assert set(job.stage_results) == set(STAGES)
    assert calls == dict.fromkeys(STAGES, 1)
    assert job.trace_id == "trace-1"


async def test_separation_job_stops_after_stems(env):
    calls = _register_all()
    job_id = await _new_job(env, kind="separation")
    await _run(env, job_id, "preprocess")
    preparing = await _get_job(env, job_id)
    assert preparing.progress == 0
    assert env["enqueuer"].calls[-1][1] == "separate"
    env["enqueuer"].calls.clear()
    await _run(env, job_id, "separate")
    job = await _get_job(env, job_id)
    assert job.state == JobState.COMPLETED
    assert job.progress == 100
    assert set(job.stage_results) == {"preprocess", "separate"}
    assert calls == {"preprocess": 1, "separate": 1}


async def test_separation_heartbeat_never_estimates_window_progress():
    class FakeJob:
        stage = "separate"
        detail = "9/36 windows · 27 windows remaining"
        progress = 25

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args):
            return job

        async def commit(self):
            return None

    job = FakeJob()

    heartbeat = asyncio.create_task(
        pipeline._stage_heartbeat(
            FakeSession,
            uuid.uuid4(),
            "separate",
            25,
            100,
            advance_progress=False,
            interval=0.01,
        )
    )
    await asyncio.sleep(0.035)
    heartbeat.cancel()
    await heartbeat

    assert job.progress == 25


async def test_reviewable_after_postprocess(env):
    _register_all()
    job_id = await _new_job(env)
    for stage in STAGES[:-1]:
        await _run(env, job_id, stage)
    job = await _get_job(env, job_id)
    assert job.state == JobState.REVIEWABLE
    assert env["enqueuer"].calls[-1][1] == "publish"


async def test_transient_error_retries_with_backoff_then_succeeds(env):
    attempts = {"n": 0}

    async def flaky(ctx):
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise RetryableError("red caída")
        return {"ok": "separate"}

    _register_all({"separate": flaky})
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    env["enqueuer"].calls.clear()
    await _run(env, job_id, "separate")
    job = await _get_job(env, job_id)
    assert job.state == JobState.RETRYING
    assert job.retries == 1
    assert "transient" in (job.error or "")
    assert env["enqueuer"].calls == [(job_id, "separate", 5.0)]
    env["enqueuer"].calls.clear()
    await _run(env, job_id, "separate")
    job = await _get_job(env, job_id)
    assert job.state == JobState.QUEUED and job.error is None
    assert env["enqueuer"].calls == [(job_id, "analyze", 0.0)]


async def test_retries_exhausted_fails(env):
    _register_all({"preprocess": RetryableError("siempre falla")})
    job_id = await _new_job(env)
    for _ in range(3):
        env["enqueuer"].calls.clear()
        await _run(env, job_id, "preprocess")
    job = await _get_job(env, job_id)
    assert job.state == JobState.FAILED
    assert job.retries == 2
    assert env["enqueuer"].calls == []


async def test_invalid_input_fails_immediately_with_diagnostic(env):
    _register_all({"preprocess": InvalidInputError("audio corrupto")})
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    job = await _get_job(env, job_id)
    assert job.state == JobState.FAILED
    assert job.retries == 0
    assert "invalid_input" in job.error and "audio corrupto" in job.error


async def test_memory_error_halves_segment_and_retries(env):
    _register_all({"separate": MemoryError()})
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    await _run(env, job_id, "separate")
    job = await _get_job(env, job_id)
    assert job.state == JobState.RETRYING
    assert job.params["segment_seconds"] == 60.0


async def test_cancel_requested_mid_stage(env):
    _register_all({"separate": "cancel_check"})
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    async with env["sessionmaker"]() as session:
        job = await session.get(ProcessingJob, uuid.UUID(job_id))
        job.cancel_requested = True
        await session.commit()
    await _run(env, job_id, "separate")
    job = await _get_job(env, job_id)
    assert job.state == JobState.CANCELLED
    assert "separate" not in job.stage_results


def test_purge_orphan_workdirs_preserves_live_and_recent_directories(tmp_path: Path):
    root = tmp_path / "work"
    root.mkdir()
    old_legacy = root / "mtt-preprocess-old"
    recent_legacy = root / "mtt-separate-recent"
    live = root / "mtt-transcribe-live"
    dead = root / "mtt-separate-dead"
    for directory in (old_legacy, recent_legacy, live, dead):
        directory.mkdir()
        (directory / "payload.wav").write_bytes(b"data")
    now = time.time()
    os.utime(old_legacy, (now - 7200, now - 7200))
    (live / WORKDIR_MARKER).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    (dead / WORKDIR_MARKER).write_text(json.dumps({"pid": -1}), encoding="utf-8")

    removed = purge_orphan_workdirs(root, legacy_grace_seconds=3600, now=now)

    assert set(removed) == {old_legacy.name, dead.name}
    assert not old_legacy.exists() and not dead.exists()
    assert recent_legacy.exists() and live.exists()


async def test_duplicate_message_does_not_rerun_stage(env):
    calls = _register_all()
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    env["enqueuer"].calls.clear()
    result = await _run(env, job_id, "preprocess")  # entrega duplicada
    assert result == {"skipped": "already_done"}
    assert calls["preprocess"] == 1
    assert env["enqueuer"].calls == [(job_id, "separate", 0.0)]


async def test_terminal_job_ignores_messages(env):
    calls = _register_all()
    job_id = await _new_job(env, state=JobState.CANCELLED)
    result = await _run(env, job_id, "preprocess")
    assert result == {"skipped": JobState.CANCELLED}
    assert calls == {}


async def test_idempotent_artifact_reused_across_jobs(env):
    calls = _register_all()
    job_a = await _new_job(env)
    await _run(env, job_a, "preprocess")
    job_b = await _new_job(env)  # mismos parámetros → misma clave
    await _run(env, job_b, "preprocess")
    assert calls["preprocess"] == 1
    async with env["sessionmaker"]() as session:
        n = await session.scalar(select(func.count()).select_from(StageArtifact))
    assert n == 1
    b = await _get_job(env, job_b)
    assert b.stage_results["preprocess"] == {"ok": "preprocess"}


async def test_stage_artifact_race_recovery(env):
    """Recuperación de la carrera de idempotencia (bug real con audio compartido, IntegrityError):
    si otro trabajo insertó el mismo artefacto entre el `select` y el `commit`, la etapa adopta
    el ajeno en lugar de fallar por la restricción única. Se simula de forma determinista
    insertando el artefacto ganador desde dentro de `run`, tras la comprobación de existencia."""
    from mtt_core.jobs import stage_key

    winner_output = {"ok": "race-winner"}

    async def racing_run(ctx: StageContext) -> dict:
        key = stage_key(
            "preprocess",
            {"project": str(ctx.project.id), "stage": "preprocess", "p": ctx.params.get("seed")},
        )
        async with env["sessionmaker"]() as other:
            other.add(
                StageArtifact(
                    project_id=ctx.project.id,
                    stage="preprocess",
                    idem_key=key,
                    output=winner_output,
                )
            )
            await other.commit()
        return {"ok": "loser"}

    _register_all({"preprocess": racing_run})
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    job = await _get_job(env, job_id)
    assert job.state != JobState.FAILED
    assert job.stage_results["preprocess"] == winner_output  # adopta el del ganador
    assert env["enqueuer"].calls == [(job_id, "separate", 0.0)]  # sigue avanzando
    async with env["sessionmaker"]() as session:
        n = await session.scalar(select(func.count()).select_from(StageArtifact))
    assert n == 1  # un solo artefacto pese a la carrera


async def test_resume_after_worker_loss_continues_from_last_valid_stage(env):
    """Simula pérdida de worker: el trabajo queda en RUNNING sin resultado de la etapa."""
    calls = _register_all()
    job_id = await _new_job(env)
    await _run(env, job_id, "preprocess")
    await _run(env, job_id, "separate")
    async with env["sessionmaker"]() as session:
        job = await session.get(ProcessingJob, uuid.UUID(job_id))
        job.state = JobState.FAILED
        job.error = "worker perdido"
        await session.commit()
    env["enqueuer"].calls.clear()
    # La API reanudaría desde la primera etapa sin resultado (analyze)
    done = set((await _get_job(env, job_id)).stage_results)
    resume_from = next(s for s in STAGES if s not in done)
    assert resume_from == "analyze"
    async with env["sessionmaker"]() as session:
        job = await session.get(ProcessingJob, uuid.UUID(job_id))
        job.state = JobState.QUEUED
        await session.commit()
    await _drain(env, job_id, first=resume_from)
    job = await _get_job(env, job_id)
    assert job.state == JobState.COMPLETED
    assert calls["preprocess"] == 1 and calls["separate"] == 1 and calls["analyze"] == 1

import json
from types import SimpleNamespace

import pytest
from mtt_orchestrator.database_worker import (
    _job_filter_mode,
    _matches_job_filter,
)
from mtt_orchestrator.worker import (
    CPU_THREADS,
    ArqEnqueuer,
    WorkerSettings,
    _capability_probe_enabled,
    publish_capabilities,
)


class FakeRedis:
    def __init__(self):
        self.values: dict[str, tuple[str, int]] = {}

    async def set(self, key: str, value: str, *, ex: int):
        self.values[key] = (value, ex)


async def test_worker_heartbeat_publishes_authoritative_runtime_probe():
    redis = FakeRedis()
    ctx = {
        "redis": redis,
        "worker_id": "worker-test",
        "queue_name": "mtt:queue:quality",
        "settings": SimpleNamespace(quality_profile_enabled=False),
        "active_job_ids": {"job-active"},
    }

    await publish_capabilities(ctx)

    raw, ttl = redis.values["mtt:worker-capabilities:worker-test"]
    payload = json.loads(raw)
    assert ttl == 45
    assert payload["worker_id"] == "worker-test"
    assert payload["queue_name"] == "mtt:queue:quality"
    assert payload["active_job_ids"] == ["job-active"]
    assert payload["capabilities"]["policy"]["capability_source"] == "worker_runtime_probe"
    assert payload["capabilities"]["profiles"]["quality"]["available"] is False


def test_worker_cpu_defaults_are_bounded_and_explicit():
    assert CPU_THREADS >= 1


def test_capability_probe_can_be_disabled_for_serverless(monkeypatch):
    monkeypatch.setenv("MTT_WORKER_CAPABILITY_PROBE_ENABLED", "false")
    assert _capability_probe_enabled() is False


def test_capability_probe_remains_enabled_by_default(monkeypatch):
    monkeypatch.delenv("MTT_WORKER_CAPABILITY_PROBE_ENABLED", raising=False)
    assert _capability_probe_enabled() is True
    assert WorkerSettings.max_jobs >= 1


async def test_worker_routes_publish_to_dedicated_queue():
    class QueueRedis:
        def __init__(self):
            self.calls = []

        async def enqueue_job(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    redis = QueueRedis()
    enqueuer = ArqEnqueuer(redis, "mtt:queue:quality")
    await enqueuer.enqueue_stage("job", "transcribe", "trace")
    await enqueuer.enqueue_stage("job", "publish", "trace")

    assert redis.calls[0][1]["_queue_name"] == "mtt:queue:quality"
    assert redis.calls[1][1]["_queue_name"] == "mtt:queue:publish"


async def test_gpu_worker_keeps_publish_in_its_current_queue():
    class QueueRedis:
        def __init__(self):
            self.calls = []

        async def enqueue_job(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    redis = QueueRedis()
    enqueuer = ArqEnqueuer(
        redis,
        "mtt:queue:quality",
        route_publish_to_current=True,
    )
    await enqueuer.enqueue_stage("job", "publish", "trace", dispatch_generation=0)

    assert redis.calls[0][1]["_queue_name"] == "mtt:queue:quality"


def test_database_worker_filters_serverless_engines(monkeypatch):
    muscriptor = {"transcription_engine": "muscriptor"}
    separation = {"transcription_engine": "separation"}

    assert _matches_job_filter(muscriptor, "muscriptor") is True
    assert _matches_job_filter(separation, "muscriptor") is False
    assert _matches_job_filter(muscriptor, "non_muscriptor") is False
    assert _matches_job_filter(separation, "non_muscriptor") is True
    assert _matches_job_filter(separation, "separation") is True

    monkeypatch.setenv("MTT_DATABASE_WORKER_JOB_FILTER", "muscriptor")
    assert _job_filter_mode() == "muscriptor"


def test_database_worker_rejects_unknown_filter(monkeypatch):
    monkeypatch.setenv("MTT_DATABASE_WORKER_JOB_FILTER", "unknown")
    with pytest.raises(RuntimeError, match="MTT_DATABASE_WORKER_JOB_FILTER"):
        _job_filter_mode()

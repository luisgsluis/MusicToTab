from types import SimpleNamespace

import pytest
from api.compute_control import request_compute
from api.config import Settings
from api.queue import DatabaseQueuePool, ensure_arq_pool, purge_queued_stage_messages


@pytest.mark.asyncio
async def test_database_queue_uses_persistent_job_state_without_redis():
    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=Settings(queue_backend="database", _env_file=None),
        )
    )

    pool = await ensure_arq_pool(app)

    assert isinstance(pool, DatabaseQueuePool)
    queued = await pool.enqueue_job("run_stage", "job-1", "preprocess", _job_id="stable")
    assert queued.job_id == "stable"
    assert await pool.zcard("mtt:queue:quality") == 0
    assert await pool.ping() is True
    assert await purge_queued_stage_messages(pool, "job-1") == 0


@pytest.mark.asyncio
async def test_serverless_compute_uses_persisted_demand_without_webhook():
    settings = Settings(compute_control_backend="serverless", _env_file=None)

    accepted = await request_compute(
        settings,
        [SimpleNamespace(id="job-1")],
        reason="job_submitted",
    )

    assert accepted is True

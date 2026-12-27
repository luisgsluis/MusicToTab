from collections.abc import AsyncIterator
from pathlib import Path
from time import time
from types import SimpleNamespace

import pytest
from api.config import Settings
from api.db import Base
from api.main import create_app
from api.queue import get_arq_pool
from arq.constants import job_key_prefix
from arq.jobs import serialize_job
from httpx import ASGITransport, AsyncClient
from mtt_core.storage import LocalStorage
from sqlalchemy import event


class FakeArqPool:
    """Sustituye a Redis/arq en tests: registra los encolados."""

    def __init__(self):
        self.jobs: list[tuple[tuple, dict]] = []
        self.values: dict[str, str | bytes] = {}
        self.queue_members: dict[str, set[str]] = {}

    async def enqueue_job(self, *args, **kwargs):
        job_id = kwargs.get("_job_id") or f"arq-{len(self.jobs) + 1}"
        if f"{job_key_prefix}{job_id}" in self.values:
            return None
        self.jobs.append((args, kwargs))
        queue_name = kwargs.get("_queue_name", "arq:queue")
        function_kwargs = {key: value for key, value in kwargs.items() if not key.startswith("_")}
        self.values[f"{job_key_prefix}{job_id}"] = serialize_job(
            args[0], tuple(args[1:]), function_kwargs, None, int(time() * 1000)
        )
        self.queue_members.setdefault(queue_name, set()).add(job_id)
        return SimpleNamespace(job_id=job_id)

    async def set(self, key: str, value: str, **_kwargs):
        self.values[key] = value

    async def get(self, key: str):
        return self.values.get(key)

    async def delete(self, *keys: str):
        removed = 0
        for key in keys:
            removed += self.values.pop(key, None) is not None
        return removed

    async def scan_iter(self, match: str) -> AsyncIterator[str]:
        prefix = match.removesuffix("*")
        for key in list(self.values):
            if key.startswith(prefix):
                yield key

    async def zrem(self, key: str, *members: str) -> int:
        values = self.queue_members.setdefault(key, set())
        removed = 0
        for member in members:
            if member in values:
                values.remove(member)
                removed += 1
        return removed

    async def zcard(self, key: str) -> int:
        return len(self.queue_members.get(key, set()))


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:1/0",  # puerto inválido a propósito: sin Redis en tests
        jwt_secret="test-secret-of-at-least-32-bytes-length",
        storage_backend="local",
        local_storage_dir=str(tmp_path / "storage"),
        work_dir=str(tmp_path / "work"),
        _env_file=None,
    )


@pytest.fixture
def fake_pool() -> FakeArqPool:
    return FakeArqPool()


@pytest.fixture
def storage(test_settings: Settings) -> LocalStorage:
    return LocalStorage(Path(test_settings.local_storage_dir))


@pytest.fixture
async def client(
    test_settings: Settings, fake_pool: FakeArqPool, storage: LocalStorage
) -> AsyncIterator[AsyncClient]:
    app = create_app(test_settings, storage=storage)
    app.dependency_overrides[get_arq_pool] = lambda: fake_pool

    @event.listens_for(app.state.engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    await app.state.engine.dispose()


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    creds = {"email": "dev@example.com", "password": "devpassword"}
    await client.post("/v1/auth/register", json=creds)
    response = await client.post("/v1/auth/login", json=creds)
    assert response.status_code == 200
    csrf = client.cookies.get("mtt_csrf")
    assert csrf
    return {"X-CSRF-Token": csrf}

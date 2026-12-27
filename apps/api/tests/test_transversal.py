"""Transversal: métricas (T8), consentimiento de entrenamiento (T6), retención (T5)."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from mtt_core.config import Settings
from mtt_core.db import create_sessionmaker
from mtt_core.models import AudioAsset, Export, ProductEvent
from mtt_core.retention import apply_retention
from mtt_core.storage import LocalStorage
from sqlalchemy import select


async def test_metrics_endpoint(client: AsyncClient, auth_headers):
    # crea un proyecto para tener algo que contar
    await client.post(
        "/v1/projects",
        json={"title": "M", "rights_confirmed": True, "project_type": "transcription"},
        headers=auth_headers,
    )
    r = await client.get("/metrics")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]
    body = r.text
    assert "mtt_jobs{state=" in body
    assert "mtt_projects_total" in body
    assert "mtt_audio_minutes_total" in body
    assert "mtt_storage_bytes" in body
    assert 'mtt_queue_depth{queue="mtt:queue:fast"} 0.0' in body


async def test_training_consent_defaults_false(client: AsyncClient, auth_headers):
    r = await client.post(
        "/v1/projects",
        json={
            "title": "Sin consentimiento",
            "rights_confirmed": True,
            "project_type": "transcription",
        },
        headers=auth_headers,
    )
    assert r.json()["settings"]["training_consent"] is False
    r = await client.post(
        "/v1/projects",
        json={
            "title": "Con consentimiento",
            "rights_confirmed": True,
            "training_consent": True,
            "project_type": "transcription",
        },
        headers=auth_headers,
    )
    assert r.json()["settings"]["training_consent"] is True


async def test_product_telemetry_requires_consent_and_stores_no_project_id(
    client: AsyncClient, auth_headers
):
    disabled = await client.post(
        "/v1/projects",
        json={"title": "Privado", "rights_confirmed": True, "project_type": "transcription"},
        headers=auth_headers,
    )
    disabled_id = disabled.json()["id"]
    refused = await client.post(
        f"/v1/projects/{disabled_id}/product-events",
        json={"name": "editor_opened"},
        headers=auth_headers,
    )
    assert refused.status_code == 403

    enabled = await client.post(
        "/v1/projects",
        json={
            "title": "Métricas",
            "rights_confirmed": True,
            "analytics_consent": True,
            "project_type": "transcription",
        },
        headers=auth_headers,
    )
    enabled_id = enabled.json()["id"]
    accepted = await client.post(
        f"/v1/projects/{enabled_id}/product-events",
        json={"name": "editor_opened", "value": 1},
        headers=auth_headers,
    )
    assert accepted.status_code == 202

    assert not hasattr(ProductEvent, "project_id")
    metric = await client.get("/metrics")
    assert (
        'mtt_product_events_total{event="editor_opened",instrument="unknown",profile="unknown"}'
        in metric.text
    )


async def test_retention_deletes_old_derivatives(tmp_path):
    from mtt_core.db import Base, create_engine

    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        storage_backend="local",
        local_storage_dir=str(tmp_path / "s"),
        retention_derived_days=30,
        _env_file=None,
    )
    engine = create_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sm = create_sessionmaker(engine)
    storage = LocalStorage(tmp_path / "s")

    from mtt_core.models import Project, User

    old = datetime.now(UTC) - timedelta(days=40)
    async with sm() as s:
        user = User(email="r@example.com", password_hash="x")
        s.add(user)
        await s.flush()
        project = Project(owner_id=user.id, title="R")
        s.add(project)
        await s.flush()
        pid = project.id
        # un stem viejo (caduca) y un original viejo (se conserva)
        old_stem = AudioAsset(
            project_id=pid,
            kind="stem",
            uri="stems/old.wav",
            status="ready",
            stem_name="bass",
            created_at=old,
        )
        recent_stem = AudioAsset(
            project_id=pid, kind="stem", uri="stems/new.wav", status="ready", stem_name="drums"
        )
        original = AudioAsset(
            project_id=pid, kind="original", uri="orig.wav", status="ready", created_at=old
        )
        old_export = Export(project_id=pid, format="midi", uri="exp/old.mid", created_at=old)
        s.add_all([old_stem, recent_stem, original, old_export])
        await s.commit()
    await storage.put_bytes("stems/old.wav", b"x")

    removed = await apply_retention(sm, storage, settings)
    assert removed["assets"] == 1 and removed["exports"] == 1
    async with sm() as s:
        kinds = {a.kind for a in (await s.scalars(select(AudioAsset))).all()}
        assert kinds == {"stem", "original"}  # queda el stem reciente y el original
        remaining_stems = (
            await s.scalars(select(AudioAsset).where(AudioAsset.kind == "stem"))
        ).all()
        assert {a.stem_name for a in remaining_stems} == {"drums"}
        assert (await s.scalars(select(Export))).all() == []
    assert await storage.head("stems/old.wav") is None
    await engine.dispose()

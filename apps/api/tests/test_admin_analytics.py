from datetime import UTC, datetime, timedelta

from api.db import create_sessionmaker
from httpx import AsyncClient
from mtt_core.models import AudioAsset, LoginEvent, ProcessingJob, Project, User
from sqlalchemy import func, select


async def test_admin_analytics_tracks_logins_and_real_music_jobs(
    client: AsyncClient, test_settings, monkeypatch
):
    test_settings.google_client_id = "web-client.apps.googleusercontent.com"

    async def fake_verify(credential: str, _client_id: str):
        if credential.startswith("b"):
            return {
                "sub": "google-other",
                "email": "other@example.com",
                "email_verified": True,
                "name": "Other",
            }
        return {
            "sub": "google-admin",
            "email": "jgarciasanluis@gmail.com",
            "email_verified": True,
            "name": "Admin",
        }

    monkeypatch.setattr("api.routers.auth.verify_google_credential", fake_verify)
    login = await client.post("/v1/auth/google", json={"credential": "a" * 120})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["is_admin"] is True

    app = client._transport.app  # type: ignore[attr-defined]
    sessionmaker = create_sessionmaker(app.state.engine)
    now = datetime.now(UTC)
    async with sessionmaker() as session:
        admin = await session.scalar(
            select(User).where(User.email == "jgarciasanluis@gmail.com")
        )
        assert admin is not None
        project = Project(owner_id=admin.id, title="Analytics song")
        session.add(project)
        await session.flush()
        session.add(
            AudioAsset(
                project_id=project.id,
                kind="original",
                uri="projects/admin/original.mp3",
                status="ready",
                duration_seconds=300,
            )
        )
        session.add_all(
            [
                ProcessingJob(
                    project_id=project.id,
                    kind="separation",
                    state="completed",
                    trace_id="real-separation",
                    created_at=now - timedelta(minutes=12),
                    updated_at=now - timedelta(minutes=10),
                ),
                ProcessingJob(
                    project_id=project.id,
                    kind="transcription",
                    state="failed",
                    trace_id="real-transcription",
                    created_at=now - timedelta(minutes=8),
                    updated_at=now - timedelta(minutes=5),
                ),
                ProcessingJob(
                    project_id=project.id,
                    kind="guitar_separation",
                    state="running",
                    trace_id="real-guitar-split",
                    created_at=now - timedelta(minutes=2),
                    updated_at=now - timedelta(minutes=1),
                ),
                # Las ejecuciones heredadas al copiar una demo no son actividad real del usuario.
                ProcessingJob(
                    project_id=project.id,
                    kind="separation",
                    state="completed",
                    trace_id=None,
                    created_at=now - timedelta(minutes=1),
                    updated_at=now,
                ),
            ]
        )
        await session.commit()

    response = await client.get("/v1/admin/analytics?days=7")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == {
        "registered_users": 1,
        "active_users": 1,
        "logins": 1,
        "separations": 2,
        "transcriptions": 1,
        "completed": 1,
        "failed": 1,
        "success_rate": 50.0,
        "average_duration_seconds": 120.0,
        "audio_minutes": 15.0,
    }
    assert len(body["recent_operations"]) == 3
    assert sum(point["logins"] for point in body["timeline"]) == 1
    assert sum(point["separations"] for point in body["timeline"]) == 2
    assert sum(point["transcriptions"] for point in body["timeline"]) == 1

    async with sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(LoginEvent)) == 1

    other_login = await client.post("/v1/auth/google", json={"credential": "b" * 120})
    assert other_login.status_code == 200
    assert other_login.json()["user"]["is_admin"] is False
    assert (await client.get("/v1/admin/analytics?days=7")).status_code == 403


async def test_admin_analytics_requires_authentication(client: AsyncClient):
    response = await client.get("/v1/admin/analytics")
    assert response.status_code == 401

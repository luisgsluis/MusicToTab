import uuid

from api.db import create_sessionmaker
from api.security import decode_access_token
from httpx import AsyncClient
from mtt_core.models import AudioAsset, MusicalEventRow, Project, ScoreVersion, Track, User
from sqlalchemy import func, select

CREDENTIALS = {"email": "dev@example.com", "password": "devpassword"}


async def test_register_login_me_flow(client: AsyncClient, test_settings):
    # Registro
    response = await client.post("/v1/auth/register", json=CREDENTIALS)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "dev@example.com"
    assert body["id"]

    # Email duplicado
    response = await client.post("/v1/auth/register", json=CREDENTIALS)
    assert response.status_code == 409

    # Login correcto
    response = await client.post("/v1/auth/login", json=CREDENTIALS)
    assert response.status_code == 200
    assert response.json()["authenticated"] is True
    assert response.json()["user"]["email"] == "dev@example.com"
    assert "mtt_session=" in response.headers["set-cookie"]
    assert "httponly" in response.headers["set-cookie"].lower()
    assert all(
        "Max-Age=86400" in cookie
        for cookie in response.headers.get_list("set-cookie")
        if cookie.startswith(("mtt_session=", "mtt_csrf="))
    )
    claims = decode_access_token(client.cookies["mtt_session"], test_settings.jwt_secret)
    assert claims["exp"] - claims["iat"] == 24 * 60 * 60
    assert client.cookies.get("mtt_csrf")

    csrf = await client.get("/v1/auth/csrf")
    assert csrf.status_code == 200
    assert csrf.json()["token"] == client.cookies.get("mtt_csrf")

    # Login incorrecto
    response = await client.post(
        "/v1/auth/login", json={"email": "dev@example.com", "password": "wrong-password"}
    )
    assert response.status_code == 401

    # /me usa la cookie HttpOnly
    response = await client.get("/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == "dev@example.com"

    # Las mutaciones con cookie requieren double-submit CSRF.
    response = await client.post("/v1/auth/logout")
    assert response.status_code == 403
    response = await client.post(
        "/v1/auth/logout", headers={"X-CSRF-Token": client.cookies["mtt_csrf"]}
    )
    assert response.status_code == 204
    assert (await client.get("/v1/auth/me")).status_code == 401


async def test_me_requires_token(client: AsyncClient):
    response = await client.get("/v1/auth/me")
    assert response.status_code == 401

    response = await client.get("/v1/auth/me", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401


async def test_register_validates_password_length(client: AsyncClient):
    response = await client.post(
        "/v1/auth/register", json={"email": "short@example.com", "password": "short"}
    )
    assert response.status_code == 422


async def test_local_test_mode_bypasses_session_and_csrf(client: AsyncClient, test_settings):
    test_settings.auth_disabled = True

    response = await client.get("/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == "dev@example.com"

    response = await client.post(
        "/v1/projects",
        json={"title": "Sin login", "rights_confirmed": True, "project_type": "transcription"},
    )
    assert response.status_code == 201


async def test_google_login_provisions_private_demo_once(
    client: AsyncClient, test_settings, monkeypatch
):
    test_settings.google_client_id = "web-client.apps.googleusercontent.com"
    app = client._transport.app  # type: ignore[attr-defined]
    sessionmaker = create_sessionmaker(app.state.engine)
    async with sessionmaker() as session:
        owner = await session.scalar(select(User))
        if owner is None:
            owner = User(email="template@example.com", password_hash="!template")
            session.add(owner)
            await session.flush()
        template = Project(
            owner_id=owner.id,
            title="Demo song",
            settings={"fixed_audio_asset_id": "pending"},
            is_demo_template=True,
        )
        session.add(template)
        await session.flush()
        original = AudioAsset(
            project_id=template.id,
            kind="original",
            uri=f"projects/{template.id}/assets/original.mp3",
            status="ready",
            original_filename="demo.mp3",
            mime="audio/mpeg",
        )
        session.add(original)
        await session.flush()
        template.settings = {"fixed_audio_asset_id": str(original.id)}
        track = Track(project_id=template.id, instrument="piano", source_instrument="piano")
        session.add(track)
        await session.flush()
        version = ScoreVersion(track_id=track.id, revision=1)
        session.add(version)
        await session.flush()
        session.add(
            MusicalEventRow(
                score_version_id=version.id,
                track_id=track.id,
                type="note",
                time_seconds=0.0,
                duration_seconds=1.0,
                pitch_midi=60,
                velocity=90,
            )
        )
        await session.commit()
        template_id = str(template.id)

    async def fake_verify(_credential: str, _client_id: str):
        if _credential.startswith("y"):
            return {
                "sub": "google-user-2",
                "email": "bob@example.com",
                "email_verified": True,
                "name": "Bob",
            }
        return {
            "sub": "google-user-1",
            "email": "alice@example.com",
            "email_verified": True,
            "name": "Alice",
            "picture": "https://example.test/alice.png",
        }

    monkeypatch.setattr("api.routers.auth.verify_google_credential", fake_verify)
    credential = "x" * 120
    response = await client.post("/v1/auth/google", json={"credential": credential})
    assert response.status_code == 200, response.text
    assert response.json()["user"]["display_name"] == "Alice"
    assert client.cookies.get("mtt_session")
    assert client.cookies.get("mtt_csrf")

    projects = (await client.get("/v1/projects")).json()
    assert len(projects) == 1
    assert projects[0]["title"] == "Demo song"
    assert projects[0]["is_demo"] is True
    assert projects[0]["id"] != template_id
    clone_id = uuid.UUID(projects[0]["id"])

    async with sessionmaker() as session:
        clone = await session.get(Project, clone_id)
        assert clone is not None and str(clone.demo_source_project_id) == template_id
        cloned_asset = await session.scalar(
            select(AudioAsset).where(AudioAsset.project_id == clone_id)
        )
        assert cloned_asset is not None
        assert cloned_asset.uri.endswith("/assets/original.mp3")
        assert cloned_asset.meta["shared_demo_asset"] is True
        assert clone.settings["fixed_audio_asset_id"] == str(cloned_asset.id)
        assert await session.scalar(
            select(func.count()).select_from(MusicalEventRow).join(
                Track, MusicalEventRow.track_id == Track.id
            ).where(Track.project_id == clone_id)
        ) == 1

    # El aprovisionamiento es idempotente incluso si el usuario vuelve a autenticarse.
    response = await client.post("/v1/auth/google", json={"credential": credential})
    assert response.status_code == 200
    assert len((await client.get("/v1/projects")).json()) == 1

    # Un segundo usuario recibe su propia copia y no puede abrir la del primero.
    response = await client.post("/v1/auth/google", json={"credential": "y" * 120})
    assert response.status_code == 200
    bob_projects = (await client.get("/v1/projects")).json()
    assert len(bob_projects) == 1
    assert bob_projects[0]["id"] != str(clone_id)
    assert (await client.get(f"/v1/projects/{clone_id}")).status_code == 404
    async with sessionmaker() as session:
        assert await session.scalar(
            select(func.count())
            .select_from(Project)
            .where(Project.demo_source_project_id == uuid.UUID(template_id))
        ) == 2


async def test_google_login_rejects_unverified_email(client, test_settings, monkeypatch):
    test_settings.google_client_id = "web-client.apps.googleusercontent.com"

    async def fake_verify(_credential: str, _client_id: str):
        return {"sub": "google-user-2", "email": "mallory@example.com", "email_verified": False}

    monkeypatch.setattr("api.routers.auth.verify_google_credential", fake_verify)
    response = await client.post("/v1/auth/google", json={"credential": "x" * 120})
    assert response.status_code == 401

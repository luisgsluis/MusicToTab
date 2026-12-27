"""Gestión (borrar/modificar) de proyectos, trabajos, stems y pistas."""

import io

import numpy as np
import soundfile as sf
from api.security import create_access_token
from httpx import AsyncClient
from mtt_core.db import create_sessionmaker
from mtt_core.models import (
    AudioAsset,
    Export,
    MusicalEventRow,
    ProcessingJob,
    ScoreVersion,
    Track,
)
from sqlalchemy import func, select


def _wav() -> bytes:
    t = np.arange(8000) / 8000
    buf = io.BytesIO()
    sf.write(buf, (0.4 * np.sin(2 * np.pi * 110 * t)).astype(np.float32), 8000, format="WAV")
    return buf.getvalue()


async def _project(client, headers) -> str:
    r = await client.post(
        "/v1/projects",
        json={"title": "Gestión", "rights_confirmed": True, "project_type": "transcription"},
        headers=headers,
    )
    return r.json()["id"]


async def _ready_asset(client, headers, pid, storage, kind="original", stem=None) -> str:
    r = await client.post(
        f"/v1/projects/{pid}/uploads",
        json={"filename": "s.wav", "content_type": "audio/wav", "size_bytes": 1000},
        headers=headers,
    )
    body = r.json()
    await storage.put_bytes(body["upload_url"].removeprefix("local://"), _wav(), "audio/wav")
    await client.post(f"/v1/projects/{pid}/uploads/{body['asset_id']}/complete", headers=headers)
    return body["asset_id"]


# ---------- Proyectos ----------


async def test_rename_project(client: AsyncClient, auth_headers):
    pid = await _project(client, auth_headers)
    r = await client.patch(
        f"/v1/projects/{pid}", json={"title": "Nuevo nombre"}, headers=auth_headers
    )
    assert r.status_code == 200 and r.json()["title"] == "Nuevo nombre"
    # persiste la declaración de derechos
    assert r.json()["settings"]["rights_confirmed"] is True
    got = await client.get(f"/v1/projects/{pid}", headers=auth_headers)
    assert got.json()["title"] == "Nuevo nombre"


async def test_rename_project_requires_ownership(client: AsyncClient, auth_headers, test_settings):
    pid = await _project(client, auth_headers)
    other = {"email": "b@example.com", "password": "otherpassword"}
    registered = await client.post("/v1/auth/register", json=other)
    tok = create_access_token(
        registered.json()["id"], test_settings.jwt_secret, test_settings.jwt_expire_minutes
    )
    r = await client.patch(
        f"/v1/projects/{pid}", json={"title": "x"}, headers={"Authorization": f"Bearer {tok}"}
    )
    assert r.status_code == 404


# ---------- Stems / assets ----------


async def test_delete_stem_asset(client: AsyncClient, auth_headers, storage):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    async with sm() as s:
        stem = AudioAsset(
            project_id=__import__("uuid").UUID(pid),
            kind="stem",
            uri=f"projects/{pid}/stems/bass.wav",
            status="ready",
            stem_name="bass",
            mime="audio/wav",
        )
        s.add(stem)
        await s.commit()
        stem_id = str(stem.id)
    await storage.put_bytes(f"projects/{pid}/stems/bass.wav", b"RIFFdata")
    r = await client.delete(f"/v1/projects/{pid}/assets/{stem_id}", headers=auth_headers)
    assert r.status_code == 204
    got = await client.get(f"/v1/projects/{pid}/assets/{stem_id}", headers=auth_headers)
    assert got.status_code == 404
    assert await storage.head(f"projects/{pid}/stems/bass.wav") is None


async def test_cannot_delete_original_with_derivatives(client: AsyncClient, auth_headers, storage):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    async with sm() as s:
        original = AudioAsset(
            project_id=__import__("uuid").UUID(pid),
            kind="original",
            uri="o",
            status="ready",
            mime="audio/wav",
        )
        s.add(original)
        await s.flush()
        s.add(
            AudioAsset(
                project_id=__import__("uuid").UUID(pid),
                kind="stem",
                uri="st",
                status="ready",
                parent_asset_id=original.id,
                stem_name="bass",
            )
        )
        await s.commit()
        oid = str(original.id)
    r = await client.delete(f"/v1/projects/{pid}/assets/{oid}", headers=auth_headers)
    assert r.status_code == 409


async def test_cannot_delete_original_without_derivatives(
    client: AsyncClient, auth_headers, storage
):
    pid = await _project(client, auth_headers)
    original_id = await _ready_asset(client, auth_headers, pid, storage)

    r = await client.delete(f"/v1/projects/{pid}/assets/{original_id}", headers=auth_headers)

    assert r.status_code == 409
    assert "is fixed" in r.json()["detail"]


# ---------- Trabajos ----------


async def test_delete_terminal_job_keeps_versions(client: AsyncClient, auth_headers, storage):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        job = ProcessingJob(project_id=uuid.UUID(pid), state="completed", progress=100)
        track = Track(project_id=uuid.UUID(pid), instrument="bass")
        s.add_all([job, track])
        await s.flush()
        version = ScoreVersion(track_id=track.id, revision=1, job_id=job.id)
        s.add(version)
        await s.commit()
        job_id, version_id = str(job.id), str(version.id)

    r = await client.delete(f"/v1/jobs/{job_id}", headers=auth_headers)
    assert r.status_code == 204
    assert (await client.get(f"/v1/jobs/{job_id}", headers=auth_headers)).status_code == 404
    # la versión se conserva; solo se desliga del trabajo
    async with sm() as s:
        v = await s.get(ScoreVersion, uuid.UUID(version_id))
        assert v is not None and v.job_id is None


async def test_cannot_delete_running_job(client: AsyncClient, auth_headers):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        job = ProcessingJob(project_id=uuid.UUID(pid), state="running", stage="separate")
        s.add(job)
        await s.commit()
        job_id = str(job.id)
    r = await client.delete(f"/v1/jobs/{job_id}", headers=auth_headers)
    assert r.status_code == 409


# ---------- Pistas ----------


async def test_update_track_tuning(client: AsyncClient, auth_headers):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        track = Track(project_id=uuid.UUID(pid), instrument="bass", tuning=["E1", "A1", "D2", "G2"])
        s.add(track)
        await s.commit()
        tid = str(track.id)
    r = await client.patch(
        f"/v1/tracks/{tid}", json={"tuning": ["B0", "E1", "A1", "D2", "G2"]}, headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json()["tuning"] == ["B0", "E1", "A1", "D2", "G2"]


async def test_rename_and_reassign_track_preserves_detected_identity(
    client: AsyncClient, auth_headers
):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        track = Track(
            project_id=uuid.UUID(pid),
            source_instrument="acoustic_piano",
            instrument="acoustic_piano",
        )
        s.add(track)
        await s.commit()
        tid = str(track.id)

    response = await client.patch(
        f"/v1/tracks/{tid}",
        json={"display_name": "Woodwind lead", "instrument": "oboe"},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["display_name"] == "Woodwind lead"
    assert response.json()["instrument"] == "oboe"
    assert response.json()["source_instrument"] == "acoustic_piano"

    listed = await client.get(f"/v1/projects/{pid}/tracks", headers=auth_headers)
    assert listed.status_code == 200
    assert listed.json()[0]["display_name"] == "Woodwind lead"
    assert listed.json()[0]["instrument"] == "oboe"


async def test_delete_track_cascades(client: AsyncClient, auth_headers, storage):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        track = Track(project_id=uuid.UUID(pid), instrument="bass")
        s.add(track)
        await s.flush()
        v1 = ScoreVersion(track_id=track.id, revision=1)
        s.add(v1)
        await s.flush()
        v2 = ScoreVersion(track_id=track.id, revision=2, parent_id=v1.id)
        s.add(v2)
        await s.flush()
        s.add_all(
            [
                MusicalEventRow(
                    score_version_id=v1.id,
                    track_id=track.id,
                    key="e1",
                    type="note",
                    time_seconds=0.0,
                    pitch_midi=40,
                ),
                MusicalEventRow(
                    score_version_id=v2.id,
                    track_id=track.id,
                    key="e1",
                    type="note",
                    time_seconds=0.0,
                    pitch_midi=43,
                ),
                Export(
                    project_id=uuid.UUID(pid),
                    score_version_id=v1.id,
                    format="midi",
                    uri=f"projects/{pid}/exports/x.mid",
                ),
            ]
        )
        await s.commit()
        tid = str(track.id)
    await storage.put_bytes(f"projects/{pid}/exports/x.mid", b"MThd")

    r = await client.delete(f"/v1/tracks/{tid}", headers=auth_headers)
    assert r.status_code == 204
    async with sm() as s:
        assert await s.get(Track, uuid.UUID(tid)) is None
        n_versions = await s.scalar(
            select(func.count())
            .select_from(ScoreVersion)
            .where(ScoreVersion.track_id == uuid.UUID(tid))
        )
        n_events = await s.scalar(
            select(func.count())
            .select_from(MusicalEventRow)
            .where(MusicalEventRow.track_id == uuid.UUID(tid))
        )
        n_exports = await s.scalar(select(func.count()).select_from(Export))
        assert n_versions == 0 and n_events == 0 and n_exports == 0
    assert await storage.head(f"projects/{pid}/exports/x.mid") is None


async def test_delete_track_requires_ownership(client: AsyncClient, auth_headers, test_settings):
    pid = await _project(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    sm = create_sessionmaker(app.state.engine)
    import uuid

    async with sm() as s:
        track = Track(project_id=uuid.UUID(pid), instrument="bass")
        s.add(track)
        await s.commit()
        tid = str(track.id)
    other = {"email": "c@example.com", "password": "otherpassword"}
    registered = await client.post("/v1/auth/register", json=other)
    tok = create_access_token(
        registered.json()["id"], test_settings.jwt_secret, test_settings.jwt_expire_minutes
    )
    r = await client.delete(f"/v1/tracks/{tid}", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 404

import io

import mtt_orchestrator.muscriptor_auth_proxy as proxy
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from mtt_orchestrator.muscriptor_auth_proxy import _serialize_piano_result


def test_piano_result_is_json_safe_and_discards_padded_tail_events():
    payload = _serialize_piano_result(
        {
            "est_note_events": [
                {
                    "onset_time": 0.95,
                    "offset_time": 1.20,
                    "midi_note": 60,
                    "velocity": 84,
                },
                {
                    "onset_time": 1.10,
                    "offset_time": 1.30,
                    "midi_note": 64,
                    "velocity": 70,
                },
            ],
            "est_pedal_events": [
                {"onset_time": 0.25, "offset_time": 1.20},
                {"onset_time": 1.10, "offset_time": 1.30},
            ],
        },
        duration=1.0,
    )

    assert payload["notes"] == [
        {
            "onset": pytest.approx(0.95),
            "offset": pytest.approx(1.0),
            "pitch_midi": 60,
            "velocity": 84,
        }
    ]
    assert payload["pedal_events"] == [
        {"onset": pytest.approx(0.25), "offset": pytest.approx(1.0)}
    ]
    assert payload["diagnostics"]["pedal_modeled"] is True
    assert payload["diagnostics"]["note_count"] == 1


def test_piano_endpoint_accepts_the_remote_json_contract(monkeypatch):
    audio = io.BytesIO()
    sf.write(audio, np.zeros(800, dtype=np.float32), 8_000, format="WAV")
    monkeypatch.delenv("MTT_REMOTE_GPU_TOKEN", raising=False)

    async def fake_download(_url, destination):
        destination.write_bytes(audio.getvalue())

    monkeypatch.setattr(proxy, "download_remote_source", fake_download)
    monkeypatch.setattr(proxy, "_load_piano_model", lambda: object())
    monkeypatch.setattr(
        proxy,
        "_run_piano_inference",
        lambda _model, _path: {
            "notes": [],
            "pedal_events": [],
            "diagnostics": {"pedal_modeled": True},
        },
    )

    with TestClient(proxy.app) as client:
        response = client.post(
            "/transcribe/piano",
            json={
                "source_url": "https://example.blob.core.windows.net/container/piano.wav?sas"
            },
        )

    assert response.status_code == 200, response.text
    assert response.json()["diagnostics"]["pedal_modeled"] is True

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mtt_orchestrator import gpu_inference_server
from mtt_orchestrator.remote_separation_client import remote_separation_metadata
from mtt_orchestrator.remote_source import RemoteSourceError, validate_remote_source_url


def test_remote_metadata_is_available_without_local_weights():
    six = remote_separation_metadata()
    guitars = remote_separation_metadata("lead_rhythm_guitar")

    assert six["device"] == "cuda"
    assert set(six["stem_names"]) == {"vocals", "piano", "bass", "drums", "guitar", "other"}
    assert set(guitars["stem_names"]) == {"lead_guitar", "rhythm_guitar"}


def test_remote_source_accepts_only_signed_azure_https_hosts():
    validate_remote_source_url(
        "https://music.blob.core.windows.net/mtt/audio.wav?sv=test&sig=redacted"
    )
    with pytest.raises(RemoteSourceError):
        validate_remote_source_url("http://music.blob.core.windows.net/mtt/audio.wav")
    with pytest.raises(RemoteSourceError):
        validate_remote_source_url("https://example.com/audio.wav")


def test_gpu_stream_requires_token_and_contains_progress_and_archive(monkeypatch, tmp_path):
    monkeypatch.setenv("MTT_REMOTE_GPU_TOKEN", "x" * 32)

    def fake_run(input_path: Path, workdir: Path, variant, options, progress):
        assert input_path.read_bytes() == b"RIFF-test"
        assert variant == "six_stem"
        assert options == {"overlap": 0.25}
        progress(1, 2, 0.5)
        stem = workdir / "stem_vocals.wav"
        stem.write_bytes(b"RIFF-result")
        return {"vocals": stem}, {
            "model": "test",
            "model_version": "1",
            "device": "cuda",
            "sr": 44100,
            "channels": {"vocals": 2},
            "metrics": {"vocals": {}},
            "derivations": {"vocals": "model_output"},
            "quality_checks": {},
            "parameters": options,
            "weights_sha256": "a" * 64,
            "requested_profile": "quality",
            "effective_profile": "quality",
            "downgrade_reason": None,
        }

    monkeypatch.setattr(gpu_inference_server, "_run_model", fake_run)
    client = TestClient(gpu_inference_server.app)
    headers = {
        "Authorization": f"Bearer {'x' * 32}",
        "X-Client-Id": "test-job",
        "X-MTT-Variant": "six_stem",
        "X-MTT-Options": json.dumps({"overlap": 0.25}),
        "Content-Type": "audio/wav",
    }
    denied = client.post(
        "/v1/separate",
        content=b"RIFF-test",
        headers={**headers, "Authorization": "Bearer wrong"},
    )
    assert denied.status_code == 401

    response = client.post("/v1/separate", content=b"RIFF-test", headers=headers)
    assert response.status_code == 200
    progress, marker, archive = response.content.split(b"\n", 2)
    assert json.loads(progress)["type"] == "progress"
    assert json.loads(marker)["type"] == "archive"
    assert archive.startswith(b"\x1f\x8b")

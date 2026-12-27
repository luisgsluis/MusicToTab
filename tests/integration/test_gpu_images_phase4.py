from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "services" / "orchestrator"


def _source(name: str) -> str:
    return (ORCHESTRATOR / name).read_text(encoding="utf-8")


def test_separation_image_contains_torch_but_not_onnx() -> None:
    source = _source("Dockerfile.separation-gpu")

    assert "--group separation-gpu" in source
    assert "torch==${PYTORCH_VERSION}" in source
    assert "--engine separation" in source
    assert "onnxruntime-gpu" not in source
    assert source.index("preload_quality_models.py") < source.index("COPY packages ./packages")


def test_retired_basic_pitch_image_is_absent() -> None:
    assert not (ORCHESTRATOR / "Dockerfile.basic-pitch-gpu").exists()


def test_muscriptor_bridge_has_no_inference_runtime_or_gpu_request() -> None:
    source = _source("Dockerfile.muscriptor-bridge-gpu")

    assert "--group separation-gpu" not in source
    assert "find_spec('torch') is None" in source
    assert "find_spec('onnxruntime') is None" in source
    assert "NVIDIA_VISIBLE_DEVICES" not in source


def test_all_phase4_images_install_dependencies_before_application_source() -> None:
    for name in (
        "Dockerfile.separation-gpu",
        "Dockerfile.muscriptor-bridge-gpu",
    ):
        source = _source(name)
        assert "--no-install-workspace" in source
        assert 'ENV PATH="/app/.venv/bin:$PATH"' in source
        assert source.index("--no-install-workspace") < source.index("COPY packages ./packages")

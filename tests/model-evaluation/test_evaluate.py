import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parent


def load_evaluator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mtt_model_evaluate", ROOT / "evaluate.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_synthetic_fixture_produces_expected_metrics(tmp_path: Path):
    evaluator = load_evaluator()
    result = evaluator.evaluate_manifest(
        ROOT / "fixtures" / "manifest.json",
        ROOT / "fixtures" / "predictions.json",
    )
    json_path, html_path = evaluator.write_reports(result, tmp_path)

    assert result["aggregate"]["note_f1"] == pytest.approx(0.5)
    assert result["aggregate"]["duration_mae_seconds"] == pytest.approx(0.1)
    assert result["aggregate"]["drum_f1"] == pytest.approx(1.0)
    assert result["aggregate"]["drum_f1_snare"] == pytest.approx(1.0)
    assert result["aggregate"]["beat_f1"] == pytest.approx(1.0)
    assert result["aggregate"]["tempo_mae_bpm"] == pytest.approx(1.0)
    assert result["aggregate"]["tablature_exact"] == pytest.approx(1.0)
    assert result["aggregate"]["rtf"] == pytest.approx(0.5)
    assert result["aggregate"]["note_confidence_brier"] == pytest.approx(0.15625)
    assert result["aggregate"]["note_confidence_ece"] == pytest.approx(0.325)
    assert result["calibration"]["review_threshold"] == pytest.approx(0.9)
    assert result["calibration"]["auto_accept_precision"] == pytest.approx(1.0)
    assert json_path.is_file()
    assert "Evaluación MusicToTab" in html_path.read_text(encoding="utf-8")


def test_manifest_rejects_placeholder_rights():
    evaluator = load_evaluator()
    manifest = evaluator.load_json(ROOT / "manifest.example.json")
    with pytest.raises(evaluator.EvaluationError, match="declarar un valor real"):
        evaluator.validate_manifest(manifest, ROOT, verify_assets=False)


def test_baseline_comparison_detects_quality_regression():
    evaluator = load_evaluator()
    regressions = evaluator.compare_baseline(
        {"aggregate": {"note_f1": 0.7, "duration_mae_seconds": 0.2}},
        {"aggregate": {"note_f1": 0.8, "duration_mae_seconds": 0.1}},
        max_regression=0.02,
    )
    assert len(regressions) == 2

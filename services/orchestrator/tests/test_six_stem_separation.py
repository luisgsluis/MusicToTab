import numpy as np
import pytest
from model_adapters.separation.bs_roformer import (
    BS_ROFORMER_STEMS,
    enforce_six_stem_consistency,
)
from mtt_orchestrator.stages.analyze import select_rhythm_source
from mtt_orchestrator.stages.separate import _separation_progress


def test_six_stems_reconstruct_mixture_by_correcting_only_other():
    mixture = np.full((2, 1000), 0.6, dtype=np.float32)
    stems = {name: np.full((2, 1000), 0.05, dtype=np.float32) for name in BS_ROFORMER_STEMS}
    original_named = {name: stem.copy() for name, stem in stems.items() if name != "other"}

    corrected, error_rms = enforce_six_stem_consistency(mixture, stems)

    assert set(corrected) == set(BS_ROFORMER_STEMS)
    assert error_rms < 1e-7
    assert np.allclose(sum(corrected.values()), mixture, atol=1e-7)
    for name, original in original_named.items():
        assert np.array_equal(corrected[name], original)


def test_six_stem_contract_rejects_missing_source():
    mixture = np.zeros((2, 100), dtype=np.float32)
    stems = {name: np.zeros_like(mixture) for name in BS_ROFORMER_STEMS if name != "guitar"}

    with pytest.raises(ValueError, match="exactly six stems"):
        enforce_six_stem_consistency(mixture, stems)


def test_window_progress_is_real_and_bounded_to_separation_stage():
    detail, progress = _separation_progress(9, 36, 217.4)
    assert "window 9/36 (25%)" in detail
    assert "27 windows remaining" in detail
    assert "217s" in detail
    assert progress == 21

    _, finished = _separation_progress(36, 36, 800.0)
    assert finished == 33


def test_standalone_separation_global_progress_is_driven_only_by_remaining_windows():
    detail, progress = _separation_progress(9, 36, 217.4, standalone=True)
    assert progress == 25
    assert "27 windows remaining" in detail

    detail, progress = _separation_progress(35, 36, 790.0, standalone=True)
    assert progress == 97
    assert "1 window remaining" in detail

    _, progress = _separation_progress(36, 36, 800.0, standalone=True)
    assert progress == 100


def test_gpu_separation_progress_continues_after_machine_preparation():
    _, progress = _separation_progress(
        9,
        36,
        217.4,
        standalone=True,
        start_progress=15,
    )
    assert progress == 36


def test_rhythm_source_skips_empty_drums_and_uses_present_piano():
    separation = {
        "stems": {"drums": "drums-id", "piano": "piano-id"},
        "metrics": {
            "drums": {"energy_ratio": 0.0000004, "rms": 0.000034},
            "piano": {"energy_ratio": 0.31, "rms": 0.08},
        },
    }

    assert select_rhythm_source(separation) == "piano"


def test_rhythm_source_prefers_present_drums_and_falls_back_to_mix():
    present = {
        "stems": {"drums": "drums-id", "piano": "piano-id"},
        "metrics": {
            "drums": {"energy_ratio": 0.2, "rms": 0.1},
            "piano": {"energy_ratio": 0.3, "rms": 0.2},
        },
    }
    absent = {
        "stems": {"drums": "drums-id", "piano": "piano-id"},
        "metrics": {
            "drums": {"energy_ratio": 0.0001, "rms": 0.0001},
            "piano": {"energy_ratio": 0.0001, "rms": 0.0001},
        },
    }

    assert select_rhythm_source(present) == "drums"
    assert select_rhythm_source(absent) is None

from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from mtt_core.jobs import RetryableError
from mtt_orchestrator.muscriptor_client import (
    MuScriptorResult,
    apply_audio_velocities,
    collect_muscriptor_events,
    stabilize_instrument_identities,
)
from mtt_orchestrator.stages.postprocess import note_cleanup_for
from mtt_orchestrator.stages.separate import key_inputs, run
from mtt_orchestrator.stages.transcribe import (
    _muscriptor_conditioning,
    _select_muscriptor_stem_output,
    _uses_specialized_piano,
)


def test_muscriptor_events_are_grouped_and_aligned_to_audio():
    result = collect_muscriptor_events(
        [
            {
                "type": "start",
                "pitch": 60,
                "start_time": 1.25,
                "index": 7,
                "instrument": "acoustic_piano",
            },
            {"type": "end", "end_time": 2.0, "start_event_index": 7},
            {
                "type": "start",
                "pitch": 36,
                "start_time": 1.5,
                "index": 8,
                "instrument": "drums",
            },
            {"type": "end", "end_time": 1.5, "start_event_index": 8},
            {"type": "progress", "completed": 2, "total": 4},
            {
                "type": "transcription_complete",
                "data": "ignored-midi",
                "beat_grid": {"bpm": 120, "beats_per_bar": 4, "onset_delay": 0.25},
            },
        ]
    )

    note = result.instruments["acoustic_piano"]["notes"][0]
    assert note["onset"] == pytest.approx(1.0)
    assert note["offset"] == pytest.approx(1.75)
    assert note["pitch_midi"] == 60
    hit = result.instruments["drums"]["hits"][0]
    assert hit["onset"] == pytest.approx(1.25)
    assert hit["drum_class"] == "kick"
    assert result.progress == {"completed": 2, "total": 4}


def test_muscriptor_stream_must_finish_explicitly():
    with pytest.raises(RetryableError, match="before transcription completed"):
        collect_muscriptor_events([{"type": "progress", "completed": 1, "total": 2}])


def test_muscriptor_conditions_a_known_audio_stem_without_restricting_a_full_mix():
    full_mix = SimpleNamespace(params={"instruments": []})
    piano_stem = SimpleNamespace(params={"instruments": [], "source_stem_name": "piano"})
    explicit = SimpleNamespace(params={"instruments": [{"type": "voice"}, {"type": "drums"}]})

    assert _muscriptor_conditioning(full_mix) is None
    assert _muscriptor_conditioning(piano_stem) == ["acoustic_piano", "electric_piano"]
    assert _muscriptor_conditioning(explicit) == ["voice", "drums"]


def test_specialized_piano_backend_is_limited_to_the_selected_piano_stem():
    selected_piano = SimpleNamespace(
        params={
            "source_stem_name": "piano",
            "transcription_backend": "high_resolution_piano",
        }
    )
    full_mix = SimpleNamespace(params={"transcription_backend": "muscriptor"})
    guitar = SimpleNamespace(
        params={"source_stem_name": "guitar", "transcription_backend": "muscriptor"}
    )

    assert _uses_specialized_piano(selected_piano) is True
    assert _uses_specialized_piano(full_mix) is False
    assert _uses_specialized_piano(guitar) is False


def test_specialized_piano_cleanup_preserves_fast_rearticulations():
    cleanup = note_cleanup_for(
        "acoustic_piano", "muscriptor", "high-resolution-piano-crnn"
    )

    assert cleanup["min_duration"] == pytest.approx(0.025)
    assert cleanup["merge_gap"] == 0.0
    assert cleanup["rearticulation_confidence"] == 0.0


def test_muscriptor_keeps_only_the_selected_stem_family():
    result = MuScriptorResult(
        instruments={
            "clean_electric_guitar": {"notes": [_note(0.0, 64)], "hits": []},
            "acoustic_piano": {"notes": [_note(0.0, 60), _note(0.5, 64)], "hits": []},
            "drums": {"notes": [], "hits": [{"onset": 0.0, "drum_class": "kick"}]},
        },
        beat_grid=None,
    )

    diagnostics = _select_muscriptor_stem_output(result, "guitar")

    assert set(result.instruments) == {"clean_electric_guitar"}
    assert diagnostics == {
        "applied": True,
        "policy": "selected-stem-family-1",
        "source_stem": "guitar",
        "target_family": "guitar",
        "selection": "matching_family",
        "selected_instruments": ["clean_electric_guitar"],
        "discarded_instruments": ["acoustic_piano", "drums"],
    }


def test_muscriptor_other_stem_keeps_only_the_dominant_detected_instrument():
    result = MuScriptorResult(
        instruments={
            "clean_electric_guitar": {"notes": [_note(0.0, 64)], "hits": []},
            "acoustic_piano": {
                "notes": [_note(0.0, 60), _note(0.5, 64), _note(1.0, 67)],
                "hits": [],
            },
        },
        beat_grid=None,
    )

    diagnostics = _select_muscriptor_stem_output(result, "other")

    assert set(result.instruments) == {"acoustic_piano"}
    assert diagnostics["selection"] == "dominant_detected_instrument"
    assert diagnostics["target_family"] is None
    assert diagnostics["discarded_instruments"] == ["clean_electric_guitar"]


def test_muscriptor_full_mix_keeps_every_detected_instrument():
    result = MuScriptorResult(
        instruments={
            "voice": {"notes": [_note(0.0, 64)], "hits": []},
            "drums": {"notes": [], "hits": [{"onset": 0.0, "drum_class": "kick"}]},
        },
        beat_grid=None,
    )

    diagnostics = _select_muscriptor_stem_output(result, None)

    assert set(result.instruments) == {"voice", "drums"}
    assert diagnostics["applied"] is False
    assert diagnostics["selection"] == "full_mix"


def test_muscriptor_velocities_follow_audio_dynamics(tmp_path):
    sample_rate = 8_000
    audio = np.zeros(sample_rate * 2, dtype=np.float32)
    audio[int(0.2 * sample_rate) : int(0.5 * sample_rate)] = 0.04
    audio[int(1.2 * sample_rate) : int(1.5 * sample_rate)] = 0.5
    path = tmp_path / "dynamics.wav"
    sf.write(path, audio, sample_rate)
    result = collect_muscriptor_events(
        [
            {"type": "start", "pitch": 60, "start_time": 0.25, "index": 1, "instrument": "piano"},
            {"type": "end", "end_time": 0.45, "start_event_index": 1},
            {"type": "start", "pitch": 64, "start_time": 1.25, "index": 2, "instrument": "piano"},
            {"type": "end", "end_time": 1.45, "start_event_index": 2},
            {"type": "transcription_complete", "beat_grid": {}},
        ]
    )

    diagnostics = apply_audio_velocities(path, result)
    quiet, loud = result.instruments["piano"]["notes"]

    assert 1 <= quiet["velocity"] < loud["velocity"] <= 127
    assert diagnostics == {
        "method": "mix_onset_rms",
        "events": 2,
        "min": quiet["velocity"],
        "max": loud["velocity"],
        "median": 82,
    }


def test_muscriptor_discards_padded_tail_events_and_clips_note_offsets(tmp_path):
    sample_rate = 8_000
    audio = np.full(sample_rate, 0.25, dtype=np.float32)
    path = tmp_path / "padded-tail.wav"
    sf.write(path, audio, sample_rate)
    result = collect_muscriptor_events(
        [
            {"type": "start", "pitch": 60, "start_time": 0.95, "index": 1, "instrument": "piano"},
            {"type": "end", "end_time": 1.2, "start_event_index": 1},
            {"type": "start", "pitch": 64, "start_time": 1.1, "index": 2, "instrument": "piano"},
            {"type": "end", "end_time": 1.3, "start_event_index": 2},
            {"type": "start", "pitch": 36, "start_time": 1.05, "index": 3, "instrument": "drums"},
            {"type": "end", "end_time": 1.05, "start_event_index": 3},
            {"type": "transcription_complete", "beat_grid": {}},
        ]
    )

    diagnostics = apply_audio_velocities(path, result)

    assert "drums" not in result.instruments
    assert len(result.instruments["piano"]["notes"]) == 1
    note = result.instruments["piano"]["notes"][0]
    assert note["onset"] == pytest.approx(0.95)
    assert note["offset"] == pytest.approx(1.0)
    assert diagnostics["events"] == 1
    assert 1 <= note["velocity"] <= 127


def _note(onset: float, pitch: int, duration: float = 0.21) -> dict:
    return {
        "onset": onset,
        "offset": onset + duration,
        "pitch_midi": pitch,
        "velocity": 80,
    }


def test_muscriptor_merges_piano_variants_into_the_first_established_timbre():
    electric = [_note(5.0 + index * 0.25, 60 + index % 5) for index in range(80)]
    acoustic = [_note(45.0 + index * 0.25, 60 + index % 5) for index in range(80)]
    result = MuScriptorResult(
        instruments={
            "electric_piano": {"notes": electric, "hits": []},
            "acoustic_piano": {"notes": acoustic, "hits": []},
        },
        beat_grid=None,
    )

    diagnostics = stabilize_instrument_identities(result, 90.0)

    assert set(result.instruments) == {"electric_piano"}
    assert len(result.instruments["electric_piano"]["notes"]) == 160
    assert diagnostics["family_merges"][0]["stable_instrument"] == "electric_piano"


def test_muscriptor_repairs_dense_piano_chords_mislabeled_as_guitar():
    piano = [
        _note(onset, pitch) for onset in np.arange(35.0, 94.0, 0.5) for pitch in (55, 59, 62, 67)
    ]
    real_guitar = [_note(onset, 52 + int(onset) % 5) for onset in np.arange(35.0, 175.0, 3.0)]
    mislabeled_piano = [
        _note(onset, pitch) for onset in np.arange(94.5, 165.0, 0.5) for pitch in (55, 59, 62, 67)
    ]
    original_piano_count = len(piano)
    original_guitar_count = len(real_guitar)
    result = MuScriptorResult(
        instruments={
            "acoustic_piano": {"notes": piano, "hits": []},
            "distorted_electric_guitar": {
                "notes": sorted(real_guitar + mislabeled_piano, key=lambda note: note["onset"]),
                "hits": [],
            },
        },
        beat_grid=None,
    )

    diagnostics = stabilize_instrument_identities(result, 180.0)

    repairs = diagnostics["handoff_repairs"]
    assert len(repairs) == 1
    assert repairs[0]["from_instrument"] == "distorted_electric_guitar"
    assert repairs[0]["to_instrument"] == "acoustic_piano"
    assert len(mislabeled_piano) <= repairs[0]["moved_notes"] <= len(mislabeled_piano) + 25
    assert len(result.instruments["acoustic_piano"]["notes"]) >= (
        original_piano_count + len(mislabeled_piano)
    )
    assert len(result.instruments["distorted_electric_guitar"]["notes"]) >= round(
        original_guitar_count * 0.75
    )


def test_muscriptor_does_not_merge_a_real_monophonic_guitar_entry():
    piano = [
        _note(onset, pitch) for onset in np.arange(35.0, 94.0, 0.5) for pitch in (55, 59, 62, 67)
    ]
    guitar_solo = [
        _note(onset, 64 + int(onset * 2) % 9, 0.35) for onset in np.arange(94.5, 170, 0.25)
    ]
    result = MuScriptorResult(
        instruments={
            "acoustic_piano": {"notes": piano, "hits": []},
            "clean_electric_guitar": {"notes": guitar_solo, "hits": []},
        },
        beat_grid=None,
    )

    diagnostics = stabilize_instrument_identities(result, 180.0)

    assert diagnostics["handoff_repairs"] == []
    assert len(result.instruments["acoustic_piano"]["notes"]) == len(piano)
    assert len(result.instruments["clean_electric_guitar"]["notes"]) == len(guitar_solo)


async def test_direct_engine_skips_separation_without_loading_a_separator():
    reports: list[str] = []

    async def report(detail: str, _progress=None):
        reports.append(detail)

    ctx = SimpleNamespace(
        params={
            "audio_asset_id": "audio-id",
            "transcription_engine": "muscriptor",
        },
        settings=SimpleNamespace(),
        report=report,
    )
    inputs = await key_inputs(ctx)
    output = await run(ctx)

    assert inputs["model"] == "medium"
    assert output["skipped"] is True
    assert output["stems"] == {}
    assert output["model"] == "muscriptor-medium"
    assert "track separation skipped" in reports[0]

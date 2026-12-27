import pytest
from music_schema import DrumClass, EventType, MusicalEvent
from pydantic import ValidationError


def _base(**overrides):
    data = {
        "id": "evt_01",
        "track_id": "trk_bass_01",
        "type": "note",
        "time_seconds": 42.187,
        "duration_seconds": 0.413,
        "pitch_midi": 43,
    }
    data.update(overrides)
    return data


def test_note_from_design_doc_example():
    """El ejemplo del §8.2 del documento de diseño debe validar tal cual."""
    event = MusicalEvent.model_validate(
        {
            "id": "evt_01JXYZ",
            "track_id": "trk_bass_01",
            "type": "note",
            "time_seconds": 42.187,
            "duration_seconds": 0.413,
            "measure": 17,
            "beat": 2.5,
            "pitch_midi": 43,
            "velocity": 82,
            "confidence": {"onset": 0.94, "pitch": 0.91, "duration": 0.73},
            "notation": {
                "voice": 1,
                "written_duration": "eighth",
                "tie_start": False,
                "tie_stop": False,
            },
            "tablature": {"string": 3, "fret": 5, "technique": None},
            "provenance": {
                "model": "bass-transcriber",
                "model_version": "2026.08",
                "source_asset_id": "ast_stem_bass_01",
                "generated_at": "2026-08-22T10:30:00Z",
            },
        }
    )
    assert event.type == EventType.NOTE
    assert event.tablature is not None and event.tablature.fret == 5
    assert event.confidence is not None and event.confidence.onset == 0.94
    # Serialización de ida y vuelta sin pérdida
    assert MusicalEvent.model_validate(event.model_dump()) == event


def test_note_requires_pitch():
    with pytest.raises(ValidationError, match="pitch_midi"):
        MusicalEvent.model_validate(_base(pitch_midi=None))


def test_drum_hit_requires_class():
    with pytest.raises(ValidationError, match="drum_class"):
        MusicalEvent.model_validate(_base(type="drum_hit", pitch_midi=None))
    event = MusicalEvent.model_validate(_base(type="drum_hit", pitch_midi=None, drum_class="kick"))
    assert event.drum_class == DrumClass.KICK


def test_chord_requires_pitches():
    with pytest.raises(ValidationError, match="pitches_midi"):
        MusicalEvent.model_validate(_base(type="chord", pitch_midi=None))
    event = MusicalEvent.model_validate(
        _base(type="chord", pitch_midi=None, pitches_midi=[48, 52, 55])
    )
    assert event.pitches_midi == [48, 52, 55]


def test_tempo_and_time_signature():
    with pytest.raises(ValidationError, match="bpm"):
        MusicalEvent.model_validate(_base(type="tempo", pitch_midi=None))
    tempo = MusicalEvent.model_validate(_base(type="tempo", pitch_midi=None, bpm=118.5))
    assert tempo.bpm == 118.5

    with pytest.raises(ValidationError, match="numerator"):
        MusicalEvent.model_validate(_base(type="time_signature", pitch_midi=None))
    ts = MusicalEvent.model_validate(
        _base(type="time_signature", pitch_midi=None, numerator=6, denominator=8)
    )
    assert (ts.numerator, ts.denominator) == (6, 8)


def test_confidence_bounds():
    with pytest.raises(ValidationError):
        MusicalEvent.model_validate(_base(confidence={"onset": 1.4}))
    with pytest.raises(ValidationError):
        MusicalEvent.model_validate(_base(confidence={"pitch": -0.1}))


def test_negative_time_rejected():
    with pytest.raises(ValidationError):
        MusicalEvent.model_validate(_base(time_seconds=-1.0))


def test_midi_pitch_range():
    with pytest.raises(ValidationError):
        MusicalEvent.model_validate(_base(pitch_midi=128))

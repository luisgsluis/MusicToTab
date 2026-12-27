"""Detección de articulaciones del bajo: notas fantasma y slides (F3.8)."""

from model_adapters.base import RawNote
from model_adapters.transcription.bass_pyin import PyinBassTranscriber


def _note(onset, offset, midi, vel, conf=0.8):
    return RawNote(
        onset=onset,
        offset=offset,
        pitch_midi=midi,
        velocity=vel,
        onset_confidence=conf,
        pitch_confidence=conf,
        duration_confidence=conf,
    )


def test_ghost_note_tagged_when_low_velocity_and_confident():
    t = PyinBassTranscriber()
    notes = [_note(0.0, 0.4, 40, 90), _note(0.5, 0.7, 40, 30)]  # 2ª muy floja
    t._detect_articulations(notes)
    assert notes[0].technique is None
    assert notes[1].technique == "ghost"


def test_low_confidence_note_not_tagged():
    t = PyinBassTranscriber()
    notes = [_note(0.0, 0.4, 40, 30, conf=0.2)]  # floja pero poco fiable → no se marca
    t._detect_articulations(notes)
    assert notes[0].technique is None


def test_slide_tagged_for_adjacent_close_pitches():
    t = PyinBassTranscriber()
    # dos notas contiguas (gap pequeño) separadas por 2 semitonos → slide en la segunda
    notes = [_note(0.0, 0.5, 40, 90), _note(0.52, 0.9, 42, 88)]
    t._detect_articulations(notes)
    assert notes[1].technique == "slide"


def test_no_slide_for_large_interval_or_large_gap():
    t = PyinBassTranscriber()
    notes = [_note(0.0, 0.5, 40, 90), _note(0.53, 0.9, 52, 88)]  # salto de octava
    t._detect_articulations(notes)
    assert notes[1].technique is None
    notes = [_note(0.0, 0.5, 40, 90), _note(1.5, 1.9, 42, 88)]  # hueco grande
    t._detect_articulations(notes)
    assert notes[1].technique is None

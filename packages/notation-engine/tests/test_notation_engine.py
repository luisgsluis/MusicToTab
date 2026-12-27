import io

import mido
from music_schema import EventType, MusicalEvent, NotationInfo, Provenance, WrittenDuration
from notation_engine import (
    BeatGrid,
    clean_hits,
    clean_notes,
    events_to_midi,
    grid_events,
    quantize_hits,
    quantize_notes,
    written_duration,
)

PROV = Provenance(model="test", model_version="0")


def _grid(bpm=120.0, bars=4):
    period = 60 / bpm
    beats = [i * period for i in range(bars * 4)]
    return BeatGrid(beats=beats, downbeats=beats[::4], tempo_bpm=bpm)


def test_written_duration_values():
    assert written_duration(1.0) == (WrittenDuration.QUARTER, 0)
    assert written_duration(0.5) == (WrittenDuration.EIGHTH, 0)
    assert written_duration(1.5) == (WrittenDuration.QUARTER, 1)
    assert written_duration(0.26) == (WrittenDuration.SIXTEENTH, 0)
    assert written_duration(4.0) == (WrittenDuration.WHOLE, 0)


def test_grid_locate_measures_and_beats():
    grid = _grid()
    assert grid.locate(0.0) == (1, 1.0)
    assert grid.locate(5.0) == (2, 2.0)
    assert grid.locate(2.5) == (1, 3.5)
    # Más allá del último pulso conocido se extrapola
    measure, beat = grid.locate(17.0)
    assert (measure, beat) == (5, 2.0)
    # Anacrusa
    assert grid.locate(-1.0)[0] == 0


def test_late_detected_rhythm_is_extended_back_to_audio_start():
    """Una introducción sin beats detectados no debe generar pulsos negativos."""
    beats = [12.0 + index * 0.5 for index in range(16)]
    grid = BeatGrid(beats=beats, downbeats=[12.0, 14.0, 16.0, 18.0], tempo_bpm=120.0)
    notes = [{"onset": 0.1, "offset": 0.6, "pitch_midi": 60, "velocity": 90}]

    event = quantize_notes(notes, grid, "piano", PROV)[0]

    assert event.time_seconds == 0.1
    assert event.measure == 1
    assert event.beat is not None and 1.0 <= event.beat <= 4.0


def test_quantize_prefers_best_subdivision():
    grid = _grid()
    pos, step = grid.quantize(1.26)
    assert pos == 1.25 and step == 0.25
    pos, step = grid.quantize(1.34)
    assert abs(pos - (1 + 1 / 3)) < 1e-9 and abs(step - 1 / 3) < 1e-9


def test_quantize_notes_keeps_absolute_time_and_fills_notation():
    grid = _grid()
    notes = [
        {
            "onset": 0.51,
            "offset": 0.98,
            "pitch_midi": 40,
            "velocity": 90,
            "onset_confidence": 0.9,
            "pitch_confidence": 0.8,
            "duration_confidence": 0.7,
        },
        {"onset": 2.02, "offset": 2.51, "pitch_midi": 45, "velocity": 80},
    ]
    events = quantize_notes(notes, grid, "trk", PROV)
    assert len(events) == 2
    first = events[0]
    assert first.time_seconds == 0.51
    assert (first.measure, first.beat) == (1, 2.0)
    assert first.notation is not None
    assert first.notation.written_duration == WrittenDuration.QUARTER
    assert first.confidence is not None and first.confidence.pitch == 0.8
    assert first.provenance == PROV
    second = events[1]
    assert (second.measure, second.beat) == (2, 1.0)


def test_preserve_microtiming_records_offset_from_written_grid():
    grid = _grid()
    note = [{"onset": 0.56, "offset": 1.02, "pitch_midi": 60, "velocity": 90}]
    plain = quantize_notes(note, grid, "trk", PROV)
    preserved = quantize_notes(note, grid, "trk", PROV, preserve_microtiming=True)

    assert plain[0].notation is not None
    assert plain[0].notation.microtiming_offset_seconds is None
    assert preserved[0].notation is not None
    assert preserved[0].notation.microtiming_offset_seconds == 0.06


def test_quantize_hits_and_grid_events():
    grid = _grid()
    hits = [
        {"onset": 0.0, "drum_class": "kick", "velocity": 100, "confidence": 0.9},
        {"onset": 0.26, "drum_class": "hihat_closed", "velocity": 60, "confidence": 0.6},
    ]
    events = quantize_hits(hits, grid, "trk", PROV)
    assert events[0].drum_class == "kick" and events[0].beat == 1.0
    assert events[1].beat == 1.5
    meta = grid_events(grid, "trk", PROV)
    assert {e.type for e in meta} == {EventType.TEMPO, EventType.TIME_SIGNATURE}
    assert meta[0].bpm == 120.0


def test_clean_notes_filters_merges_and_trims():
    notes = [
        {"onset": 0.0, "offset": 0.02, "pitch_midi": 40, "pitch_confidence": 0.9},  # corta
        {"onset": 0.1, "offset": 0.5, "pitch_midi": 40, "pitch_confidence": 0.9},
        {"onset": 0.52, "offset": 0.9, "pitch_midi": 40, "pitch_confidence": 0.7},  # se fusiona
        {"onset": 0.8, "offset": 1.2, "pitch_midi": 45, "pitch_confidence": 0.1},  # baja confianza
        {"onset": 0.85, "offset": 1.4, "pitch_midi": 47, "pitch_confidence": 0.8},  # solapa
    ]
    cleaned = clean_notes(notes)
    assert [n["pitch_midi"] for n in cleaned] == [40, 47]
    assert cleaned[0]["offset"] == 0.85  # recortada por la siguiente nota
    assert cleaned[1]["onset"] == 0.85


def test_clean_notes_merges_weak_same_pitch_fragments_across_chord_tones():
    notes = [
        {
            "onset": 0.0,
            "offset": 0.4,
            "pitch_midi": 60,
            "pitch_confidence": 0.8,
            "onset_confidence": 0.9,
        },
        {
            "onset": 0.0,
            "offset": 0.8,
            "pitch_midi": 64,
            "pitch_confidence": 0.8,
            "onset_confidence": 0.9,
        },
        {
            "onset": 0.44,
            "offset": 0.9,
            "pitch_midi": 60,
            "pitch_confidence": 0.7,
            "onset_confidence": 0.5,
        },
    ]

    cleaned = clean_notes(
        notes,
        monophonic=False,
        merge_gap=0.05,
        rearticulation_confidence=0.65,
    )

    assert [(n["pitch_midi"], n["onset"], n["offset"]) for n in cleaned] == [
        (60, 0.0, 0.9),
        (64, 0.0, 0.8),
    ]


def test_clean_notes_prunes_only_short_weak_accessory_notes():
    notes = [
        {
            "onset": 0.0,
            "offset": 0.14,
            "pitch_midi": 60,
            "pitch_confidence": 0.39,
        },
        {
            "onset": 0.2,
            "offset": 0.34,
            "pitch_midi": 64,
            "pitch_confidence": 0.8,
        },
        {
            "onset": 0.4,
            "offset": 0.9,
            "pitch_midi": 67,
            "pitch_confidence": 0.39,
        },
    ]

    cleaned = clean_notes(
        notes,
        monophonic=False,
        min_duration=0.1,
        min_confidence=0.35,
        short_note_duration=0.18,
        short_note_confidence=0.42,
    )

    assert [n["pitch_midi"] for n in cleaned] == [64, 67]


def test_clean_hits_dedupes_same_class():
    hits = [
        {"onset": 1.0, "drum_class": "kick", "confidence": 0.5},
        {"onset": 1.01, "drum_class": "kick", "confidence": 0.9},
        {"onset": 1.01, "drum_class": "hihat_closed", "confidence": 0.6},
        {"onset": 1.5, "drum_class": "snare", "confidence": 0.1},
    ]
    cleaned = clean_hits(hits)
    assert [(h["drum_class"], h["confidence"]) for h in cleaned] == [
        ("kick", 0.9),
        ("hihat_closed", 0.6),
    ]


def test_midi_export_roundtrip():
    grid = _grid()
    notes = [
        {"onset": 0.0, "offset": 0.26, "pitch_midi": 40, "velocity": 90},
        {"onset": 0.5, "offset": 0.95, "pitch_midi": 45, "velocity": 90},
    ]
    hits = [{"onset": 0.0, "drum_class": "kick", "velocity": 100, "confidence": 0.9}]
    bass = quantize_notes(notes, grid, "bass", PROV)
    drums = quantize_hits(hits, grid, "drums", PROV)
    data = events_to_midi([("bass", bass), ("drums", drums)], tempo_bpm=120.0)
    mid = mido.MidiFile(file=io.BytesIO(data))
    assert len(mid.tracks) == 3
    tempos = [m for m in mid.tracks[0] if m.type == "set_tempo"]
    assert round(mido.tempo2bpm(tempos[0].tempo)) == 120
    bass_notes = [m for m in mid.tracks[1] if m.type == "note_on"]
    assert [m.note for m in bass_notes] == [40, 45]
    drum_notes = [m for m in mid.tracks[2] if m.type == "note_on"]
    assert drum_notes[0].note == 36 and drum_notes[0].channel == 9
    # Duración de la primera nota: una corchea = 240 ticks
    offs = [m for m in mid.tracks[1] if m.type == "note_off"]
    assert offs[0].time == 240


def test_midi_export_places_first_full_measure_after_pickup():
    events = [
        MusicalEvent(
            id="pickup",
            track_id="piano",
            type=EventType.NOTE,
            time_seconds=0.0,
            duration_seconds=0.5,
            measure=0,
            beat=2.0,
            pitch_midi=60,
            velocity=80,
            notation=NotationInfo(duration_beats=1.0),
        ),
        MusicalEvent(
            id="measure-1",
            track_id="piano",
            type=EventType.NOTE,
            time_seconds=1.5,
            duration_seconds=0.5,
            measure=1,
            beat=1.0,
            pitch_midi=64,
            velocity=80,
            notation=NotationInfo(duration_beats=1.0),
        ),
    ]
    data = events_to_midi([("piano", events)], tempo_bpm=120.0, quantized=True)
    mid = mido.MidiFile(file=io.BytesIO(data))
    absolute_tick = 0
    note_on_ticks: list[int] = []
    for message in mid.tracks[1]:
        absolute_tick += message.time
        if message.type == "note_on" and message.velocity > 0:
            note_on_ticks.append(absolute_tick)

    assert note_on_ticks == [0, 1440]  # anacrusa de tres pulsos antes del compás 1


def test_midi_export_applies_preserved_microtiming_to_quantized_onset():
    grid = _grid()
    notes = [{"onset": 0.56, "offset": 1.0, "pitch_midi": 60, "velocity": 90}]
    events = quantize_notes(notes, grid, "piano", PROV, preserve_microtiming=True)
    data = events_to_midi([("piano", events)], tempo_bpm=120.0, quantized=True)
    mid = mido.MidiFile(file=io.BytesIO(data))
    note_on = next(message for message in mid.tracks[1] if message.type == "note_on")
    assert note_on.time == 538  # 1 pulso cuantizado + 0,06 s * 2 pulsos/s = 1,12 pulsos


def test_midi_export_can_preserve_absolute_transcription_timing():
    events = [
        MusicalEvent(
            id="raw-timing",
            track_id="piano",
            type=EventType.NOTE,
            time_seconds=0.56,
            duration_seconds=0.44,
            measure=7,
            beat=3.0,
            pitch_midi=60,
            velocity=90,
            notation=NotationInfo(duration_beats=2.0),
        )
    ]
    data = events_to_midi([("piano", events)], tempo_bpm=120.0, quantized=False)
    mid = mido.MidiFile(file=io.BytesIO(data))
    note_on = next(message for message in mid.tracks[1] if message.type == "note_on")
    note_off = next(message for message in mid.tracks[1] if message.type == "note_off")

    assert note_on.time == 538
    assert note_off.time == 422

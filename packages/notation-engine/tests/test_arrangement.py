"""Modo arreglo de piano (F3.11-F3.13) y tríadas diatónicas."""

from music_schema import EventType, MusicalEvent, NotationInfo, Provenance
from notation_engine import arrange_piano, diatonic_triad
from notation_engine.musicxml import PartSpec, events_to_musicxml

PROV = Provenance(model="pyin-bass", model_version="0")


def _bass(pairs):
    """pairs: (time, measure, beat, midi, dur_beats)."""
    return [
        MusicalEvent(
            id=f"b{i}",
            track_id="bass",
            type=EventType.NOTE,
            time_seconds=t,
            duration_seconds=db * 0.5,
            measure=m,
            beat=b,
            pitch_midi=p,
            notation=NotationInfo(duration_beats=db),
            provenance=PROV,
        )
        for i, (t, m, b, p, db) in enumerate(pairs)
    ]


def test_diatonic_triads_in_c_major():
    # C mayor: I=C(C E G), V=G(G B D), vi=A(A C E)
    assert diatonic_triad(0, 0, "major") == [0, 4, 7]  # C E G
    assert diatonic_triad(7, 0, "major") == [7, 11, 2]  # G B D
    assert diatonic_triad(9, 0, "major") == [9, 0, 4]  # A C E (menor)


def test_diatonic_triads_in_a_minor():
    # A menor: i=A(A C E)
    assert diatonic_triad(9, 9, "minor") == [9, 0, 4]


def test_arrange_intermediate_has_both_hands():
    bass = _bass([(0.0, 1, 1.0, 40, 1.0), (1.0, 1, 3.0, 43, 1.0)])  # E1, G1
    events = arrange_piano(bass, "arr", key=("C", "major"), difficulty="intermediate")
    notes = [e for e in events if e.type == EventType.NOTE]
    # cada nota de bajo → 1 (LH) + 3 (RH tríada) = 4 notas
    assert len(notes) == 8
    voices = {e.notation.voice for e in notes}
    assert voices == {1, 2}  # mano derecha (1) e izquierda (2)
    # la mano izquierda reproduce las raíces del bajo
    lh = [e.pitch_midi for e in notes if e.notation.voice == 2]
    assert set(lh) == {40, 43}
    # procedencia de arreglo (no transcripción)
    assert all(e.provenance.model == "arranger-fast" for e in notes)


def test_arrange_basic_one_chord_per_measure():
    bass = _bass([(0.0, 1, 1.0, 40, 1.0), (1.0, 1, 3.0, 43, 1.0), (2.0, 2, 1.0, 45, 1.0)])
    events = arrange_piano(bass, "arr", difficulty="basic", numerator=4)
    notes = [e for e in events if e.type == EventType.NOTE]
    lh = [e for e in notes if e.notation.voice == 2]
    assert len(lh) == 2  # un acorde por compás (compases 1 y 2)


def test_arrangement_renders_as_piano_grand_staff():
    bass = _bass([(0.0, 1, 1.0, 40, 2.0), (2.0, 1, 3.0, 45, 2.0)])
    events = arrange_piano(bass, "arr", key=("C", "major"), difficulty="intermediate")
    xml = events_to_musicxml([PartSpec("piano", events)])
    assert "<part-name>Piano (mano derecha)</part-name>" in xml
    assert "<part-name>Piano (mano izquierda)</part-name>" in xml


def test_empty_bass_returns_only_meta():
    events = arrange_piano([], "arr")
    assert all(e.type in (EventType.TEMPO, EventType.TIME_SIGNATURE) for e in events)

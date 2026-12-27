"""Conversión del esquema interno a MusicXML 3.1 partwise (§6.5, F2.4).

Soporta partes afinadas (clave de Fa para bajo, de Sol para el resto), piano en dos pentagramas
(Sol/derecha y Fa/izquierda), percusión (clave de percusión, notas sin altura, cabezas en X),
pentagrama de tablatura opcional (string/fret) y coloreado de notas por confianza para el mapa
de calor del editor (F2.12).
"""

import math
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree as ET

from music_schema import EventType, MusicalEvent

from notation_engine.drum_notation import DRUM_STAFF, drum_position
from notation_engine.measures import (
    TPB,
    Chord,
    Measure,
    Rest,
    assign_voices,
    build_measures,
    duration_spec,
    tokens_from_events,
    validate_measures,
)
from notation_engine.pitch import key_alterations, key_fifths, midi_from_name, spell_pitch

DIVISIONS = TPB

PART_NAMES = {"bass": "Bajo", "drums": "Batería", "guitar": "Guitarra", "piano": "Piano"}
DEFAULT_TUNINGS = {"bass": ["E1", "A1", "D2", "G2"], "guitar": ["E2", "A2", "D3", "G3", "B3", "E4"]}
ACCIDENTAL_NAMES = {1: "sharp", -1: "flat", 0: "natural"}


@dataclass
class PartSpec:
    instrument: str
    events: list[MusicalEvent]
    name: str | None = None
    tuning: list[str] | None = None
    key: tuple[str, str] | None = None  # (tónica, modo)
    include_tab: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def _grid_from_events(events: list[MusicalEvent]) -> tuple[float, int, int]:
    tempo, num, den = 120.0, 4, 4
    for ev in events:
        if ev.type == EventType.TEMPO and ev.bpm:
            tempo = float(ev.bpm)
        elif ev.type == EventType.TIME_SIGNATURE and ev.numerator and ev.denominator:
            num, den = int(ev.numerator), int(ev.denominator)
    return tempo, num, den


def _pickup(events: list[MusicalEvent], numerator: int) -> tuple[int, float, float | None]:
    """(primer compás, offset de anacrusa en pulsos, longitud del compás de anacrusa o None)."""
    beats0 = [
        ev.beat
        for ev in events
        if ev.measure == 0
        and ev.beat is not None
        and ev.type in (EventType.NOTE, EventType.DRUM_HIT)
    ]
    if not beats0:
        return 1, 0.0, None
    first_beat = min(beats0)
    offset = math.floor((first_beat - 1) * 4) / 4
    return 0, offset, numerator - offset


def confidence_color(value: float | None) -> str | None:
    """Verde (≥0,85) → ámbar (≥0,6) → naranja (≥0,35) → rojo."""
    if value is None:
        return None
    v = max(0.0, min(1.0, value))
    if v >= 0.85:
        return "#1a9850"
    if v >= 0.6:
        return "#e0a000"
    if v >= 0.35:
        return "#f46d43"
    return "#d73027"


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attrs: str | None) -> ET.Element:
    el = ET.SubElement(parent, tag, {k: v for k, v in attrs.items() if v is not None})
    if text is not None:
        el.text = text
    return el


def _ticks(ticks: int) -> int:
    return max(1, int(ticks))


def _is_piano_instrument(instrument: str) -> bool:
    """Reconoce las familias de piano que devuelven los distintos motores."""

    normalized = instrument.strip().lower().replace("-", "_").replace(" ", "_")
    return "piano" in normalized


def _split_piano_hands(spec: PartSpec, split_midi: int = 60) -> list[PartSpec]:
    """Reparte un piano en dos pentagramas por manos (F3.10): derecha (clave de Sol, agudos) e
    izquierda (clave de Fa, graves). Ambos se conservan aunque uno sólo contenga silencios."""
    pitched = [e for e in spec.events if e.type == EventType.NOTE and e.pitch_midi is not None]
    meta = [e for e in spec.events if e.type in (EventType.TEMPO, EventType.TIME_SIGNATURE)]
    pitches: list[int] = sorted(
        pitch for e in pitched if (pitch := e.pitch_midi) is not None
    )
    # si todo cae a un lado, usa la mediana como corte para no dejar una mano vacía
    if pitches and (all(p >= split_midi for p in pitches) or all(p < split_midi for p in pitches)):
        split_midi = pitches[len(pitches) // 2]
    rh = meta + [
        e for e in pitched if e.pitch_midi is not None and e.pitch_midi >= split_midi
    ]
    lh = meta + [
        e for e in pitched if e.pitch_midi is not None and e.pitch_midi < split_midi
    ]
    return [
        PartSpec("piano", rh, name="Piano (mano derecha)", key=spec.key),
        PartSpec("piano_lh", lh, name="Piano (mano izquierda)", key=spec.key),
    ]


def _expand_parts(parts: list[PartSpec]) -> list[PartSpec]:
    expanded: list[PartSpec] = []
    for spec in parts:
        if _is_piano_instrument(spec.instrument):
            expanded.extend(_split_piano_hands(spec))
        else:
            expanded.append(spec)
    return expanded


def events_to_musicxml(
    parts: list[PartSpec],
    title: str | None = None,
    color_by_confidence: bool = False,
    software: str = "MusicToTab",
) -> str:
    parts = _expand_parts(parts)
    root = ET.Element("score-partwise", version="3.1")
    if title:
        _sub(_sub(root, "work"), "work-title", title)
    ident = _sub(root, "identification")
    _sub(_sub(ident, "encoding"), "software", software)
    part_list = _sub(root, "part-list")

    prepared: list[tuple[str, PartSpec]] = []
    for index, spec in enumerate(parts, start=1):
        part_id = f"P{index}"
        score_part = _sub(part_list, "score-part", id=part_id)
        _sub(score_part, "part-name", spec.name or PART_NAMES.get(spec.instrument, spec.instrument))
        if spec.instrument == "drums":
            for pos in DRUM_STAFF.values():
                inst = _sub(score_part, "score-instrument", id=f"{part_id}-I{pos.midi}")
                _sub(inst, "instrument-name", pos.label)
            for pos in DRUM_STAFF.values():
                mi = _sub(score_part, "midi-instrument", id=f"{part_id}-I{pos.midi}")
                _sub(mi, "midi-channel", "10")
                _sub(mi, "midi-unpitched", str(pos.midi + 1))
        prepared.append((part_id, spec))

    layouts = [_layout(spec) for _, spec in prepared]
    n_measures = max((lay["n_measures"] for lay in layouts), default=1)

    for (part_id, spec), lay in zip(prepared, layouts, strict=True):
        part = _sub(root, "part", id=part_id)
        measures = build_measures(
            lay["tokens"], lay["numerator"], n_measures, lay["first_measure"], lay["pickup_length"]
        )
        problems = validate_measures(measures)
        if problems:
            raise ValueError("Compases inconsistentes: " + "; ".join(problems[:5]))
        _write_part(part, part_id, spec, lay, measures, color_by_confidence)

    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" '
        '"http://www.musicxml.org/dtds/partwise.dtd">\n' + body + "\n"
    )


def _layout(spec: PartSpec) -> dict[str, Any]:
    tempo, numerator, denominator = _grid_from_events(spec.events)
    first_measure, pickup_offset, pickup_length = _pickup(spec.events, numerator)
    tokens = tokens_from_events(spec.events, numerator, first_measure, pickup_offset)
    if spec.instrument != "drums":
        tokens = assign_voices(tokens)
    last_end = max((t.end for t in tokens), default=0)  # ticks
    measure_ticks = numerator * TPB
    if pickup_length is not None:
        after_pickup = max(0, last_end - int(round(pickup_length * TPB)))
        n_measures = 1 + max(1, math.ceil(after_pickup / measure_ticks))
    else:
        n_measures = max(1, math.ceil(last_end / measure_ticks))
    fifths = key_fifths(*spec.key) if spec.key else 0
    return {
        "tempo": tempo,
        "numerator": numerator,
        "denominator": denominator,
        "first_measure": first_measure,
        "pickup_length": pickup_length,
        "tokens": tokens,
        "n_measures": n_measures,
        "fifths": fifths,
        "mode": spec.key[1] if spec.key else "major",
    }


@dataclass
class _VoiceCtx:
    part_id: str
    is_drums: bool
    written_shift: int
    fifths: int
    key_alts: dict[str, int]
    color_by_confidence: bool


def _write_part(
    part: ET.Element,
    part_id: str,
    spec: PartSpec,
    lay: dict[str, Any],
    measures: list[Measure],
    color_by_confidence: bool,
) -> None:
    is_drums = spec.instrument == "drums"
    tuning = spec.tuning or DEFAULT_TUNINGS.get(spec.instrument)
    has_tab = spec.include_tab and not is_drums and tuning is not None
    written_shift = 12 if spec.instrument in ("bass", "guitar") else 0  # suenan una octava abajo
    ctx = _VoiceCtx(
        part_id=part_id,
        is_drums=is_drums,
        written_shift=written_shift,
        fifths=lay["fifths"],
        key_alts=key_alterations(lay["fifths"]),
        color_by_confidence=color_by_confidence,
    )

    for index, m in enumerate(measures):
        attrs: dict[str, str | None] = {
            "number": str(m.number),
            "implicit": "yes" if m.implicit else None,
        }
        measure_el = _sub(part, "measure", **attrs)
        if index == 0:
            _write_attributes(measure_el, spec, lay, has_tab, tuning, written_shift)

        measure_ticks = _ticks(m.length)
        accidental_state: dict[tuple[str, int], int] = {}
        voices = sorted(m.voices)
        for v_index, voice in enumerate(voices):
            if v_index > 0:
                _sub(_sub(measure_el, "backup"), "duration", str(measure_ticks))
            _write_voice(measure_el, ctx, m.voices[voice], voice, 1, accidental_state, tab=False)
        if has_tab:
            for voice in voices:
                _sub(_sub(measure_el, "backup"), "duration", str(measure_ticks))
                _write_voice(measure_el, ctx, m.voices[voice], voice + len(voices), 2, {}, tab=True)


def _write_attributes(
    measure_el: ET.Element,
    spec: PartSpec,
    lay: dict[str, Any],
    has_tab: bool,
    tuning: list[str] | None,
    written_shift: int,
) -> None:
    attributes = _sub(measure_el, "attributes")
    _sub(attributes, "divisions", str(DIVISIONS))
    key = _sub(attributes, "key")
    _sub(key, "fifths", str(lay["fifths"]))
    _sub(key, "mode", lay["mode"])
    time = _sub(attributes, "time")
    _sub(time, "beats", str(lay["numerator"]))
    _sub(time, "beat-type", str(lay["denominator"]))
    if has_tab:
        _sub(attributes, "staves", "2")
    clef = _sub(attributes, "clef", number="1" if has_tab else None)
    if spec.instrument == "drums":
        _sub(clef, "sign", "percussion")
        _sub(clef, "line", "2")
    elif spec.instrument in ("bass", "piano_lh"):
        _sub(clef, "sign", "F")
        _sub(clef, "line", "4")
    else:
        _sub(clef, "sign", "G")
        _sub(clef, "line", "2")
    if has_tab and tuning is not None:
        tab_clef = _sub(attributes, "clef", number="2")
        _sub(tab_clef, "sign", "TAB")
        _sub(tab_clef, "line", "5")
        details = _sub(attributes, "staff-details", number="2")
        _sub(details, "staff-lines", str(len(tuning)))
        for line, name in enumerate(tuning, start=1):
            step, alter, octave = spell_pitch(midi_from_name(name), 0)
            st = _sub(details, "staff-tuning", line=str(line))
            _sub(st, "tuning-step", step)
            if alter:
                _sub(st, "tuning-alter", str(alter))
            _sub(st, "tuning-octave", str(octave))
    if written_shift:
        transpose = _sub(attributes, "transpose")
        _sub(transpose, "diatonic", "0")
        _sub(transpose, "chromatic", "0")
        _sub(transpose, "octave-change", "-1")
    direction = _sub(measure_el, "direction", placement="above")
    metro = _sub(_sub(direction, "direction-type"), "metronome")
    _sub(metro, "beat-unit", "quarter")
    _sub(metro, "per-minute", str(int(round(lay["tempo"]))))
    _sub(direction, "sound", tempo=str(int(round(lay["tempo"]))))


def _write_voice(
    measure_el: ET.Element,
    ctx: _VoiceCtx,
    items: list[Chord | Rest],
    voice: int,
    staff: int,
    accidental_state: dict[tuple[str, int], int],
    tab: bool,
) -> None:
    tuplet_open = False
    for idx, item in enumerate(items):
        kind, dots, tuplet = duration_spec(item.duration) or ("16th", 0, None)
        next_spec = duration_spec(items[idx + 1].duration) if idx + 1 < len(items) else None
        next_is_tuplet = bool(next_spec and next_spec[2])

        if isinstance(item, Rest):
            note = _sub(measure_el, "note")
            rest = _sub(note, "rest", measure="yes" if item.whole_measure else None)
            if ctx.is_drums and not item.whole_measure:
                _sub(rest, "display-step", "C" if voice == 1 else "F")
                _sub(rest, "display-octave", "5" if voice == 1 else "4")
            _sub(note, "duration", str(_ticks(item.duration)))
            _sub(note, "voice", str(voice))
            if not item.whole_measure:
                _sub(note, "type", kind)
                for _ in range(dots):
                    _sub(note, "dot")
                if tuplet:
                    tm = _sub(note, "time-modification")
                    _sub(tm, "actual-notes", str(tuplet[0]))
                    _sub(tm, "normal-notes", str(tuplet[1]))
            _sub(note, "staff", str(staff))
            continue

        for n_index, token in enumerate(item.notes):
            color = confidence_color(token.confidence) if ctx.color_by_confidence else None
            note = _sub(measure_el, "note", color=color, id=f"{token.event_id}-{staff}-{idx}")
            if n_index > 0:
                _sub(note, "chord")
            pos = drum_position(token.drum_class or "snare") if ctx.is_drums else None
            if pos is not None:
                unp = _sub(note, "unpitched")
                _sub(unp, "display-step", pos.display_step)
                _sub(unp, "display-octave", str(pos.display_octave))
            else:
                step, alter, octave = spell_pitch(
                    (token.pitch_midi or 0) + ctx.written_shift, ctx.fifths
                )
                pitch = _sub(note, "pitch")
                _sub(pitch, "step", step)
                if alter:
                    _sub(pitch, "alter", str(alter))
                _sub(pitch, "octave", str(octave))
            _sub(note, "duration", str(_ticks(item.duration)))
            if pos is not None:
                _sub(note, "instrument", id=f"{ctx.part_id}-I{pos.midi}")
            _sub(note, "voice", str(voice))
            _sub(note, "type", kind)
            for _ in range(dots):
                _sub(note, "dot")
            if pos is None and not tab:
                step, alter, octave = spell_pitch(
                    (token.pitch_midi or 0) + ctx.written_shift, ctx.fifths
                )
                current = accidental_state.get((step, octave), ctx.key_alts[step])
                if alter != current:
                    _sub(note, "accidental", ACCIDENTAL_NAMES[alter])
                    accidental_state[(step, octave)] = alter
            if tuplet:
                tm = _sub(note, "time-modification")
                _sub(tm, "actual-notes", str(tuplet[0]))
                _sub(tm, "normal-notes", str(tuplet[1]))
            if pos is not None:
                _sub(note, "stem", "up" if voice == 1 else "down")
            if pos is not None and pos.notehead == "x":
                _sub(note, "notehead", "x", color=color)
            elif color:
                _sub(note, "notehead", "normal", color=color)
            _sub(note, "staff", str(staff))
            notations = _sub(note, "notations")
            if item.tie_stop:
                _sub(note, "tie", type="stop")
                _sub(notations, "tied", type="stop")
            if item.tie_start:
                _sub(note, "tie", type="start")
                _sub(notations, "tied", type="start")
            if tuplet and n_index == 0:
                if not tuplet_open:
                    _sub(notations, "tuplet", type="start", bracket="yes")
                    tuplet_open = True
                if not next_is_tuplet:
                    _sub(notations, "tuplet", type="stop")
                    tuplet_open = False
            if tab and token.tablature:
                technical = _sub(notations, "technical")
                _sub(technical, "string", str(token.tablature["string"]))
                _sub(technical, "fret", str(token.tablature["fret"]))
            if len(notations) == 0:
                note.remove(notations)

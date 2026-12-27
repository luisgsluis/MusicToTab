"""Modo arreglo (§7.1, §7.5, F3.11): genera un arreglo de piano tocable a partir del bajo.

Mano izquierda = línea de bajo (raíz); mano derecha = tríada diatónica del acorde inferido del
bajo en la tonalidad. Perfiles de dificultad (F3.12) controlan la densidad. El arreglo es una
decisión creativa, no una transcripción: se marca con procedencia propia y se guarda en una pista
distinta (F3.13).
"""

import uuid
from datetime import UTC, datetime

from music_schema import (
    Confidence,
    EventType,
    MusicalEvent,
    NotationInfo,
    Provenance,
    WrittenDuration,
)

MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11]
MINOR_STEPS = [0, 2, 3, 5, 7, 8, 10]
PC_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

ARRANGER = "arranger-fast"
ARRANGER_VERSION = "0.1.0"


def _tonic_pc(tonic: str | None) -> int:
    if not tonic:
        return 0
    return PC_NAMES.index(tonic) if tonic in PC_NAMES else 0


def diatonic_triad(root_pc: int, tonic_pc: int, mode: str) -> list[int]:
    """Clases de altura de la tríada del acorde con raíz `root_pc` en la tonalidad dada."""
    scale = MAJOR_STEPS if mode != "minor" else MINOR_STEPS
    scale_pcs = [(tonic_pc + s) % 12 for s in scale]
    if root_pc in scale_pcs:
        i = scale_pcs.index(root_pc)
        return [scale_pcs[i], scale_pcs[(i + 2) % 7], scale_pcs[(i + 4) % 7]]
    # nota cromática: tríada mayor por defecto
    return [root_pc, (root_pc + 4) % 12, (root_pc + 7) % 12]


def _voice_triad(pcs: list[int], low: int = 60, high: int = 79) -> list[int]:
    """Coloca las clases de altura como notas MIDI cercanas dentro de un rango de mano derecha."""
    notes: list[int] = []
    base = low
    for pc in pcs:
        m = base + ((pc - base) % 12)
        if m > high:
            m -= 12
        notes.append(m)
        base = m
    return sorted(notes)


def _event(track_id: str, etype: EventType, prov: Provenance, **kw) -> MusicalEvent:
    return MusicalEvent(
        id=f"arr_{uuid.uuid4().hex[:16]}", track_id=track_id, type=etype, provenance=prov, **kw
    )


def arrange_piano(
    bass_events: list[MusicalEvent],
    track_id: str,
    key: tuple[str, str] | None = None,
    difficulty: str = "intermediate",
    numerator: int = 4,
    tempo_bpm: float = 120.0,
) -> list[MusicalEvent]:
    """Genera eventos de piano (arreglo) a partir de los eventos de nota del bajo.

    difficulty: `basic` (un acorde en bloque por compás), `intermediate` (un acorde por nota de
    bajo) o `literal` (sigue cada nota de bajo con su duración).
    """
    tonic, mode = key or ("C", "major")
    tonic_pc = _tonic_pc(tonic)
    prov = Provenance(
        model=ARRANGER, model_version=ARRANGER_VERSION, generated_at=datetime.now(UTC)
    )

    notes = sorted(
        [e for e in bass_events if e.type == EventType.NOTE and e.pitch_midi is not None],
        key=lambda e: e.time_seconds,
    )
    events: list[MusicalEvent] = [
        _event(
            track_id,
            EventType.TEMPO,
            prov,
            time_seconds=notes[0].time_seconds if notes else 0.0,
            bpm=tempo_bpm,
            measure=1,
            beat=1.0,
        ),
        _event(
            track_id,
            EventType.TIME_SIGNATURE,
            prov,
            time_seconds=notes[0].time_seconds if notes else 0.0,
            numerator=numerator,
            denominator=4,
            measure=1,
            beat=1.0,
        ),
    ]
    if not notes:
        return events

    if difficulty == "basic":
        # un acorde por compás, tomando la primera nota de bajo de cada compás
        by_measure: dict[int, MusicalEvent] = {}
        for e in notes:
            by_measure.setdefault(e.measure or 1, e)
        selected = list(by_measure.values())
        dur_beats = float(numerator)
    else:
        selected = notes
        dur_beats = None  # se toma de cada nota

    conf = Confidence(pitch=0.5)  # confianza moderada: es una decisión de arreglo
    for e in selected:
        pitch_midi = e.pitch_midi
        if pitch_midi is None:
            # Defensa adicional ante eventos mal formados; `notes` ya los filtra, pero
            # MusicalEvent mantiene el campo opcional en su contrato público.
            continue
        root_pc = pitch_midi % 12
        triad_pcs = diatonic_triad(root_pc, tonic_pc, mode)
        rh_notes = _voice_triad(triad_pcs)
        note_dur_beats = (
            dur_beats
            if dur_beats is not None
            else (e.notation.duration_beats if e.notation and e.notation.duration_beats else 1.0)
        )
        dur_seconds = note_dur_beats * 60.0 / tempo_bpm
        written = _written(note_dur_beats)

        # Mano izquierda: raíz del bajo (voz 2 / clave de Fa la asigna el split de piano)
        lh_pitch = pitch_midi
        events.append(
            _event(
                track_id,
                EventType.NOTE,
                prov,
                time_seconds=e.time_seconds,
                duration_seconds=dur_seconds,
                measure=e.measure,
                beat=e.beat,
                pitch_midi=lh_pitch,
                velocity=70,
                confidence=conf,
                notation=NotationInfo(
                    voice=2, written_duration=written, duration_beats=note_dur_beats
                ),
            )
        )
        # Mano derecha: tríada (acorde) — en literal solo en las notas en tiempo fuerte
        emit_rh = difficulty != "literal" or (
            e.beat is not None and abs(e.beat - round(e.beat)) < 0.01
        )
        if emit_rh:
            for p in rh_notes:
                events.append(
                    _event(
                        track_id,
                        EventType.NOTE,
                        prov,
                        time_seconds=e.time_seconds,
                        duration_seconds=dur_seconds,
                        measure=e.measure,
                        beat=e.beat,
                        pitch_midi=p,
                        velocity=64,
                        confidence=conf,
                        notation=NotationInfo(
                            voice=1, written_duration=written, duration_beats=note_dur_beats
                        ),
                    )
                )
    events.sort(key=lambda e: (e.time_seconds, -(e.pitch_midi or 0)))
    return events


def _written(beats: float) -> WrittenDuration:
    table = [
        (4.0, WrittenDuration.WHOLE),
        (2.0, WrittenDuration.HALF),
        (1.0, WrittenDuration.QUARTER),
        (0.5, WrittenDuration.EIGHTH),
        (0.25, WrittenDuration.SIXTEENTH),
    ]
    return min(table, key=lambda t: abs(t[0] - beats))[1]

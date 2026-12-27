"""Limpieza de eventos brutos antes de cuantizar (§5.1, §6.5).

Trabaja sobre diccionarios (salida de `RawInferenceResult.to_dict()`) para no depender de
las librerías de audio. Notas: `onset, offset, pitch_midi, velocity, *_confidence`.
Golpes: `onset, drum_class, velocity, confidence`.
"""

from typing import Any

Note = dict[str, Any]
Hit = dict[str, Any]


def clean_notes(
    notes: list[Note],
    min_duration: float = 0.05,
    min_confidence: float = 0.2,
    merge_gap: float = 0.04,
    monophonic: bool = True,
    rearticulation_confidence: float = 0.3,
    short_note_duration: float | None = None,
    short_note_confidence: float = 0.0,
) -> list[Note]:
    """Elimina notas espurias, fusiona cortes de pYIN y recorta solapamientos.

    Dos notas contiguas del mismo tono se fusionan solo si la segunda no tiene un ataque
    claro (`onset_confidence` bajo): así se curan los huecos del seguidor de f0 sin borrar
    las repeticiones reales de una misma nota.
    """
    kept = [
        dict(n)
        for n in sorted(notes, key=lambda n: (n["onset"], n["pitch_midi"]))
        if (n["offset"] - n["onset"]) >= min_duration
        and n.get("pitch_confidence", 1.0) >= min_confidence
        and not (
            short_note_duration is not None
            and (n["offset"] - n["onset"]) < short_note_duration
            and n.get("pitch_confidence", 1.0) < short_note_confidence
        )
    ]

    merged: list[Note] = []
    last_by_pitch: dict[int, Note] = {}
    for n in kept:
        pitch = int(n["pitch_midi"])
        prev = last_by_pitch.get(pitch)
        if prev is not None:
            weak_attack = n.get("onset_confidence", 0.0) < rearticulation_confidence
            if weak_attack and n["onset"] - prev["offset"] <= merge_gap:
                prev["offset"] = max(prev["offset"], n["offset"])
                for key in ("pitch_confidence", "duration_confidence"):
                    if key in prev and key in n:
                        prev[key] = round((prev[key] + n[key]) / 2, 3)
                continue
        merged.append(n)
        last_by_pitch[pitch] = n

    merged.sort(key=lambda n: (n["onset"], n["pitch_midi"]))

    if not monophonic:
        return merged

    result: list[Note] = []
    for i, n in enumerate(merged):
        if i + 1 < len(merged):
            nxt = merged[i + 1]
            if n["offset"] > nxt["onset"]:
                n["offset"] = nxt["onset"]
        if n["offset"] - n["onset"] >= min_duration:
            result.append(n)
    return result


def clean_hits(
    hits: list[Hit], min_confidence: float = 0.2, dedupe_window: float = 0.03
) -> list[Hit]:
    """Quita golpes de baja confianza y duplicados de la misma clase casi simultáneos."""
    ordered = sorted(
        (dict(h) for h in hits if h.get("confidence", 1.0) >= min_confidence),
        key=lambda h: h["onset"],
    )
    result: list[Hit] = []
    last_by_class: dict[str, Hit] = {}
    for h in ordered:
        prev = last_by_class.get(h["drum_class"])
        if prev is not None and h["onset"] - prev["onset"] <= dedupe_window:
            if h.get("confidence", 0) > prev.get("confidence", 0):
                result[result.index(prev)] = h
                last_by_class[h["drum_class"]] = h
            continue
        result.append(h)
        last_by_class[h["drum_class"]] = h
    return result

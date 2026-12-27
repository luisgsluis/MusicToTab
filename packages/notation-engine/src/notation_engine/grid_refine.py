"""Ajuste de la rejilla de pulsos a las notas transcritas.

El detector de pulsos trabaja sobre el audio y deja tres defectos que arruinan la partitura: pulsos
con unas decenas de milisegundos de retraso o temblor, el tempo al doble del que escribiría un
músico y el compás empezado en otro pulso. Con las notas delante se corrigen los tres.
"""

from collections.abc import Sequence
from typing import Any

import numpy as np

from notation_engine.quantize import BeatGrid

SMOOTH_BEATS = 8  # pulsos a cada lado que deciden la posición de uno
PHASE_WINDOW = 0.2  # pulsos: ataques que se consideran «en el pulso»
DOUBLE_MIN_BPM = 120.0  # por debajo nunca se reduce a la mitad
LOW_PITCH = 52
SNARE_PERIOD_WEIGHT = 0.15

Note = dict[str, Any]


def _local_fit(values: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Recta local por mínimos cuadrados alrededor de cada punto."""
    n = len(values)
    index = np.arange(n, dtype=float)
    out = values.astype(float).copy()
    for i in range(n):
        lo, hi = max(0, i - SMOOTH_BEATS), min(n, i + SMOOTH_BEATS + 1)
        w = np.ones(hi - lo) if weights is None else weights[lo:hi]
        if hi - lo < 4 or np.count_nonzero(w) < 4:
            continue
        slope, base = np.polyfit(index[lo:hi] - i, values[lo:hi], 1, w=np.sqrt(w))
        # Un cambio brusco de tempo no se alisa: ahí manda el pulso detectado.
        if abs(base - values[i]) < 0.12 * abs(slope):
            out[i] = base
    return out


def _align(beats: np.ndarray, onsets: np.ndarray) -> np.ndarray:
    """Lleva cada pulso a donde de verdad atacan las notas de su entorno."""
    index = np.arange(len(beats), dtype=float)
    inside = onsets[(onsets >= beats[0] - 0.1) & (onsets <= beats[-1])]
    if len(inside) < 16:
        return beats
    period = float(np.median(np.diff(beats)))
    position = np.interp(inside, beats, index)
    nearest = np.round(position).astype(int)
    offset = inside - beats[nearest]
    near = np.abs(offset) <= PHASE_WINDOW * period
    offset, nearest = offset[near], nearest[near]
    if len(offset) < 16:
        return beats
    shift = np.zeros(len(beats))
    for i in range(len(beats)):
        around = np.abs(nearest - i) <= 2 * SMOOTH_BEATS
        shift[i] = np.median(offset[around]) if np.count_nonzero(around) >= 5 else np.nan
    known = ~np.isnan(shift)
    if not known.any():
        return beats
    return beats + np.interp(index, index[known], shift[known])


def off_beat_ratio(onsets: np.ndarray, beats: np.ndarray) -> float:
    """Proporción de ataques que no caen en el pulso (rejilla de cuarto de pulso)."""
    grouped = np.unique(np.round(onsets / 0.03).astype(int)) * 0.03
    grouped = grouped[(grouped >= beats[0]) & (grouped < beats[-1])]
    if not len(grouped):
        return 1.0
    position = np.interp(grouped, beats, np.arange(len(beats)))
    return float(np.mean(np.round(position * 4) % 4 != 0))


def is_double_tempo(beats: np.ndarray, onsets: np.ndarray, snares: Sequence[float] = ()) -> bool:
    """¿El pulso detectado es en realidad la corchea?

    En canciones bien medidas al menos cuatro de cada diez ataques caen fuera del pulso (POP909); si
    casi todo va en el pulso y el tempo es alto, se está contando en corcheas. La caja ayuda: en los
    pulsos dos y cuatro confirma el tempo, una vez cada cuatro pulsos lo desmiente.
    """
    bpm = 60.0 / float(np.median(np.diff(beats)))
    if bpm < DOUBLE_MIN_BPM or len(onsets) < 16:
        return False
    limit = 0.24 + (bpm - DOUBLE_MIN_BPM) * 0.006
    hits = np.asarray(snares, dtype=float)
    hits = hits[(hits >= beats[0]) & (hits <= beats[-1])]
    if len(hits) >= 16:
        phase = np.round(np.interp(hits, beats, np.arange(len(beats)))).astype(int) % 4
        share = np.bincount(phase, minlength=4) / len(hits)
        if share.max() > 0.7:
            limit += SNARE_PERIOD_WEIGHT
        elif max(share[0] + share[2], share[1] + share[3]) > 0.8:
            limit -= SNARE_PERIOD_WEIGHT
    return off_beat_ratio(onsets, beats) < limit


def _beat_chroma(beats: np.ndarray, notes: Sequence[Note]) -> np.ndarray:
    chroma = np.zeros((len(beats), 12))
    index = np.arange(len(beats), dtype=float)
    for note in notes:
        start, end = np.interp([note["onset"], note["offset"]], beats, index)
        for k in range(int(start), min(len(beats) - 1, int(end)) + 1):
            chroma[k, note["pitch_midi"] % 12] += max(0.0, min(end, k + 1) - max(start, k))
    return chroma


def downbeat_phase(beats: np.ndarray, notes: Sequence[Note], numerator: int) -> int | None:
    """Pulso en el que empieza el compás: donde cambia la armonía y atacan los graves largos."""
    if len(beats) < numerator * 4 or len(notes) < 16:
        return None
    chroma = _beat_chroma(beats, notes)
    norm = np.linalg.norm(chroma, axis=1) + 1e-9
    change = np.zeros(len(beats))
    for k in range(2, len(beats) - 1):
        before, after = chroma[k - 2 : k].sum(0), chroma[k : k + 2].sum(0)
        size = np.linalg.norm(before) * np.linalg.norm(after)
        if size > 1e-6 and norm[k] > 1e-6:
            change[k] = 1.0 - float(before @ after) / size
    bass = np.zeros(len(beats))
    index = np.arange(len(beats), dtype=float)
    for note in notes:
        if note["pitch_midi"] > LOW_PITCH:
            continue
        position = float(np.interp(note["onset"], beats, index))
        k = round(position)
        if abs(position - k) < 0.15:
            length = float(np.interp(note["offset"], beats, index)) - position
            bass[k] = max(bass[k], min(length, numerator))
    scores = [
        float(change[p::numerator].mean() + 0.15 * bass[p::numerator].mean())
        for p in range(numerator)
    ]
    order = sorted(range(numerator), key=lambda p: scores[p], reverse=True)
    if scores[order[0]] < 1.08 * scores[order[1]]:
        return None  # empate: no hay motivo para corregir al detector
    return order[0]


def refine_grid(
    grid: BeatGrid,
    notes: Sequence[Note],
    snares: Sequence[float] = (),
    tempo: str = "auto",
) -> BeatGrid:
    """Rejilla ajustada a las notas. `tempo`: auto, keep (el detectado) o half (la mitad)."""
    beats = np.asarray(grid.beats, dtype=float)
    if len(beats) < 8 or not len(notes):
        return grid
    onsets = np.array(sorted(n["onset"] for n in notes), dtype=float)
    beats = _align(_local_fit(beats), np.sort(np.concatenate([onsets, np.asarray(snares)])))
    beats = np.maximum.accumulate(_local_fit(beats))
    starts = {int(np.argmin(np.abs(np.asarray(grid.beats) - d))) for d in grid.downbeats}
    first = min(starts) if starts else 0
    phase = first % grid.numerator
    if tempo == "half" or (tempo == "auto" and is_double_tempo(beats, onsets, snares)):
        candidates = [beats[p::2] for p in (0, 1)]
        # El pulso que se queda es el que comparten los principios de compás y los graves.
        found = [downbeat_phase(beats, notes, 2), phase % 2]
        keep = next(p for p in found if p is not None)
        beats, phase = candidates[keep], (phase - keep) // 2 % grid.numerator
    better = downbeat_phase(beats, notes, grid.numerator)
    if better is not None:
        phase = better
    bpm = 60.0 / float(np.median(np.diff(beats)))
    return BeatGrid(
        beats=[round(float(b), 4) for b in beats],
        downbeats=[round(float(b), 4) for b in beats[phase :: grid.numerator]],
        tempo_bpm=round(bpm, 2),
        numerator=grid.numerator,
        denominator=grid.denominator,
    )


def fuse_repeated_bass(notes: Sequence[Note], grid: BeatGrid) -> list[Note]:
    """Une los graves troceados: una nota mantenida que el modelo devuelve como muchas seguidas.

    Se conservan las repeticiones a partir de la corchea, que son las que alguien toca.
    """
    shortest = 0.4 * grid.beat_period
    out: list[Note] = []
    last: dict[int, tuple[Note, float]] = {}
    for note in sorted(notes, key=lambda n: (n["onset"], n["pitch_midi"])):
        pitch = note["pitch_midi"]
        held = last.get(pitch)
        if held is not None and pitch <= LOW_PITCH:
            kept, end = held
            if note["onset"] - kept["onset"] < shortest and note["onset"] - end < 0.12:
                kept["offset"] = max(kept["offset"], note["offset"])
                kept["velocity"] = max(kept.get("velocity", 80), note.get("velocity", 80))
                last[pitch] = (kept, kept["offset"])
                continue
        copy = dict(note)
        out.append(copy)
        last[pitch] = (copy, copy["offset"])
    return out

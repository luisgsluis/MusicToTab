"""Generador de canciones sintéticas con anotaciones de referencia.

Sirve como fixture determinista para tests unitarios, de integración y de evaluación
(tests/fixtures, §12.3) sin depender de audio con derechos.
"""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.signal import butter, sosfilt

DEFAULT_BASS_PATTERN = [40, 40, 45, 45, 47, 47, 43, 43]  # E1 E1 A1 A1 B1 B1 G1 G1 (dos compases)


@dataclass
class SynthAnnotations:
    bpm: float
    sr: int
    beats: list[float] = field(default_factory=list)
    downbeats: list[float] = field(default_factory=list)
    bass_notes: list[tuple[float, float, int]] = field(default_factory=list)  # onset, offset, midi
    hits: list[tuple[float, str]] = field(default_factory=list)  # onset, clase

    def to_dict(self) -> dict[str, Any]:
        return {
            "bpm": self.bpm,
            "sr": self.sr,
            "beats": self.beats,
            "downbeats": self.downbeats,
            "bass_notes": self.bass_notes,
            "hits": self.hits,
        }


def _bandpass(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    sos = butter(4, [lo, hi], btype="band", fs=sr, output="sos")
    return sosfilt(sos, x)


def _highpass(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    sos = butter(4, cutoff, btype="high", fs=sr, output="sos")
    return sosfilt(sos, x)


def _bass_note(midi: int, duration: float, sr: int) -> np.ndarray:
    n = int(duration * sr)
    t = np.arange(n) / sr
    f = 440.0 * 2 ** ((midi - 69) / 12)
    env = np.exp(-t * 2.5) * (1 - np.exp(-t * 400))
    tone = np.zeros(n)
    for k, amp in ((1, 1.0), (2, 0.5), (3, 0.3), (4, 0.15)):
        tone += amp * np.sin(2 * np.pi * f * k * t)
    return tone * env * 0.45


def _kick(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.25 * sr)
    t = np.arange(n) / sr
    freq = 45 + 80 * np.exp(-t * 35)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    return np.sin(phase) * np.exp(-t * 14) * 0.9


def _snare(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.2 * sr)
    t = np.arange(n) / sr
    noise = _bandpass(rng.standard_normal(n), sr, 180, 5000) * np.exp(-t * 22)
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30)
    return (0.8 * noise + 0.5 * body) * 0.7


def _hihat(sr: int, rng: np.random.Generator, open_hat: bool = False) -> np.ndarray:
    n = int((0.35 if open_hat else 0.06) * sr)
    t = np.arange(n) / sr
    decay = 9 if open_hat else 60
    return _highpass(rng.standard_normal(n), sr, 6000) * np.exp(-t * decay) * 0.35


def _add(buf: np.ndarray, start: int, sig: np.ndarray) -> None:
    end = min(buf.size, start + sig.size)
    if end > start:
        buf[start:end] += sig[: end - start]


def synth_song(
    bpm: float = 120.0,
    bars: int = 4,
    sr: int = 22050,
    bass_pattern: list[int] | None = None,
    seed: int = 0,
    with_open_hat: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, SynthAnnotations]:
    """Devuelve (mezcla, solo_bajo, solo_batería, anotaciones), todo mono float32 en [-1, 1]."""
    rng = np.random.default_rng(seed)
    pattern = bass_pattern or DEFAULT_BASS_PATTERN
    beat = 60.0 / bpm
    total = int((bars * 4 * beat + 1.0) * sr)
    bass = np.zeros(total)
    drums = np.zeros(total)
    ann = SynthAnnotations(bpm=bpm, sr=sr)

    kick_sig, snare_sig = _kick(sr, rng), _snare(sr, rng)
    hat_closed, hat_open = _hihat(sr, rng), _hihat(sr, rng, open_hat=True)

    beat_index = 0
    for bar in range(bars):
        for b in range(4):
            t = (bar * 4 + b) * beat
            start = int(t * sr)
            ann.beats.append(round(t, 4))
            if b == 0:
                ann.downbeats.append(round(t, 4))
            midi = pattern[beat_index % len(pattern)]
            _add(bass, start, _bass_note(midi, beat * 0.9, sr))
            ann.bass_notes.append((round(t, 4), round(t + beat * 0.9, 4), midi))
            if b in (0, 2):
                _add(drums, start, kick_sig)
                ann.hits.append((round(t, 4), "kick"))
            else:
                _add(drums, start, snare_sig)
                ann.hits.append((round(t, 4), "snare"))
            for sub in (0.0, 0.5):
                ts = t + sub * beat
                is_open = with_open_hat and b == 3 and sub == 0.5
                _add(drums, int(ts * sr), hat_open if is_open else hat_closed)
                ann.hits.append((round(ts, 4), "hihat_open" if is_open else "hihat_closed"))
            beat_index += 1

    mix = bass + 0.8 * drums
    scale = 0.8 / max(1e-6, np.max(np.abs(mix)))
    return (
        (mix * scale).astype(np.float32),
        (bass * scale).astype(np.float32),
        (0.8 * drums * scale).astype(np.float32),
        ann,
    )

"""Rejilla musical: pulsos, downbeats, tempo y compás (§5.1, decisión D-08: librosa)."""

from dataclasses import dataclass, field
from importlib.metadata import version
from typing import Any

import librosa
import numpy as np

from model_adapters.audio import to_mono

MODEL_NAME = "librosa-beat"
MODEL_VERSION = version("librosa")


@dataclass
class RhythmAnalysis:
    tempo_bpm: float
    beats: list[float] = field(default_factory=list)
    downbeats: list[float] = field(default_factory=list)
    numerator: int = 4
    denominator: int = 4
    beat_confidence: float = 0.0
    model_name: str = MODEL_NAME
    model_version: str = MODEL_VERSION

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RhythmAnalysis":
        return cls(**data)


def analyze_rhythm(
    y: np.ndarray,
    sr: int,
    hop_length: int = 512,
    percussive: np.ndarray | None = None,
    numerator: int = 4,
    start_bpm: float = 120.0,
) -> RhythmAnalysis:
    """Beat tracking sobre la señal (preferiblemente el stem de batería) y fase de downbeat.

    El compás se asume 4/4 en el MVP (§7.4, limitación documentada); la fase del downbeat se
    elige maximizando la energía de onset —con énfasis en graves, donde vive el bombo— sobre
    los pulsos candidatos.
    """
    source = np.asarray(to_mono(percussive if percussive is not None else y), dtype=np.float32)
    if source.size < hop_length * 4 or not np.any(np.abs(source) > 1e-4):
        return RhythmAnalysis(tempo_bpm=0.0, numerator=numerator)

    onset_env = librosa.onset.onset_strength(y=source, sr=sr, hop_length=hop_length)
    if not np.any(onset_env > 0):
        return RhythmAnalysis(tempo_bpm=0.0, numerator=numerator)

    tempo_est, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop_length,
        start_bpm=start_bpm,
        units="frames",
    )
    beat_frames = np.asarray(beat_frames, dtype=int)
    beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_length)
    tempo = float(np.atleast_1d(tempo_est)[0])
    if beats.size < 2:
        return RhythmAnalysis(tempo_bpm=round(tempo, 2), numerator=numerator)

    intervals = np.diff(beats)
    if beats.size >= 4:
        # Pendiente por mínimos cuadrados: inmune a la cuantización del hop (la mediana del
        # intervalo sesga el tempo cuando los pulsos alternan entre n y n+1 frames).
        slope = float(np.polyfit(np.arange(beats.size), beats, 1)[0])
        tempo = 60.0 / slope
    else:
        tempo = float(60.0 / np.median(intervals))
    consistency = float(1.0 - np.clip(np.std(intervals) / (np.mean(intervals) + 1e-9), 0, 1))

    low_env = librosa.onset.onset_strength(y=source, sr=sr, hop_length=hop_length, fmax=160.0)
    scores: list[float] = []
    for phase in range(numerator):
        idx = beat_frames[phase::numerator]
        idx = idx[idx < onset_env.size]
        if idx.size == 0:
            scores.append(-np.inf)
            continue
        scores.append(float(onset_env[idx].mean() + 1.5 * low_env[idx].mean()))
    phase = int(np.argmax(scores))
    downbeats = beats[phase::numerator]

    return RhythmAnalysis(
        tempo_bpm=round(tempo, 2),
        beats=[round(float(b), 4) for b in beats],
        downbeats=[round(float(b), 4) for b in downbeats],
        numerator=numerator,
        denominator=4,
        beat_confidence=round(consistency, 3),
    )

"""Tonalidad y afinación global (§5.1)."""

from dataclasses import dataclass
from typing import Any

import librosa
import numpy as np

from model_adapters.audio import to_mono

KEY_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Perfiles de Krumhansl-Kessler
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class KeyEstimate:
    tonic: str
    mode: str
    confidence: float
    tuning_cents: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def estimate_tuning_cents(y: np.ndarray, sr: int) -> float:
    mono = np.asarray(to_mono(y), dtype=np.float32)
    if mono.size < sr // 2:
        return 0.0
    return float(librosa.estimate_tuning(y=mono, sr=sr)) * 100.0


def estimate_key(y: np.ndarray, sr: int) -> KeyEstimate:
    """Correlación del cromagrama medio con los 24 perfiles mayor/menor."""
    mono = np.asarray(to_mono(y), dtype=np.float32)
    if mono.size < sr // 2 or not np.any(np.abs(mono) > 1e-4):
        return KeyEstimate("C", "major", 0.0)
    chroma = librosa.feature.chroma_cqt(y=mono, sr=sr).mean(axis=1)
    if not np.any(chroma > 0):
        return KeyEstimate("C", "major", 0.0)

    candidates: list[tuple[float, str, str]] = []
    for i in range(12):
        for profile, mode in ((MAJOR_PROFILE, "major"), (MINOR_PROFILE, "minor")):
            r = float(np.corrcoef(np.roll(profile, i), chroma)[0, 1])
            candidates.append((r if np.isfinite(r) else -1.0, KEY_NAMES[i], mode))
    candidates.sort(reverse=True)
    best, second = candidates[0], candidates[1]
    confidence = float(np.clip((best[0] - second[0]) * 4.0, 0.0, 1.0))
    return KeyEstimate(
        tonic=best[1],
        mode=best[2],
        confidence=round(confidence, 3),
        tuning_cents=round(estimate_tuning_cents(mono, sr), 1),
    )

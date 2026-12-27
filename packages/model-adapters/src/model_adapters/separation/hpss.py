"""Separador «rápido» basado en HPSS y filtrado (perfil `fast`, modelos pequeños §11.2).

No es un modelo neuronal: produce stems aproximados (batería = componente percusiva,
bajo = componente armónica < 220 Hz, voz = banda media, resto = lo demás) suficientes para
validar la canalización en CPU. El perfil `quality` (BS-RoFormer) lo sustituye sin cambiar el
contrato de salida (§5.1).
"""

from typing import Any

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from model_adapters.audio import rms, to_mono
from model_adapters.base import StemSet


def _lowpass(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    sos = butter(6, cutoff, btype="low", fs=sr, output="sos")
    return sosfiltfilt(sos, x)


def _bandpass(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    sos = butter(4, [lo, hi], btype="band", fs=sr, output="sos")
    return sosfiltfilt(sos, x)


class HpssSeparator:
    model_name = "hpss-fast"
    model_version = "0.1.0"
    profile = "fast"
    stem_names = ("vocals", "drums", "bass", "other")

    def __init__(self, bass_cutoff_hz: float = 220.0, margin: float = 2.0):
        self.bass_cutoff_hz = bass_cutoff_hz
        self.margin = margin

    def separate(
        self, audio: np.ndarray, sr: int, options: dict[str, Any] | None = None
    ) -> StemSet:
        mono = np.asarray(to_mono(audio), dtype=np.float32)
        harmonic, percussive = librosa.effects.hpss(mono, margin=self.margin)
        bass = _lowpass(harmonic, sr, self.bass_cutoff_hz)
        rest = harmonic - bass
        vocals = _bandpass(rest, sr, 300.0, min(3500.0, sr / 2 - 100))
        other = rest - vocals

        stems = {
            "vocals": vocals.astype(np.float32)[None, :],
            "drums": percussive.astype(np.float32)[None, :],
            "bass": bass.astype(np.float32)[None, :],
            "other": other.astype(np.float32)[None, :],
        }
        total = sum(rms(s) ** 2 for s in stems.values()) + 1e-12
        metrics = {
            name: {"rms": rms(s), "energy_ratio": float(rms(s) ** 2 / total)}
            for name, s in stems.items()
        }
        return StemSet(
            model_name=self.model_name,
            model_version=self.model_version,
            sr=sr,
            stems=stems,
            metrics=metrics,
        )

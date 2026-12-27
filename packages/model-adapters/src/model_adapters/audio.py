"""Utilidades de audio: carga, normalización de loudness, forma de onda y calidad (§5.1)."""

from pathlib import Path
from typing import Any

import librosa
import numpy as np
import soundfile as sf

EPS = 1e-9


def load_audio(
    path: Path | str, target_sr: int | None = None, mono: bool = False
) -> tuple[np.ndarray, int]:
    """Devuelve (audio de forma (canales, muestras) float32, sample_rate).

    libsndfile ≥ 1.1 decodifica MP3, WAV y FLAC sin necesidad de FFmpeg.
    """
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    y = np.ascontiguousarray(data.T)
    if mono:
        y = to_mono(y)[None, :]
    if target_sr is not None and target_sr != sr:
        y = resample(y, sr, target_sr)
        sr = target_sr
    return y, int(sr)


def save_wav(path: Path | str, y: np.ndarray, sr: int, subtype: str = "PCM_16") -> None:
    data = y.T if y.ndim == 2 else y
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(data, dtype=np.float32), sr, subtype=subtype)


def save_ogg(path: Path | str, y: np.ndarray, sr: int) -> None:
    data = y.T if y.ndim == 2 else y
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(data, dtype=np.float32), sr, format="OGG", subtype="VORBIS")


def save_flac(path: Path | str, y: np.ndarray, sr: int) -> None:
    """FLAC comprimido para previews. A diferencia del codificador OGG Vorbis de libsndfile,
    el de FLAC es rápido y estable en audio largo (el Vorbis se cuelga en Windows)."""
    data = y.T if y.ndim == 2 else y
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(data, dtype=np.float32), sr, format="FLAC", subtype="PCM_16")


def to_mono(y: np.ndarray) -> np.ndarray:
    if y.ndim == 1:
        return y
    return np.mean(y, axis=0)


def resample(y: np.ndarray, sr: int, target_sr: int) -> np.ndarray:
    if sr == target_sr:
        return y
    return librosa.resample(np.asarray(y, dtype=np.float32), orig_sr=sr, target_sr=target_sr)


def rms(y: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(y)) + EPS))


def peak(y: np.ndarray) -> float:
    return float(np.max(np.abs(y))) if y.size else 0.0


def integrated_lufs(y: np.ndarray, sr: int) -> float | None:
    """Loudness integrada (ITU-R BS.1770) o None si el audio es demasiado corto."""
    try:
        import pyloudnorm as pyln
    except ImportError:  # pragma: no cover
        return None
    data = y.T if y.ndim == 2 else y
    if data.shape[0] < int(0.5 * sr):
        return None
    try:
        value = float(pyln.Meter(sr).integrated_loudness(np.asarray(data, dtype=np.float64)))
    except ValueError:
        return None
    return value if np.isfinite(value) else None


def normalize_loudness(
    y: np.ndarray, sr: int, target_lufs: float = -14.0, peak_ceiling: float = 0.98
) -> tuple[np.ndarray, dict[str, Any]]:
    """Normaliza a loudness objetivo con límite de pico; si no hay medida LUFS, usa RMS."""
    measured = integrated_lufs(y, sr)
    if measured is not None:
        gain_db = target_lufs - measured
    else:
        current_rms_db = 20 * np.log10(rms(y) + EPS)
        gain_db = -18.0 - current_rms_db
    gain = float(10 ** (gain_db / 20))
    out = y * gain
    p = peak(out)
    if p > peak_ceiling:
        out = out * (peak_ceiling / p)
        gain_db += 20 * np.log10(peak_ceiling / p)
    return out.astype(np.float32), {
        "measured_lufs": measured,
        "target_lufs": target_lufs,
        "gain_db": float(gain_db),
    }


def waveform_peaks(y: np.ndarray, n_points: int = 1000) -> list[float]:
    """Picos absolutos por bloque para dibujar la forma de onda en el frontend."""
    mono = np.abs(to_mono(y))
    if mono.size == 0:
        return []
    n_points = max(1, min(n_points, mono.size))
    blocks = np.array_split(mono, n_points)
    return [round(float(b.max()), 4) for b in blocks]


def quality_report(y: np.ndarray, sr: int) -> dict[str, Any]:
    mono = to_mono(y)
    abs_y = np.abs(mono)
    frame = max(1, int(0.05 * sr))
    n_frames = max(1, mono.size // frame)
    frames = mono[: n_frames * frame].reshape(n_frames, frame)
    frame_rms = np.sqrt(np.mean(frames**2, axis=1) + EPS)
    silence_ratio = float(np.mean(frame_rms < 1e-3))
    return {
        "clipping_ratio": float(np.mean(abs_y >= 0.999)),
        "rms_db": float(20 * np.log10(rms(mono) + EPS)),
        "peak_db": float(20 * np.log10(peak(mono) + EPS)),
        "silence_ratio": silence_ratio,
        "dc_offset": float(np.mean(mono)),
        "has_signal": bool(silence_ratio < 0.98 and peak(mono) > 1e-3),
    }

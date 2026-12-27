"""Transcriptor de batería por onsets multibanda (perfil `fast`, §7.4).

Cada clase tiene su propio detector de onsets sobre la señal filtrada a su banda
(bombo: graves; caja: medios; charles: agudos), de modo que los golpes simultáneos se
detectan de forma natural. Clases: kick, snare, hihat_closed, hihat_open. Toms y platos
quedan para modelos neuronales del perfil `quality`, que comparten la misma interfaz.
"""

from typing import Any

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from model_adapters.audio import resample, to_mono
from model_adapters.base import RawHit, RawInferenceResult

BANDS: dict[str, tuple[float, float]] = {
    "kick": (20.0, 130.0),
    "snare": (130.0, 5000.0),
    "hihat": (5000.0, 16000.0),
}


def _band_filter(y: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    nyq = sr / 2.0
    hi = min(hi, nyq * 0.95)
    if lo <= 20.0:
        sos = butter(4, hi, btype="low", fs=sr, output="sos")
    elif hi >= nyq * 0.95:
        sos = butter(4, lo, btype="high", fs=sr, output="sos")
    else:
        sos = butter(4, [lo, hi], btype="band", fs=sr, output="sos")
    return sosfiltfilt(sos, y).astype(np.float32)


class OnsetDrumTranscriber:
    model_name = "onset-bands-drums"
    profile = "fast"
    device = "cpu"
    weights_sha256 = None
    model_version = "0.2.0"

    def __init__(
        self,
        hop_length: int = 256,
        window_seconds: float = 0.06,
        onset_delta: float = 0.12,
        relative_threshold: float = 0.3,
        open_hat_ratio: float = 0.35,
        work_sr: int = 22050,
    ):
        self.hop_length = hop_length
        self.window_seconds = window_seconds
        self.onset_delta = onset_delta
        self.relative_threshold = relative_threshold
        self.open_hat_ratio = open_hat_ratio
        self.work_sr = work_sr

    def supports(self, instrument: str) -> bool:
        return instrument == "drums"

    def infer(
        self,
        audio: np.ndarray,
        sr: int,
        segment: tuple[float, float] | None = None,
        options: dict[str, Any] | None = None,
    ) -> RawInferenceResult:
        options = options or {}
        y = np.asarray(to_mono(audio), dtype=np.float32)
        offset = 0.0
        if segment is not None:
            start, end = segment
            y = y[int(start * sr) : int(end * sr)]
            offset = float(start)
        if sr > self.work_sr:
            y = resample(y, sr, self.work_sr)
            sr = self.work_sr
        result = RawInferenceResult(self.model_name, self.model_version, "drums")
        if y.size < sr // 4 or not np.any(np.abs(y) > 1e-4):
            result.diagnostics["reason"] = "too_short_or_silent"
            return result

        hop = self.hop_length
        win = int(self.window_seconds * sr)
        late_win = int(0.2 * sr)
        delta = float(options.get("onset_delta", self.onset_delta))
        wait = max(1, int(0.03 * sr / hop))
        global_peak = float(np.max(np.abs(y))) + 1e-9

        candidates: list[tuple[str, float, float, float, float]] = []
        for band, (lo, hi) in BANDS.items():
            sig = _band_filter(y, sr, lo, hi)
            env = librosa.onset.onset_strength(y=sig, sr=sr, hop_length=hop)
            if not np.any(env > 0):
                continue
            env_norm = env / (env.max() + 1e-9)
            frames = librosa.onset.onset_detect(
                onset_envelope=env,
                sr=sr,
                hop_length=hop,
                units="frames",
                backtrack=False,
                delta=delta,
                wait=wait,
            )
            for f in np.asarray(frames, dtype=int):
                t = float(librosa.frames_to_time(f, sr=sr, hop_length=hop))
                i0 = int(t * sr)
                seg = sig[i0 : i0 + win]
                if seg.size < 32:
                    continue
                amp = float(np.max(np.abs(seg)))
                late = sig[i0 + win : i0 + late_win]
                late_energy = float(np.sum(late**2)) if late.size else 0.0
                early_energy = float(np.sum(seg**2)) + 1e-12
                candidates.append(
                    (
                        band,
                        t,
                        amp,
                        float(env_norm[min(f, env_norm.size - 1)]),
                        late_energy / early_energy,
                    )
                )

        amp_max = {
            band: max((c[2] for c in candidates if c[0] == band), default=1e-9) + 1e-9
            for band in BANDS
        }
        hits: list[RawHit] = []
        for band, t, amp, strength, late_ratio in candidates:
            relative = amp / amp_max[band]
            if relative < self.relative_threshold:
                continue
            drum_class = band
            if band == "hihat":
                drum_class = "hihat_open" if late_ratio >= self.open_hat_ratio else "hihat_closed"
            hits.append(
                RawHit(
                    onset=round(t + offset, 4),
                    drum_class=drum_class,
                    velocity=int(np.clip(30 + 97 * amp / global_peak, 1, 127)),
                    confidence=round(float(np.clip(0.5 * strength + 0.5 * relative, 0, 1)), 3),
                )
            )
        hits.sort(key=lambda h: h.onset)
        result.hits = hits
        result.diagnostics = {"n_candidates": len(candidates), "n_hits": len(hits)}
        return result

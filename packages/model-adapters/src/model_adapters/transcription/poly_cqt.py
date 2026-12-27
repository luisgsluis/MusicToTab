"""Transcriptor polifónico por CQT + seguimiento de picos (perfil `fast`).

F3.2 (guitarra) y F3.9 (piano).

No es un modelo neuronal: estima varias alturas por trama a partir de la Transformada Q Constante
(una banda por semitono), aplica un umbral relativo y de armónicos, y agrupa tramas contiguas de la
misma altura en notas. Es un placeholder razonable en CPU; los modelos del perfil `quality`
(p. ej. MT3) se conectan con el mismo contrato (§6.4).
"""

from typing import Any

import librosa
import numpy as np

from model_adapters.audio import resample, to_mono
from model_adapters.base import RawInferenceResult, RawNote


class CqtPolyTranscriber:
    profile = "fast"
    device = "cpu"
    weights_sha256 = None
    def __init__(
        self,
        instrument: str,
        fmin_note: str = "C2",
        n_octaves: int = 5,
        hop_length: int = 512,
        work_sr: int = 22050,
        rel_threshold: float = 0.18,
        min_note_seconds: float = 0.06,
        max_polyphony: int = 6,
    ):
        self.model_name = f"cqt-poly-{instrument}"
        self.model_version = "0.1.0"
        self.instrument = instrument
        self.fmin = librosa.note_to_hz(fmin_note)
        self.fmin_midi = int(round(librosa.note_to_midi(fmin_note)))
        self.n_bins = 12 * n_octaves
        self.hop_length = hop_length
        self.work_sr = work_sr
        self.rel_threshold = rel_threshold
        self.min_note_seconds = min_note_seconds
        self.max_polyphony = max_polyphony

    def supports(self, instrument: str) -> bool:
        return instrument == self.instrument

    def infer(
        self,
        audio: np.ndarray,
        sr: int,
        segment: tuple[float, float] | None = None,
        options: dict[str, Any] | None = None,
    ) -> RawInferenceResult:
        y = np.asarray(to_mono(audio), dtype=np.float32)
        offset = 0.0
        if segment is not None:
            start, end = segment
            y = y[int(start * sr) : int(end * sr)]
            offset = float(start)
        if sr > self.work_sr:
            y = resample(y, sr, self.work_sr)
            sr = self.work_sr
        result = RawInferenceResult(self.model_name, self.model_version, self.instrument)
        hop = self.hop_length
        if y.size < hop * 4 or not np.any(np.abs(y) > 1e-4):
            result.diagnostics["reason"] = "too_short_or_silent"
            return result

        cqt = np.abs(
            librosa.cqt(
                y, sr=sr, hop_length=hop, fmin=self.fmin, n_bins=self.n_bins, bins_per_octave=12
            )
        )
        n_frames = cqt.shape[1]
        times = librosa.frames_to_time(np.arange(n_frames), sr=sr, hop_length=hop)
        frame_dur = hop / sr
        peak = float(cqt.max()) + 1e-9

        # actividad binaria por (banda, trama): pico local en frecuencia y por encima de umbral
        active = np.zeros_like(cqt, dtype=bool)
        for t in range(n_frames):
            col = cqt[:, t]
            thr = max(self.rel_threshold * col.max(), 0.04 * peak)
            for b in range(self.n_bins):
                if col[b] < thr:
                    continue
                lo = col[b - 1] if b > 0 else 0.0
                hi = col[b + 1] if b < self.n_bins - 1 else 0.0
                if col[b] >= lo and col[b] >= hi:
                    active[b, t] = True
            # limita la polifonía por trama a las bandas más fuertes
            idx = np.where(active[:, t])[0]
            if idx.size > self.max_polyphony:
                keep = idx[np.argsort(col[idx])[-self.max_polyphony :]]
                active[:, t] = False
                active[keep, t] = True

        min_frames = max(1, int(self.min_note_seconds / frame_dur))
        notes: list[RawNote] = []
        for b in range(self.n_bins):
            midi = self.fmin_midi + b
            t = 0
            row = active[b]
            while t < n_frames:
                if not row[t]:
                    t += 1
                    continue
                start = t
                gap = 0
                last = t
                j = t + 1
                while j < n_frames:
                    if row[j]:
                        last = j
                        gap = 0
                    elif gap < 2:
                        gap += 1
                    else:
                        break
                    j += 1
                length = last - start + 1
                if length >= min_frames:
                    seg = cqt[b, start : last + 1]
                    strength = float(seg.mean() / peak)
                    onset_t = float(times[start])
                    offset_t = float(times[min(last, n_frames - 1)]) + frame_dur
                    velocity = int(np.clip(40 + 80 * strength, 1, 127))
                    conf = float(np.clip(0.3 + 1.2 * strength, 0.0, 1.0))
                    notes.append(
                        RawNote(
                            onset=round(onset_t + offset, 4),
                            offset=round(offset_t + offset, 4),
                            pitch_midi=midi,
                            velocity=velocity,
                            onset_confidence=round(conf, 3),
                            pitch_confidence=round(conf, 3),
                            duration_confidence=round(min(1.0, 0.5 + 0.02 * length), 3),
                        )
                    )
                t = last + 1

        notes.sort(key=lambda n: (n.onset, n.pitch_midi))
        result.notes = notes
        result.diagnostics = {"frames": n_frames, "n_notes": len(notes)}
        return result

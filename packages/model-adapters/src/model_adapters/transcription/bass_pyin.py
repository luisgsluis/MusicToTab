"""Transcriptor de bajo monofónico con pYIN (perfil `fast`, §7.3).

Segmenta la curva de f0 en notas por altura MIDI estable; la confianza de altura procede de la
probabilidad de voz de pYIN, la de onset de la energía de ataque y la de duración de la
estabilidad del tramo. Modelos neuronales (perfil `quality`) se conectan con el mismo contrato.
"""

from typing import Any

import librosa
import numpy as np

from model_adapters.audio import resample, to_mono
from model_adapters.base import RawInferenceResult, RawNote


class PyinBassTranscriber:
    model_name = "pyin-bass"
    profile = "fast"
    device = "cpu"
    weights_sha256 = None
    model_version = "0.3.0"

    def __init__(
        self,
        fmin: float = 30.0,
        fmax: float = 400.0,
        hop_length: int = 512,
        frame_length: int = 4096,
        min_note_seconds: float = 0.05,
        max_gap_frames: int = 2,
        work_sr: int = 22050,
        energy_rise_ratio: float = 1.4,
    ):
        self.fmin = fmin
        self.fmax = fmax
        self.hop_length = hop_length
        self.frame_length = frame_length
        self.min_note_seconds = min_note_seconds
        self.max_gap_frames = max_gap_frames
        self.work_sr = work_sr
        self.energy_rise_ratio = energy_rise_ratio

    def supports(self, instrument: str) -> bool:
        return instrument == "bass"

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
        result = RawInferenceResult(self.model_name, self.model_version, "bass")
        if y.size < self.frame_length * 2:
            result.diagnostics["reason"] = "too_short"
            return result

        hop = self.hop_length
        f0, voiced_flag, voiced_prob = librosa.pyin(
            y,
            fmin=self.fmin,
            fmax=self.fmax,
            sr=sr,
            frame_length=self.frame_length,
            hop_length=hop,
        )
        n = int(len(f0))
        times = librosa.frames_to_time(np.arange(n), sr=sr, hop_length=hop)
        valid = np.isfinite(f0) & np.asarray(voiced_flag, dtype=bool)
        midi = np.full(n, -1, dtype=int)
        midi[valid] = np.round(librosa.hz_to_midi(f0[valid])).astype(int)

        frame_rms = librosa.feature.rms(y=y, frame_length=self.frame_length, hop_length=hop)[0]
        frame_rms = np.resize(frame_rms, n)
        rms_max = float(frame_rms.max()) if frame_rms.size else 1.0
        onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
        onset_env = np.resize(onset_env, n)
        onset_env = onset_env / (onset_env.max() + 1e-9)
        onset_frames = set(
            int(f)
            for f in librosa.onset.onset_detect(
                onset_envelope=onset_env,
                sr=sr,
                hop_length=hop,
                units="frames",
                backtrack=False,
                delta=0.1,
                wait=max(1, int(0.05 * sr / hop)),
            )
        )
        min_frames = max(1, int(self.min_note_seconds * sr / hop))
        # Re-articulaciones en stems separados/filtrados: el flujo espectral se atenúa, así que
        # también se consideran onsets las subidas bruscas de energía de trama corta.
        short_rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=hop)[0]
        short_rms = np.resize(short_rms, n)
        short_max = float(short_rms.max()) + 1e-9
        last_energy_onset = -min_frames
        for j in range(2, n):
            prev_min = float(short_rms[j - 2 : j].min()) + 1e-9
            if (
                short_rms[j] >= self.energy_rise_ratio * prev_min
                and short_rms[j] >= 0.2 * short_max
                and j - last_energy_onset >= min_frames
            ):
                onset_frames.add(j)
                last_energy_onset = j
        # Un solo onset por ventana de ~80 ms (el espectral y el de energía suelen ir a 1-2 frames)
        merge_frames = max(2, int(0.08 * sr / hop))
        deduped: set[int] = set()
        last_kept = -merge_frames
        for f in sorted(onset_frames):
            if f - last_kept >= merge_frames:
                deduped.add(f)
                last_kept = f
        onset_frames = deduped

        notes: list[RawNote] = []
        i = 0
        while i < n:
            if midi[i] < 0:
                i += 1
                continue
            pitch = int(midi[i])
            start_f = i
            last_voiced = i
            gap = 0
            split = False
            j = i + 1
            while j < n:
                if j in onset_frames and j - start_f >= merge_frames:
                    split = True
                    break  # re-articulación del mismo tono: nueva nota
                if midi[j] == pitch:
                    gap = 0
                    last_voiced = j
                elif midi[j] < 0 and gap < self.max_gap_frames:
                    gap += 1
                else:
                    break
                j += 1
            end_f = j if split else last_voiced + 1
            onset_t = float(times[start_f])
            offset_t = float(times[min(end_f, n - 1)]) + (0.0 if split else hop / sr)
            duration = offset_t - onset_t
            if duration >= self.min_note_seconds:
                seg_valid = valid[start_f:end_f]
                seg_prob = voiced_prob[start_f:end_f]
                pitch_conf = float(np.mean(seg_prob[seg_valid])) if seg_valid.any() else 0.0
                onset_conf = float(onset_env[max(0, start_f - 1) : start_f + 2].max())
                duration_conf = float(0.5 + 0.5 * seg_valid.mean())
                seg_rms = float(frame_rms[start_f:end_f].mean())
                velocity = int(np.clip(30 + 90 * seg_rms / (rms_max + 1e-9), 1, 127))
                notes.append(
                    RawNote(
                        onset=round(onset_t + offset, 4),
                        offset=round(offset_t + offset, 4),
                        pitch_midi=pitch,
                        velocity=velocity,
                        onset_confidence=round(max(0.05, onset_conf), 3),
                        pitch_confidence=round(pitch_conf, 3),
                        duration_confidence=round(duration_conf, 3),
                    )
                )
            i = max(end_f, i + 1)

        self._detect_articulations(notes)
        result.notes = notes
        result.diagnostics = {"frames": n, "voiced_ratio": round(float(valid.mean()), 3)}
        return result

    def _detect_articulations(
        self,
        notes: list[RawNote],
        ghost_velocity: int = 45,
        conf_threshold: float = 0.5,
        slide_gap: float = 0.06,
    ) -> None:
        """Marca articulaciones solo por encima del umbral de confianza (§7.3, F3.8).

        - Nota fantasma: velocidad muy baja con altura fiable → `ghost`.
        - Slide: notas contiguas de altura próxima (1-4 semitonos) casi solapadas → 2ª `slide`.
        """
        for k, note in enumerate(notes):
            if note.pitch_confidence < conf_threshold:
                continue
            if note.velocity <= ghost_velocity:
                note.technique = "ghost"
            if k > 0:
                prev = notes[k - 1]
                interval = abs(note.pitch_midi - prev.pitch_midi)
                if (
                    prev.pitch_confidence >= conf_threshold
                    and 1 <= interval <= 4
                    and note.onset - prev.offset <= slide_gap
                    and note.technique != "ghost"
                ):
                    note.technique = "slide"

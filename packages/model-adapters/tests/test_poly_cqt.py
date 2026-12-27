"""Transcriptor polifónico CQT (F3.2 guitarra, F3.9 piano)."""

import librosa
import numpy as np
from model_adapters import get_transcriber


def _chord(midis, seconds=1.5, sr=22050):
    t = np.arange(int(seconds * sr)) / sr
    y = np.zeros_like(t)
    for m in midis:
        f = float(librosa.midi_to_hz(m))
        env = np.minimum(1.0, t * 20) * np.exp(-t * 0.4)
        y += np.sin(2 * np.pi * f * t) * env
        y += 0.3 * np.sin(2 * np.pi * 2 * f * t) * env  # 2º armónico
    return (y / np.max(np.abs(y))).astype(np.float32), sr


def test_guitar_transcriber_detects_triad():
    y, sr = _chord([48, 52, 55])  # Do mayor (C3 E3 G3)
    result = get_transcriber("guitar").infer(y[None, :], sr)
    assert result.instrument == "guitar"
    detected = {n.pitch_midi for n in result.notes}
    # las tres fundamentales deben aparecer (tolerancia: al menos 2 de 3 exactas)
    assert len({48, 52, 55} & detected) >= 2
    for n in result.notes:
        assert 0 <= n.pitch_confidence <= 1


def test_piano_transcriber_wide_range():
    y, sr = _chord([60, 64, 67, 72])  # Do mayor amplio
    result = get_transcriber("piano").infer(y[None, :], sr)
    detected = {n.pitch_midi for n in result.notes}
    assert len({60, 64, 67, 72} & detected) >= 3


def test_silence_returns_no_notes():
    y = np.zeros(22050, dtype=np.float32)
    result = get_transcriber("guitar").infer(y[None, :], 22050)
    assert result.notes == []
    assert result.diagnostics.get("reason") == "too_short_or_silent"

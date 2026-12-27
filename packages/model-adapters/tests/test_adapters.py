import numpy as np
from model_adapters import get_separator, get_transcriber
from model_adapters.analysis.harmony import estimate_key
from model_adapters.analysis.rhythm import analyze_rhythm
from model_adapters.audio import normalize_loudness, quality_report, waveform_peaks
from model_adapters.base import RawInferenceResult


def _match_rate(detected, reference, tolerance=0.08):
    """Fracción de eventos de referencia con un detectado a ±tolerance segundos."""
    if not reference:
        return 1.0
    hits = 0
    for ref in reference:
        if any(abs(d - ref) <= tolerance for d in detected):
            hits += 1
    return hits / len(reference)


def test_audio_utils(song):
    mix, _, _, ann = song
    normalized, info = normalize_loudness(mix[None, :], ann.sr)
    assert normalized.shape == (1, mix.size)
    assert np.max(np.abs(normalized)) <= 0.99
    assert info["measured_lufs"] is not None
    assert len(waveform_peaks(mix, 200)) == 200
    report = quality_report(mix, ann.sr)
    assert report["has_signal"] is True
    assert report["clipping_ratio"] < 0.01


def test_hpss_separation_puts_energy_in_right_stems(song):
    mix, _, _, ann = song
    stems = get_separator("fast").separate(mix[None, :], ann.sr)
    assert set(stems.stems) == {"vocals", "drums", "bass", "other"}
    assert stems.metrics["bass"]["energy_ratio"] > 0.2
    assert stems.metrics["drums"]["energy_ratio"] > 0.1
    # El stem de bajo es casi todo graves
    bass = stems.stems["bass"][0]
    spec = np.abs(np.fft.rfft(bass)) ** 2
    freqs = np.fft.rfftfreq(bass.size, 1 / ann.sr)
    low_fraction = spec[freqs < 300].sum() / (spec.sum() + 1e-12)
    assert low_fraction > 0.9


def test_rhythm_analysis_recovers_tempo_and_beats(song):
    mix, _, drums, ann = song
    rhythm = analyze_rhythm(mix, ann.sr, percussive=drums)
    assert abs(rhythm.tempo_bpm - ann.bpm) < 3.0
    assert _match_rate(rhythm.beats, ann.beats, tolerance=0.07) > 0.8
    assert rhythm.beat_confidence > 0.7
    assert (rhythm.numerator, rhythm.denominator) == (4, 4)


def test_bass_transcription_matches_pattern(song):
    _, bass, _, ann = song
    result = get_transcriber("bass").infer(bass[None, :], ann.sr)
    assert result.instrument == "bass"
    assert result.notes, "pYIN no detectó ninguna nota"
    correct = 0
    for onset, _offset, midi in ann.bass_notes:
        if any(abs(n.onset - onset) <= 0.1 and n.pitch_midi == midi for n in result.notes):
            correct += 1
    assert correct / len(ann.bass_notes) >= 0.8
    for n in result.notes:
        assert 0 <= n.pitch_confidence <= 1 and 0 <= n.onset_confidence <= 1
    # Serialización de ida y vuelta
    assert RawInferenceResult.from_dict(result.to_dict()).notes == result.notes


def test_drum_transcription_recovers_classes(song):
    _, _, drums, ann = song
    result = get_transcriber("drums").infer(drums[None, :], ann.sr)
    by_class: dict[str, list[float]] = {}
    for h in result.hits:
        by_class.setdefault(h.drum_class, []).append(h.onset)
    ref: dict[str, list[float]] = {}
    for onset, cls in ann.hits:
        ref.setdefault(cls, []).append(onset)
    assert _match_rate(by_class.get("kick", []), ref["kick"]) >= 0.8
    assert _match_rate(by_class.get("snare", []), ref["snare"]) >= 0.8
    hats = by_class.get("hihat_closed", []) + by_class.get("hihat_open", [])
    assert _match_rate(hats, ref["hihat_closed"] + ref["hihat_open"]) >= 0.7
    # Precisión: no inventa muchos bombos
    assert _match_rate(ref["kick"], by_class.get("kick", [])) >= 0.7


def test_key_estimation_on_major_triad():
    sr = 22050
    t = np.arange(int(3.0 * sr)) / sr
    y = np.zeros_like(t)
    for midi in (60, 64, 67, 72):  # Do mayor
        f = 440.0 * 2 ** ((midi - 69) / 12)
        y += np.sin(2 * np.pi * f * t) * np.exp(-t * 0.5)
    key = estimate_key(y / np.max(np.abs(y)), sr)
    assert key.tonic == "C"
    assert key.mode == "major"

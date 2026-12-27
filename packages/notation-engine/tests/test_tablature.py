"""Optimizador de digitación (F3.3), configuración (F3.4) y métricas (F3.6)."""

from notation_engine.pitch import midi_from_name
from notation_engine.tablature import (
    TabConfig,
    enumerate_positions,
    optimize,
    optimize_monophonic,
    positions_to_tablature,
    tablature_metrics,
)


def _events(pairs):
    """pairs: lista de (time, midi) o (time, [midis]) para acordes."""
    out = []
    for t, p in pairs:
        if isinstance(p, list):
            for m in p:
                out.append({"time_seconds": t, "pitch_midi": m})
        else:
            out.append({"time_seconds": t, "pitch_midi": p})
    return out


def test_enumerate_positions_guitar_open_and_fretted():
    cfg = TabConfig.preset("guitar")
    # E2 (40) → 6ª cuerda al aire (índice 0)
    pos = enumerate_positions(40, cfg)
    assert any(p.string_index == 0 and p.fret == 0 for p in pos)
    # también alcanzable en trastes de cuerdas más graves (aquí solo la 6ª da traste 0)
    # E4 (64) → 1ª cuerda al aire y varias posiciones más graves
    pos = enumerate_positions(64, cfg)
    assert any(p.fret == 0 for p in pos) and len(pos) > 1


def test_enumerate_respects_capo_and_max_fret():
    cfg = TabConfig.preset("guitar", capo=2, max_fret=5)
    # con capo 2, la 6ª al aire suena F#2 (42); pedir E2 (40) no es realizable en esa cuerda
    pos = enumerate_positions(40, cfg)
    assert all(p.pitch == 40 for p in pos)
    # ninguna posición supera el traste 5
    for m in range(40, 80):
        assert all(p.fret <= 5 for p in enumerate_positions(m, cfg))


def test_monophonic_prefers_low_positions_compact():
    cfg = TabConfig.preset("guitar", prefer="compact")
    # escala ascendente sencilla en primera posición
    pitches = [40, 41, 43, 45, 47, 48]
    res = optimize_monophonic(pitches, cfg)
    assert all(p is not None for p in res.positions)
    assert max(p.fret for p in res.positions) <= 5  # se queda en posición baja


def test_monophonic_minimizes_hand_movement():
    cfg = TabConfig.preset("guitar", prefer="compact")
    # dos notas iguales consecutivas deben quedar en la misma posición
    res = optimize_monophonic([55, 55], cfg)
    assert res.positions[0].string_index == res.positions[1].string_index
    assert res.positions[0].fret == res.positions[1].fret


def test_open_string_bonus_used_when_available():
    cfg = TabConfig.preset("guitar")
    # G3 (55) puede ir al aire (3ª cuerda) o en traste; con bonus por cuerda al aire se prefiere
    res = optimize_monophonic([55], cfg)
    assert res.positions[0].is_open


def test_bass_four_string_fingering():
    cfg = TabConfig.preset("bass4")
    # línea de bajo E1 A1 D2 G2 (todas cuerdas al aire)
    pitches = [midi_from_name(n) for n in ["E1", "A1", "D2", "G2"]]
    res = optimize_monophonic(pitches, cfg)
    assert all(p is not None and p.is_open for p in res.positions)
    tabs = [positions_to_tablature(p, cfg) for p in res.positions]
    # cuerda notacional: 1 = más aguda; E1 es la 4ª cuerda del bajo
    assert tabs[0] == {"string": 4, "fret": 0}
    assert tabs[3] == {"string": 1, "fret": 0}


def test_bass_five_string_low_b():
    cfg = TabConfig.preset("bass5")
    # B0 (23) solo existe en la 5ª cuerda al aire
    res = optimize_monophonic([23], cfg)
    assert res.positions[0].is_open
    assert positions_to_tablature(res.positions[0], cfg)["string"] == 5


def test_chord_assigns_distinct_strings():
    cfg = TabConfig.preset("guitar")
    # acorde de Mi mayor (E2 B2 E3 G#3 B3 E4) → 6 cuerdas distintas
    e_major = [40, 47, 52, 56, 59, 64]
    res = optimize(_events([(0.0, e_major)]), cfg)
    placed = [p for p in res.positions if p is not None]
    assert len(placed) == 6
    assert len({p.string_index for p in placed}) == 6  # una nota por cuerda


def test_chord_then_melody_sequence():
    cfg = TabConfig.preset("guitar")
    events = _events([(0.0, [48, 52, 55]), (1.0, 60), (2.0, 62)])  # C mayor + melodía
    res = optimize(events, cfg)
    assert all(p is not None for p in res.positions)
    metrics = tablature_metrics(res)
    assert metrics["realizable_ratio"] == 1.0


def test_timbre_preference_uses_lower_strings():
    compact = optimize_monophonic([64, 65, 67], TabConfig.preset("guitar", prefer="compact"))
    timbre = optimize_monophonic([64, 65, 67], TabConfig.preset("guitar", prefer="timbre"))
    # en modo timbre las notas tienden a ir a cuerdas más graves (índice menor) → trastes más altos
    avg_fret_compact = sum(p.fret for p in compact.positions) / 3
    avg_fret_timbre = sum(p.fret for p in timbre.positions) / 3
    assert avg_fret_timbre >= avg_fret_compact


def test_metrics_on_scale():
    cfg = TabConfig.preset("guitar")
    res = optimize_monophonic(list(range(40, 52)), cfg)
    m = tablature_metrics(res)
    assert m["realizable_ratio"] == 1.0
    assert m["n_unrealizable"] == 0
    assert 0.0 <= m["position_consistency"] <= 1.0
    assert m["max_stretch"] >= 0


def test_unrealizable_note_reported():
    # afinación estándar de guitarra, traste máximo 3: una nota muy aguda no es realizable
    cfg = TabConfig.preset("guitar", max_fret=3)
    res = optimize_monophonic([95], cfg)  # muy por encima del alcance con 3 trastes
    assert res.positions[0] is None
    assert tablature_metrics(res)["n_unrealizable"] == 1


def test_custom_tuning_drop_d():
    cfg = TabConfig.from_names(["D2", "A2", "D3", "G3", "B3", "E4"])  # Drop D
    res = optimize_monophonic([38], cfg)  # D2 al aire en 6ª cuerda
    assert res.positions[0].is_open
    assert positions_to_tablature(res.positions[0], cfg)["string"] == 6

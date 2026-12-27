"""Deletreo de alturas y armaduras (§6.5: elección de clave y alteraciones)."""

SHARP_SPELLING: dict[int, tuple[str, int]] = {
    0: ("C", 0), 1: ("C", 1), 2: ("D", 0), 3: ("D", 1), 4: ("E", 0), 5: ("F", 0),
    6: ("F", 1), 7: ("G", 0), 8: ("G", 1), 9: ("A", 0), 10: ("A", 1), 11: ("B", 0),
}  # fmt: skip
FLAT_SPELLING: dict[int, tuple[str, int]] = {
    0: ("C", 0), 1: ("D", -1), 2: ("D", 0), 3: ("E", -1), 4: ("E", 0), 5: ("F", 0),
    6: ("G", -1), 7: ("G", 0), 8: ("A", -1), 9: ("A", 0), 10: ("B", -1), 11: ("B", 0),
}  # fmt: skip

MAJOR_FIFTHS: dict[str, int] = {
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
    "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6, "Cb": -7,
}  # fmt: skip
# Nombres con sostenido del estimador → equivalentes usuales en armaduras
ENHARMONIC_MAJOR = {"A#": "Bb", "D#": "Eb", "G#": "Ab", "C#": "Db"}
ENHARMONIC_MINOR_RELATIVE = {"A#": "Bb", "D#": "Eb"}

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"]
FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"]


def key_fifths(tonic: str, mode: str) -> int:
    """Número de alteraciones (positivo sostenidos, negativo bemoles) de una tonalidad."""
    tonic = tonic.strip()
    if mode == "minor":
        # Relativo mayor: tónica + 3 semitonos
        idx = NOTE_NAMES.index(tonic) if tonic in NOTE_NAMES else 0
        tonic = NOTE_NAMES[(idx + 3) % 12]
    tonic = ENHARMONIC_MAJOR.get(tonic, tonic)
    return MAJOR_FIFTHS.get(tonic, 0)


def key_alterations(fifths: int) -> dict[str, int]:
    """Alteración que la armadura impone a cada grado (C..B)."""
    alts = dict.fromkeys("CDEFGAB", 0)
    if fifths > 0:
        for step in SHARP_ORDER[:fifths]:
            alts[step] = 1
    elif fifths < 0:
        for step in FLAT_ORDER[:-fifths]:
            alts[step] = -1
    return alts


def spell_pitch(midi: int, fifths: int = 0) -> tuple[str, int, int]:
    """(step, alter, octave) para una altura MIDI, con sostenidos o bemoles según la armadura."""
    table = FLAT_SPELLING if fifths < 0 else SHARP_SPELLING
    step, alter = table[midi % 12]
    octave = midi // 12 - 1
    return step, alter, octave


def midi_from_name(name: str) -> int:
    """'E1' → 28, 'A#2' → 46, 'Bb2' → 46. Octava científica (C4 = 60)."""
    name = name.strip()
    letter = name[0].upper()
    rest = name[1:]
    alter = 0
    while rest and rest[0] in "#b":
        alter += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    octave = int(rest)
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[letter]
    return (octave + 1) * 12 + base + alter

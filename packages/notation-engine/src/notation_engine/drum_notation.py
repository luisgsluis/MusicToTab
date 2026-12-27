"""Mapeo de clases de batería a voces y posiciones de pentagrama (§7.4, F2.3).

Convención habitual: platos, charles, caja y toms con plica arriba (voz 1); bombo con plica
abajo (voz 2). Posiciones en clave de percusión (línea 2) expresadas como paso/octava de
visualización.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DrumStaffPosition:
    display_step: str
    display_octave: int
    notehead: str  # "normal" | "x"
    voice: int
    midi: int  # General MIDI (canal 10)
    label: str


DRUM_STAFF: dict[str, DrumStaffPosition] = {
    "kick": DrumStaffPosition("F", 4, "normal", 2, 36, "Bombo"),
    "snare": DrumStaffPosition("C", 5, "normal", 1, 38, "Caja"),
    "hihat_closed": DrumStaffPosition("G", 5, "x", 1, 42, "Charles cerrado"),
    "hihat_open": DrumStaffPosition("G", 5, "x", 1, 46, "Charles abierto"),
    "tom_low": DrumStaffPosition("A", 4, "normal", 1, 45, "Tom grave"),
    "tom_mid": DrumStaffPosition("D", 5, "normal", 1, 47, "Tom medio"),
    "tom_high": DrumStaffPosition("E", 5, "normal", 1, 50, "Tom agudo"),
    "crash": DrumStaffPosition("A", 5, "x", 1, 49, "Crash"),
    "ride": DrumStaffPosition("F", 5, "x", 1, 51, "Ride"),
}


def drum_position(drum_class: str) -> DrumStaffPosition:
    return DRUM_STAFF.get(drum_class, DRUM_STAFF["snare"])

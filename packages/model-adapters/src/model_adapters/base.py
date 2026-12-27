"""Interfaces comunes de modelos (§6.4 del diseño, ADR-0005).

Los adaptadores reciben audio en memoria (`np.ndarray` de forma (canales, muestras)) y
devuelven resultados brutos con confianza; la traducción al esquema interno la hace el
motor de notación. Así se pueden comparar o combinar modelos sin tocar el editor.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np


class ModelUnavailableError(RuntimeError):
    """El adaptador existe pero sus dependencias o pesos no están instalados."""


@dataclass
class RawNote:
    onset: float
    offset: float
    pitch_midi: int
    velocity: int
    onset_confidence: float
    pitch_confidence: float
    duration_confidence: float
    technique: str | None = None  # ghost, slide… (§7.3), solo por encima de umbral de confianza

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class RawHit:
    onset: float
    drum_class: str
    velocity: int
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class RawInferenceResult:
    model_name: str
    model_version: str
    instrument: str
    notes: list[RawNote] = field(default_factory=list)
    hits: list[RawHit] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "instrument": self.instrument,
            "notes": [n.to_dict() for n in self.notes],
            "hits": [h.to_dict() for h in self.hits],
            "diagnostics": self.diagnostics,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RawInferenceResult":
        return cls(
            model_name=data["model_name"],
            model_version=data["model_version"],
            instrument=data["instrument"],
            notes=[RawNote(**n) for n in data.get("notes", [])],
            hits=[RawHit(**h) for h in data.get("hits", [])],
            diagnostics=data.get("diagnostics", {}),
        )


class TranscriptionModel(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def model_version(self) -> str: ...

    @property
    def profile(self) -> str: ...

    @property
    def device(self) -> str: ...

    @property
    def weights_sha256(self) -> str | None: ...

    def supports(self, instrument: str) -> bool: ...

    def infer(
        self,
        audio: np.ndarray,
        sr: int,
        segment: tuple[float, float] | None = None,
        options: dict[str, Any] | None = None,
    ) -> RawInferenceResult: ...


@dataclass
class StemSet:
    model_name: str
    model_version: str
    sr: int
    stems: dict[str, np.ndarray]  # nombre → (canales, muestras)
    metrics: dict[str, dict[str, float]] = field(default_factory=dict)


class SeparationModel(Protocol):
    model_name: str
    model_version: str
    profile: str

    def separate(
        self, audio: np.ndarray, sr: int, options: dict[str, Any] | None = None
    ) -> StemSet: ...

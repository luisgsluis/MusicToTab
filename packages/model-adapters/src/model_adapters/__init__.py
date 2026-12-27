from model_adapters.base import (
    ModelUnavailableError,
    RawHit,
    RawInferenceResult,
    RawNote,
    SeparationModel,
    StemSet,
    TranscriptionModel,
)
from model_adapters.capabilities import capability_matrix

_REGISTRY_EXPORTS = {
    "SEPARATION_PROFILES",
    "SUPPORTED_INSTRUMENTS",
    "get_separator",
    "get_lead_rhythm_guitar_separator",
    "get_transcriber",
    "lead_rhythm_guitar_separator_metadata",
    "separator_identity",
    "separator_metadata",
}


def __getattr__(name: str):
    if name in _REGISTRY_EXPORTS:
        from model_adapters import registry

        return getattr(registry, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "SEPARATION_PROFILES",
    "SUPPORTED_INSTRUMENTS",
    "ModelUnavailableError",
    "RawHit",
    "RawInferenceResult",
    "RawNote",
    "SeparationModel",
    "StemSet",
    "TranscriptionModel",
    "capability_matrix",
    "get_separator",
    "get_lead_rhythm_guitar_separator",
    "get_transcriber",
    "lead_rhythm_guitar_separator_metadata",
    "separator_identity",
    "separator_metadata",
]

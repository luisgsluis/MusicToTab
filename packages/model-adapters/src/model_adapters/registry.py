"""Registro de adaptadores por perfil e instrumento (ADR-0005/0012)."""

from functools import lru_cache
from importlib.metadata import version
from typing import Any

from model_adapters.base import ModelUnavailableError, SeparationModel, TranscriptionModel
from model_adapters.capabilities import (
    bs_roformer_runtime_available,
    lead_rhythm_guitar_runtime_available,
)
from model_adapters.separation.hpss import HpssSeparator
from model_adapters.transcription.bass_pyin import PyinBassTranscriber
from model_adapters.transcription.drums_onset import OnsetDrumTranscriber
from model_adapters.transcription.poly_cqt import CqtPolyTranscriber

SUPPORTED_INSTRUMENTS = ("bass", "drums", "guitar", "piano")
SEPARATION_PROFILES = ("fast", "quality")


@lru_cache(maxsize=1)
def _quality_separator() -> SeparationModel:
    """Mantiene un único BS-RoFormer cargado; quality limita la concurrencia a uno."""
    from model_adapters.separation.bs_roformer import BSRoformerSeparator

    return BSRoformerSeparator()


@lru_cache(maxsize=1)
def get_lead_rhythm_guitar_separator() -> SeparationModel:
    if not lead_rhythm_guitar_runtime_available():
        raise ModelUnavailableError(
            "The Lead/Rhythm guitar model requires its pinned MelBand-RoFormer weights"
        )
    from model_adapters.separation.lead_rhythm_guitar import LeadRhythmGuitarSeparator

    return LeadRhythmGuitarSeparator()


def lead_rhythm_guitar_separator_metadata() -> dict[str, Any]:
    if not lead_rhythm_guitar_runtime_available():
        raise ModelUnavailableError("The Lead/Rhythm guitar model is unavailable")
    from model_adapters.capabilities import torch_device
    from model_adapters.model_metadata import (
        LEAD_RHYTHM_GUITAR_ADAPTER_VERSION,
        LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
        LEAD_RHYTHM_GUITAR_MODEL_NAME,
        LEAD_RHYTHM_GUITAR_STEMS,
    )

    return {
        "model": LEAD_RHYTHM_GUITAR_MODEL_NAME,
        "model_version": (
            f"{version('melband-roformer-infer')}"
            f"+ckpt.{LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256[:12]}."
            f"{LEAD_RHYTHM_GUITAR_ADAPTER_VERSION}"
        ),
        "stem_names": LEAD_RHYTHM_GUITAR_STEMS,
        "requested_profile": "quality",
        "effective_profile": "quality",
        "weights_sha256": LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
        "model_revision": LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
        "device": torch_device()["type"],
    }


def get_separator(
    profile: str = "fast",
    allow_fallback: bool = False,
) -> SeparationModel:
    """Devuelve el separador del perfil. Si `quality` no está disponible y se permite,
    cae a `fast`; la procedencia registrará el modelo realmente usado."""
    if profile == "quality":
        if not bs_roformer_runtime_available():
            if not allow_fallback:
                raise ModelUnavailableError(
                    "The quality profile requires the pinned BS-RoFormer-SW weights to be preloaded"
                )
            return HpssSeparator()
        try:
            return _quality_separator()
        except ModelUnavailableError:
            if not allow_fallback:
                raise
            return HpssSeparator()
    if profile == "fast":
        return HpssSeparator()
    raise ValueError(f"Unknown separation profile: {profile}")


def _quality_separation_available() -> bool:
    """Compatibilidad interna: dependencias y pesos fijados presentes, sin acceso a red."""
    return bs_roformer_runtime_available()


def separator_metadata(
    profile: str,
    allow_fallback: bool = False,
) -> dict[str, Any]:
    """Identidad efectiva para preflight, idempotencia y procedencia sin cargar el modelo."""
    if profile not in SEPARATION_PROFILES:
        raise ValueError(f"Unknown separation profile: {profile}")
    if profile == "quality" and _quality_separation_available():
        from model_adapters.capabilities import torch_device
        from model_adapters.separation.bs_roformer import (
            BS_ROFORMER_ADAPTER_VERSION,
            BS_ROFORMER_CHECKPOINT_SHA256,
            BS_ROFORMER_MODEL_NAME,
            BS_ROFORMER_STEMS,
        )

        return {
            "model": BS_ROFORMER_MODEL_NAME,
            "model_version": (
                f"{version('bs-roformer-infer')}+ckpt.{BS_ROFORMER_CHECKPOINT_SHA256[:12]}"
                f".{BS_ROFORMER_ADAPTER_VERSION}"
            ),
            "stem_names": BS_ROFORMER_STEMS,
            "requested_profile": profile,
            "effective_profile": "quality",
            "weights_sha256": BS_ROFORMER_CHECKPOINT_SHA256,
            "model_revision": BS_ROFORMER_CHECKPOINT_SHA256,
            "device": torch_device()["type"],
        }
    if profile == "quality" and not allow_fallback:
        raise ModelUnavailableError(
            "The quality profile is unavailable; request fast or explicitly allow fallback"
        )
    return {
        "model": HpssSeparator.model_name,
        "model_version": HpssSeparator.model_version,
        "stem_names": HpssSeparator.stem_names,
        "requested_profile": profile,
        "effective_profile": "fast",
        "weights_sha256": None,
        "model_revision": None,
        "device": "cpu",
    }


def separator_identity(
    profile: str, allow_fallback: bool = False
) -> tuple[str, str, tuple[str, ...]]:
    metadata = separator_metadata(profile, allow_fallback=allow_fallback)
    return metadata["model"], metadata["model_version"], metadata["stem_names"]


def _fast_transcriber(instrument: str) -> TranscriptionModel:
    if instrument == "bass":
        return PyinBassTranscriber()
    if instrument == "drums":
        return OnsetDrumTranscriber()
    if instrument == "guitar":
        return CqtPolyTranscriber("guitar", fmin_note="E2", n_octaves=4)
    if instrument == "piano":
        return CqtPolyTranscriber("piano", fmin_note="A0", n_octaves=8)
    raise ValueError(f"Instrument not supported yet: {instrument}")


def get_transcriber(
    instrument: str, profile: str = "fast", allow_fallback: bool = False
) -> TranscriptionModel:
    """Adaptador CPU heredado; el flujo de producto usa MuScriptor para transcripción."""
    if profile not in SEPARATION_PROFILES:
        raise ValueError(f"Unknown transcription profile: {profile}")
    return _fast_transcriber(instrument)

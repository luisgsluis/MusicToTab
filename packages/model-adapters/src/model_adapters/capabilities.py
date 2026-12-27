"""Capacidades observables de modelos sin descargar ni cargar pesos.

La matriz separa la disponibilidad declarada del despliegue de la sonda del proceso actual: la
API y el worker pueden vivir en imágenes distintas. El worker siempre vuelve a validar la sonda
antes de ejecutar; la API usa `quality_configured` como contrato de enrutamiento del despliegue.
"""

import hashlib
import importlib.util
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from model_adapters.model_metadata import (
    BS_ROFORMER_ADAPTER_VERSION,
    BS_ROFORMER_CHECKPOINT_SHA256,
    BS_ROFORMER_CONFIG_SHA256,
    BS_ROFORMER_MODEL_NAME,
    BS_ROFORMER_STEMS,
    LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
    LEAD_RHYTHM_GUITAR_CONFIG_SHA256,
    bs_roformer_asset_paths,
    lead_rhythm_guitar_asset_paths,
)
from model_adapters.runtime_device import torch_device_info


def _module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=1)
def bs_roformer_runtime_available() -> bool:
    """True sólo con paquete, configuración y checkpoint fijado; nunca usa la red."""
    if not (_module_available("torch") and _module_available("bs_roformer")):
        return False
    checkpoint, config = bs_roformer_asset_paths()
    assets_ready = (
        checkpoint.is_file()
        and config.is_file()
        and sha256_file(checkpoint) == BS_ROFORMER_CHECKPOINT_SHA256
        and sha256_file(config) == BS_ROFORMER_CONFIG_SHA256
    )
    return assets_ready and torch_device_info()["type"] != "unavailable"


@lru_cache(maxsize=1)
def lead_rhythm_guitar_runtime_available() -> bool:
    """Disponibilidad local del checkpoint Lead/Rhythm, sin descargar durante el trabajo."""
    if not (_module_available("torch") and _module_available("mel_band_roformer")):
        return False
    checkpoint, config = lead_rhythm_guitar_asset_paths()
    assets_ready = (
        checkpoint.is_file()
        and config.is_file()
        and sha256_file(checkpoint) == LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256
        and sha256_file(config) == LEAD_RHYTHM_GUITAR_CONFIG_SHA256
    )
    return assets_ready and torch_device_info()["type"] != "unavailable"


def torch_device() -> dict[str, Any]:
    return torch_device_info()


def capability_matrix(
    *, quality_configured: bool = False, runtime_authoritative: bool = False
) -> dict[str, Any]:
    """Contrato serializable para readiness, preflight y UI (IM-103/106)."""
    separator_ready = bs_roformer_runtime_available()
    lead_rhythm_ready = lead_rhythm_guitar_runtime_available()
    device = torch_device()
    quality_runtime_ready = separator_ready
    quality_available = quality_configured and (
        quality_runtime_ready if runtime_authoritative else True
    )
    unavailable_reason = (
        "The deployment has not enabled a quality worker"
        if not quality_configured
        else (
            "The worker does not have all pinned dependencies or weights available"
            if runtime_authoritative and not quality_runtime_ready
            else "This process cannot see all dependencies or weights; "
            "the worker validates them at runtime"
        )
    )
    return {
        "policy": {
            "strict_default": True,
            "fallback_requires_opt_in": True,
            "capability_source": (
                "worker_runtime_probe"
                if runtime_authoritative
                else "deployment_config+local_runtime_probe"
            ),
        },
        "profiles": {
            "fast": {
                "available": True,
                "configured": True,
                "separation": {
                    "model": "hpss-fast",
                    "version": "1.0.0",
                    "effective_profile": "fast",
                    "device": {"type": "cpu"},
                    "weights_sha256": None,
                },
                "transcription": {
                    "bass": {"model": "pyin-bass", "effective_profile": "fast"},
                    "drums": {"model": "onset-bands-drums", "effective_profile": "fast"},
                    "guitar": {"model": "cqt-poly-guitar", "effective_profile": "fast"},
                    "piano": {"model": "cqt-poly-piano", "effective_profile": "fast"},
                },
            },
            "quality": {
                "available": quality_available,
                "configured": quality_configured,
                "runtime_probe": {
                    "bs_roformer_ready": separator_ready,
                    "lead_rhythm_guitar_ready": lead_rhythm_ready,
                    "process_device": device,
                    "bs_roformer_package": _package_version("bs-roformer-infer"),
                    "torch_package": _package_version("torch"),
                },
                "reason": None if quality_available else unavailable_reason,
                "separation": {
                    "model": BS_ROFORMER_MODEL_NAME,
                    "version": (
                        f"{_package_version('bs-roformer-infer')}"
                        f"+ckpt.{BS_ROFORMER_CHECKPOINT_SHA256[:12]}"
                        f".{BS_ROFORMER_ADAPTER_VERSION}"
                    ),
                    "revision": BS_ROFORMER_CHECKPOINT_SHA256,
                    "runtime_ready": separator_ready,
                    "effective_profile": "quality",
                    "device": device,
                    "weights_sha256": BS_ROFORMER_CHECKPOINT_SHA256,
                    "stems": list(BS_ROFORMER_STEMS),
                },
                "guitar_separation": {
                    "model": "mel_band_roformer_lead_rhythm_guitar_listra92",
                    "runtime_ready": lead_rhythm_ready,
                    "device": device,
                    "stems": ["lead_guitar", "rhythm_guitar"],
                    "weights_sha256": LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
                },
                "transcription": {},
            },
        },
    }

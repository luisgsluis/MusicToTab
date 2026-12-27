"""Metadatos estáticos de modelos, seguros para importar desde procesos ligeros como la API."""

import os
from pathlib import Path

BS_ROFORMER_MODEL_NAME = "bs_roformer_sw_6s"
BS_ROFORMER_MODEL_SLUG = "roformer-model-bs-roformer-sw-by-jarredou"
BS_ROFORMER_CHECKPOINT = "BS-Rofo-SW-Fixed.ckpt"
BS_ROFORMER_CONFIG = "BS-Rofo-SW-Fixed.yaml"
BS_ROFORMER_CHECKPOINT_SHA256 = "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e"
BS_ROFORMER_CONFIG_SHA256 = "52df622c95ff3c1f4e1389f476ed737581a2c2dc12324d52c9763be9ccd2be2b"
BS_ROFORMER_ADAPTER_VERSION = "mttdeviceola2"
BS_ROFORMER_STEMS = ("vocals", "piano", "bass", "drums", "guitar", "other")

LEAD_RHYTHM_GUITAR_MODEL_NAME = "mel_band_roformer_lead_rhythm_guitar_listra92"
LEAD_RHYTHM_GUITAR_MODEL_SLUG = "mbr_lead_rhythm_guitar_listra92"
LEAD_RHYTHM_GUITAR_CHECKPOINT = "mbr_lead_rhythm_guitar_listra92.ckpt"
LEAD_RHYTHM_GUITAR_CONFIG = "mbr_lead_rhythm_guitar_listra92_config.yaml"
LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256 = (
    "b3c47bca33609ca1ba0bb2d2076410bfd1eb941b051b72afc1f3e24d12b17eef"
)
LEAD_RHYTHM_GUITAR_CONFIG_SHA256 = (
    "a26685bc9ab10aab4dc153b74ec3559f1b4bd2251d129a13b6b22fe3a27d382d"
)
LEAD_RHYTHM_GUITAR_ADAPTER_VERSION = "mtt-lead-rhythm-1"
LEAD_RHYTHM_GUITAR_STEMS = ("lead_guitar", "rhythm_guitar")


def bs_roformer_models_dir() -> Path:
    return Path(os.environ.get("MTT_BS_ROFORMER_MODELS_DIR", "data/models/bs-roformer"))


def bs_roformer_asset_paths() -> tuple[Path, Path]:
    model_dir = bs_roformer_models_dir() / BS_ROFORMER_MODEL_SLUG
    return model_dir / BS_ROFORMER_CHECKPOINT, model_dir / BS_ROFORMER_CONFIG


def lead_rhythm_guitar_models_dir() -> Path:
    return Path(
        os.environ.get("MTT_LEAD_RHYTHM_GUITAR_MODELS_DIR", "data/models/lead-rhythm-guitar")
    )


def lead_rhythm_guitar_asset_paths() -> tuple[Path, Path]:
    model_dir = lead_rhythm_guitar_models_dir() / LEAD_RHYTHM_GUITAR_MODEL_SLUG
    return (
        model_dir / LEAD_RHYTHM_GUITAR_CHECKPOINT,
        model_dir / LEAD_RHYTHM_GUITAR_CONFIG,
    )

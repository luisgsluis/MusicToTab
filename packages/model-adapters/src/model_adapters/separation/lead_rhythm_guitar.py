"""Separación de una pista de guitarras en guitarra solista y rítmica.

El checkpoint comunitario predice la guitarra ``Lead``. La pista ``Rhythm`` se obtiene como
residuo exacto de la mezcla, que es el contrato publicado por la configuración del modelo.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from importlib.metadata import version
from typing import Any

import numpy as np

from model_adapters.audio import resample, rms
from model_adapters.base import ModelUnavailableError, StemSet
from model_adapters.model_metadata import (
    LEAD_RHYTHM_GUITAR_ADAPTER_VERSION,
    LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
    LEAD_RHYTHM_GUITAR_MODEL_NAME,
    LEAD_RHYTHM_GUITAR_STEMS,
    lead_rhythm_guitar_asset_paths,
)
from model_adapters.runtime_device import torch_device_info

LEAD_RHYTHM_GUITAR_SAMPLE_RATE = 44_100


def _build_compatible_model(config, torch):
    """Construye el checkpoint comunitario con su expansión MLP real.

    ``melband-roformer-infer`` 0.1.5 carga la arquitectura base, pero omite
    ``mlp_expansion_factor`` al filtrar el YAML. El checkpoint Lead/Rhythm fue
    entrenado con factor 2. Sustituimos únicamente los estimadores de máscara
    antes de cargar los pesos; el resto del modelo sigue siendo el runtime
    publicado y fijado en el lockfile.
    """
    from mel_band_roformer import get_model_from_config
    from mel_band_roformer.mel_band_roformer import MaskEstimator

    model = get_model_from_config("mel_band_roformer", config)
    expansion = int(config.model.get("mlp_expansion_factor", 4))
    default_expansion = 4
    if expansion == default_expansion:
        return model

    dim_inputs = tuple(int(value) for value in model.mask_estimators[0].dim_inputs)
    model.mask_estimators = torch.nn.ModuleList(
        [
            MaskEstimator(
                dim=int(config.model.dim),
                dim_inputs=dim_inputs,
                depth=int(config.model.mask_estimator_depth),
                mlp_expansion_factor=expansion,
            )
            for _ in range(int(config.model.num_stems))
        ]
    )
    return model


def enforce_lead_rhythm_consistency(
    mixture: np.ndarray, lead: np.ndarray
) -> tuple[dict[str, np.ndarray], float]:
    """Construye el residuo rítmico sin alterar la predicción solista."""
    mixture_array = np.asarray(mixture, dtype=np.float32)
    lead_array = np.asarray(lead, dtype=np.float32)
    rhythm = np.asarray(mixture_array - lead_array, dtype=np.float32)
    stems = {"lead_guitar": lead_array, "rhythm_guitar": rhythm}
    error = mixture_array - sum(stems.values())
    return stems, float(np.sqrt(np.mean(np.square(error))))


class LeadRhythmGuitarSeparator:
    model_name = LEAD_RHYTHM_GUITAR_MODEL_NAME
    profile = "quality"
    stem_names = LEAD_RHYTHM_GUITAR_STEMS
    weights_sha256 = LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256

    def __init__(self, device: str | None = None):
        try:
            import torch
            import yaml
            from mel_band_roformer.inference import SafeLoaderWithTuple
            from ml_collections import ConfigDict
        except ImportError as exc:
            raise ModelUnavailableError(
                "MelBand-RoFormer is not installed; install the separation quality group"
            ) from exc

        checkpoint, config_path = lead_rhythm_guitar_asset_paths()
        if not checkpoint.is_file() or not config_path.is_file():
            raise ModelUnavailableError(
                "The pinned Lead/Rhythm guitar checkpoint has not been preloaded"
            )

        device_info = torch_device_info(device)
        if device_info["type"] == "unavailable":
            raise ModelUnavailableError(str(device_info.get("reason")))
        target_device = str(device_info["type"])

        with config_path.open(encoding="utf-8") as stream:
            config = ConfigDict(yaml.load(stream, Loader=SafeLoaderWithTuple))
        model = _build_compatible_model(config, torch)
        state = torch.load(checkpoint, map_location=torch.device("cpu"), weights_only=True)
        model.load_state_dict(state)
        del state
        model.eval().to(target_device)

        self.model_version = (
            f"{version('melband-roformer-infer')}"
            f"+ckpt.{LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256[:12]}."
            f"{LEAD_RHYTHM_GUITAR_ADAPTER_VERSION}"
        )
        self.device = target_device
        self.device_info = device_info
        self._torch = torch
        self._model = model
        self._config = config
        self.last_run_metadata: dict[str, Any] = {}

    def _demix_lead(
        self,
        mixture,
        progress_callback: Callable[[int, int, float], None] | None = None,
    ) -> tuple[np.ndarray, dict[str, float | int]]:
        torch = self._torch
        nnf = torch.nn.functional
        inference = self._config.inference
        audio = self._config.audio
        chunk_size = int(inference.get("chunk_size", audio.get("chunk_size", 588_800)))
        overlap = max(1, int(inference.get("num_overlap", 1)))
        step = max(1, chunk_size // overlap)
        fade_size = chunk_size // 10
        border = chunk_size - step
        original_samples = int(mixture.shape[-1])
        padded = mixture
        if border > 0 and original_samples > 2 * border:
            padded = nnf.pad(mixture, (border, border), mode="reflect")

        total_samples = int(padded.shape[-1])
        num_chunks = max(1, (total_samples + step - 1) // step)
        result = torch.zeros((1, *padded.shape), dtype=torch.float32)
        counter = torch.zeros_like(result)
        window = torch.ones(chunk_size, dtype=torch.float32)
        if fade_size > 0:
            window[:fade_size] = torch.linspace(0.0, 1.0, fade_size)
            window[-fade_size:] = torch.linspace(1.0, 0.0, fade_size)

        started = time.perf_counter()
        first_chunk_seconds = 0.0
        with torch.inference_mode():
            offset = 0
            chunk_index = 0
            while offset < total_samples:
                part = padded[:, offset : offset + chunk_size]
                length = int(part.shape[-1])
                if length < chunk_size:
                    missing = chunk_size - length
                    mode = "reflect" if length > missing and length > 1 else "constant"
                    part = nnf.pad(part, (0, missing), mode=mode)

                chunk_started = time.perf_counter()
                with torch.amp.autocast(
                    device_type="cuda" if self.device.startswith("cuda") else "cpu",
                    enabled=self.device.startswith("cuda"),
                ):
                    estimate = self._model(part.unsqueeze(0).to(self.device))[0]
                if estimate.ndim == 2:
                    estimate = estimate.unsqueeze(0)
                if chunk_index == 0:
                    first_chunk_seconds = time.perf_counter() - chunk_started

                chunk_window = window.clone()
                if offset == 0 and fade_size > 0:
                    chunk_window[:fade_size] = 1.0
                if offset + chunk_size >= total_samples and fade_size > 0:
                    chunk_window[-fade_size:] = 1.0
                weighted = chunk_window[:length]
                result[..., offset : offset + length] += (
                    estimate[..., :length].float().cpu() * weighted
                )
                counter[..., offset : offset + length] += weighted
                offset += step
                chunk_index += 1
                if progress_callback is not None:
                    progress_callback(chunk_index, num_chunks, time.perf_counter() - started)

        estimated = result / counter.clamp_min(1e-8)
        if padded.shape[-1] != original_samples:
            estimated = estimated[..., border : border + original_samples]
        lead = estimated[0].numpy()
        np.nan_to_num(lead, copy=False, nan=0.0)
        return lead, {
            "first_chunk_seconds": first_chunk_seconds,
            "inference_seconds": time.perf_counter() - started,
            "num_chunks": num_chunks,
            "chunk_samples": chunk_size,
            "step_samples": step,
        }

    def separate(
        self,
        audio: np.ndarray,
        sr: int,
        options: dict[str, Any] | None = None,
    ) -> StemSet:
        y = audio if audio.ndim == 2 else audio[None, :]
        if y.shape[0] == 1:
            y = np.repeat(y, 2, axis=0)
        elif y.shape[0] != 2:
            raise ValueError("Lead/Rhythm guitar separation requires mono or stereo audio")
        y = np.asarray(resample(y, sr, LEAD_RHYTHM_GUITAR_SAMPLE_RATE), dtype=np.float32)
        run_options = dict(options or {})
        progress_callback = run_options.get("_progress_callback")
        if progress_callback is not None and not callable(progress_callback):
            raise TypeError("_progress_callback must be callable")

        lead, timing = self._demix_lead(
            self._torch.from_numpy(y), progress_callback=progress_callback
        )
        stems, consistency_rms = enforce_lead_rhythm_consistency(y, lead)
        energy = sum(rms(stem) ** 2 for stem in stems.values()) + 1e-12
        metrics = {
            name: {"rms": rms(stem), "energy_ratio": float(rms(stem) ** 2 / energy)}
            for name, stem in stems.items()
        }
        self.last_run_metadata = {
            **timing,
            "mixture_consistency_rms": consistency_rms,
            "residual_stem": "rhythm_guitar",
            "device": self.device,
        }
        return StemSet(
            stems=stems,
            sr=LEAD_RHYTHM_GUITAR_SAMPLE_RATE,
            metrics=metrics,
            model_name=self.model_name,
            model_version=self.model_version,
        )

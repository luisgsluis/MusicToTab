"""Benchmark preliminar y determinista del perfil quality sobre una mezcla sintética CPU."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import time
from pathlib import Path
from typing import Any

import numpy as np


def synthetic_mix(duration_seconds: float, sample_rate: int) -> np.ndarray:
    """Mezcla estéreo procedural: acordes, bajo e impulsos; no contiene obras de terceros."""
    sample_count = int(duration_seconds * sample_rate)
    time_axis = np.arange(sample_count, dtype=np.float32) / sample_rate
    envelope = np.minimum(1.0, time_axis * 20.0) * np.minimum(
        1.0, np.maximum(0.0, duration_seconds - time_axis) * 20.0
    )
    chord = sum(
        np.sin(2.0 * math.pi * frequency * time_axis)
        for frequency in (110.0, 220.0, 277.18, 329.63)
    ) / 4.0
    pulses = np.zeros(sample_count, dtype=np.float32)
    for onset in np.arange(0.0, duration_seconds, 0.5):
        index = int(onset * sample_rate)
        width = min(sample_count - index, int(0.035 * sample_rate))
        if width > 0:
            pulses[index : index + width] += np.linspace(1.0, 0.0, width, dtype=np.float32)
    mono = (0.22 * chord * envelope + 0.12 * pulses).astype(np.float32)
    return np.stack((mono, np.roll(mono, 7)))


def _peak_memory_mb() -> float:
    # Linux expresa ru_maxrss en KiB; el benchmark oficial se ejecuta dentro del contenedor.
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def run_benchmark(duration_seconds: float, sample_rate: int) -> dict[str, Any]:
    import torch
    from model_adapters import get_separator, get_transcriber

    configured_threads = int(os.environ.get("MTT_CPU_THREADS", "0"))
    if configured_threads <= 0:
        get_affinity = getattr(os, "sched_getaffinity", None)
        configured_threads = (
            len(get_affinity(0)) if get_affinity is not None else (os.cpu_count() or 1)
        )
    torch.set_num_threads(configured_threads)
    torch.set_num_interop_threads(max(1, min(4, configured_threads // 2)))

    audio = synthetic_mix(duration_seconds, sample_rate)
    started = time.perf_counter()
    separator = get_separator("quality")
    separator_loaded = time.perf_counter()
    stems = separator.separate(audio, sample_rate, options={"shifts": 0, "overlap": 0.1})
    separated = time.perf_counter()
    transcriber = get_transcriber("piano", "quality")
    inference = transcriber.infer(stems.stems["piano"], stems.sr)
    finished = time.perf_counter()

    load_seconds = separator_loaded - started
    separation_seconds = separated - separator_loaded
    transcription_seconds = finished - separated
    processing_seconds = finished - started
    return {
        "schema_version": 1,
        "scope": "preliminary-synthetic-cpu",
        "input": {
            "duration_seconds": duration_seconds,
            "sample_rate": sample_rate,
            "channels": 2,
            "rights": "procedural-CC0",
        },
        "runtime": {
            "platform": platform.system().lower(),
            "compute_backend": os.environ.get("MTT_COMPUTE_BACKEND", "cpu"),
            "cpu_threads_configured": configured_threads,
            "torch_threads": torch.get_num_threads(),
            "torch_interop_threads": torch.get_num_interop_threads(),
            "torch_version": torch.__version__,
            "cuda_available": torch.cuda.is_available(),
        },
        "models": {
            "separation": {
                "name": separator.model_name,
                "version": separator.model_version,
                "device": separator.device,
            },
            "transcription": {
                "name": transcriber.model_name,
                "version": transcriber.model_version,
                "device": transcriber.device,
            },
        },
        "measurements": {
            "model_load_seconds": load_seconds,
            "separation_seconds": separation_seconds,
            "transcription_seconds": transcription_seconds,
            "processing_seconds": processing_seconds,
            "separation_rtf": separation_seconds / duration_seconds,
            "transcription_rtf": transcription_seconds / duration_seconds,
            "end_to_end_rtf": processing_seconds / duration_seconds,
            "peak_memory_mb": _peak_memory_mb(),
            "predicted_notes": len(inference.notes),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-seconds", type=float, default=2.0)
    parser.add_argument("--sample-rate", type=int, default=44100)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-end-to-end-rtf", type=float, default=6.0)
    parser.add_argument("--max-peak-memory-mb", type=float, default=1536.0)
    args = parser.parse_args()
    if args.duration_seconds <= 0:
        parser.error("--duration-seconds debe ser mayor que cero")
    result = run_benchmark(args.duration_seconds, args.sample_rate)
    measurements = result["measurements"]
    checks = {
        "end_to_end_rtf": measurements["end_to_end_rtf"] <= args.max_end_to_end_rtf,
        "peak_memory_mb": measurements["peak_memory_mb"] <= args.max_peak_memory_mb,
        "cpu_only": result["runtime"]["cuda_available"] is False,
        "all_configured_threads_used": (
            result["runtime"]["torch_threads"] == result["runtime"]["cpu_threads_configured"]
        ),
    }
    result["preliminary_budget"] = {
        "max_end_to_end_rtf": args.max_end_to_end_rtf,
        "max_peak_memory_mb": args.max_peak_memory_mb,
        "checks": checks,
        "passed": all(checks.values()),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["preliminary_budget"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

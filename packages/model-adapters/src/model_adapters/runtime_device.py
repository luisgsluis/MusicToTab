"""Selección explícita del dispositivo para runtimes Torch y ONNX.

El valor por defecto es deliberadamente CPU para que el desarrollo local siga siendo
reproducible incluso si el equipo dispone de una GPU incidental. Los despliegues acelerados
deben declarar ``MTT_COMPUTE_BACKEND=cuda`` y fallan pronto si el runtime no ve CUDA.
"""

from __future__ import annotations

import os
from typing import Any, Literal

ComputeBackend = Literal["cpu", "cuda", "auto"]


def configured_compute_backend(requested: str | None = None) -> ComputeBackend:
    value = (requested or os.environ.get("MTT_COMPUTE_BACKEND", "cpu")).strip().lower()
    if value not in {"cpu", "cuda", "auto"}:
        raise ValueError(f"Invalid compute backend: {value}")
    return value  # type: ignore[return-value]


def torch_device_info(requested: str | None = None) -> dict[str, Any]:
    backend = configured_compute_backend(requested)
    try:
        import torch
    except ImportError:
        return {
            "type": "unavailable",
            "requested": backend,
            "cuda": False,
            "memory_bytes": None,
            "reason": "PyTorch is not installed",
        }

    try:
        cuda_available = bool(torch.cuda.is_available())
    except Exception:  # pragma: no cover - depende del driver del host
        cuda_available = False
    selected = "cuda" if backend == "cuda" or backend == "auto" and cuda_available else "cpu"
    if selected == "cuda" and not cuda_available:
        return {
            "type": "unavailable",
            "requested": backend,
            "cuda": False,
            "memory_bytes": None,
            "reason": "CUDA was requested but PyTorch did not detect a compatible GPU",
        }
    if selected == "cuda":
        try:
            index = torch.cuda.current_device()
            props = torch.cuda.get_device_properties(index)
        except Exception as exc:  # pragma: no cover - depende del driver del host
            return {
                "type": "unavailable",
                "requested": backend,
                "cuda": False,
                "memory_bytes": None,
                "reason": f"CUDA could not be initialized: {exc}",
            }
        return {
            "type": "cuda",
            "requested": backend,
            "name": props.name,
            "cuda": True,
            "memory_bytes": int(props.total_memory),
        }

    configured_threads = int(os.environ.get("MTT_CPU_THREADS", "0"))
    cpu_threads = configured_threads or int(
        os.environ.get("OMP_NUM_THREADS", str(os.cpu_count() or 1))
    )
    return {
        "type": "cpu",
        "requested": backend,
        "cuda": cuda_available,
        "memory_bytes": None,
        "threads": cpu_threads,
    }


def onnx_execution_providers(
    available: list[str], requested: str | None = None
) -> tuple[list[str], str]:
    backend = configured_compute_backend(requested)
    cuda_available = "CUDAExecutionProvider" in available
    if backend == "cuda":
        if not cuda_available:
            raise RuntimeError(
                "CUDA was requested but ONNX Runtime does not provide CUDAExecutionProvider"
            )
        return ["CUDAExecutionProvider", "CPUExecutionProvider"], "cuda"
    if backend == "auto" and cuda_available:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"], "cuda"
    return ["CPUExecutionProvider"], "cpu"

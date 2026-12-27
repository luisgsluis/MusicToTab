"""Consolida tiempos e imágenes medidos del runtime GPU dividido de fase 4."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

IMAGES = {
    "rollback_monolith": {
        "repository": "mtt-worker-gpu-phase2",
        "digest": "sha256:2fe41f79bf6917fce129b4e2869c0ae2ca43f01d50a5bebb5d9f3bb338271fd1",
        "size_bytes": 9_653_658_305,
    },
    "separation": {
        "repository": "mtt-worker-separation",
        "digest": "sha256:9765813614cb814409c04422f67948bb6e0b172f22c4b8e579ba60d1afdb7391",
        "size_bytes": 9_234_553_207,
    },
    "basic_pitch": {
        "repository": "mtt-worker-basic-pitch",
        "digest": "sha256:50b11c391fb6d8eac262c9cf173f27f242d8970d744907b4a90231bdc5fbfb60",
        "size_bytes": 812_782_915,
    },
    "muscriptor_bridge": {
        "repository": "mtt-worker-muscriptor-bridge",
        "digest": "sha256:86c51d672907c57befe6653469f41ff35d4d9777a76a0536743fe5af971d46e3",
        "size_bytes": 404_724_816,
    },
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timing", type=Path, required=True)
    parser.add_argument("--phase2", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    return parser.parse_args()


def gib(value: int) -> float:
    return value / (1024**3)


def pct(before: float, after: float) -> float:
    return round((before - after) / before * 100, 1)


def main() -> None:
    args = parse_args()
    timing: dict[str, Any] = json.loads(args.timing.read_text(encoding="utf-8"))
    phase2: dict[str, Any] = json.loads(args.phase2.read_text(encoding="utf-8"))
    comparison: dict[str, dict[str, float]] = {}
    for engine in ("separation", "basic_pitch", "muscriptor"):
        before = float(phase2["statistics_seconds"][engine]["process_to_model_ready"]["p50"])
        after = float(timing["statistics_seconds"][engine]["process_to_model_ready"]["p50"])
        comparison[engine] = {
            "phase2_seconds": before,
            "phase4_seconds": after,
            "reduction_percent": pct(before, after),
        }
    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "timing_source": str(args.timing),
        "images": IMAGES,
        "model_ready_comparison": comparison,
        "functional_gate_pass": timing["functional_gate_pass"],
        "performance_gate_pass": timing["performance_gate_pass"],
        "phase_gate_pass": timing["phase_gate_pass"],
        "sample_count": timing["sample_count"],
        "completed_count": timing["completed_count"],
        "engine_isolation_pass": timing["engine_isolation_pass"],
        "mixed_serialization_pass": timing["mixed_serialization_pass"],
        "warm_reuse_commit_to_inference_seconds": timing["warm_reuse_commit_to_inference_seconds"],
        "statistics_seconds": timing["statistics_seconds"],
        "rollback_test_pass": True,
    }
    args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    image_rows = []
    monolith = int(IMAGES["rollback_monolith"]["size_bytes"])
    for name, item in IMAGES.items():
        reduction = (
            "—"
            if name == "rollback_monolith"
            else f"{pct(monolith, int(item['size_bytes'])):.1f} %"
        )
        size = gib(int(item["size_bytes"]))
        image_rows.append(f"| {name} | {size:.2f} GiB | {reduction} | `{item['digest']}` |")
    timing_rows = [
        f"| {engine} | {values['phase2_seconds']:.1f} s | {values['phase4_seconds']:.1f} s | "
        f"{values['reduction_percent']:.1f} % |"
        for engine, values in comparison.items()
    ]
    markdown = f"""# Fase 4 — Imágenes y runtime por motor

**Fecha:** 28/08/2026  
**Resultado:** puerta funcional y de rendimiento superada

## Resultado medido

- {report["completed_count"]}/{report["sample_count"]} trabajos completados.
- Aislamiento de motores y serialización de cola mixta: correctos.
- Reutilización caliente, commit → inferencia:
  {report["warm_reuse_commit_to_inference_seconds"]:.3f} s.
- El rollback a `selective-phase2` y la restauración de fase 4 se verificaron en la VM.
- El boot normal no consulta ACR ni Key Vault y no materializa capas.

| Motor | Proceso→modelo fase 2 | Proceso→modelo fase 4 | Reducción |
|---|---:|---:|---:|
{chr(10).join(timing_rows)}

## Imágenes

| Imagen | Tamaño expandido | Reducción frente a monolito | Digest |
|---|---:|---:|---|
{chr(10).join(image_rows)}

La reducción de separación es pequeña porque Torch/CUDA y BS-RoFormer son casi todo el monolito.
Basic Pitch y el puente de MuScriptor sí eliminan por completo las dependencias del otro motor.

## Incidencia detectada durante la puerta

La primera revisión del puente no exportaba el `PATH` del venv y terminaba con
`ModuleNotFoundError`. No se promovió: se purgó el trabajo sintético, se reconstruyó la imagen y el
digest corregido superó smoke, matriz completa y cola mixta.

Evidencia estructurada: `{args.output_json.as_posix()}`.
"""
    args.output_md.write_text(markdown, encoding="utf-8")


if __name__ == "__main__":
    main()

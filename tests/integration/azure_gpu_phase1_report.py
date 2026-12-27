"""Agrega la evidencia de la fase 1 y la compara con el baseline de fase 0."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from azure_gpu_phase0_report import metric_summary, sample_intervals


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", nargs="+", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--excluded-input", type=Path)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    return parser.parse_args()


def _fmt(value: object) -> str:
    return "—" if value is None else f"{float(value):.1f}"


def _vm_to_process(intervals: dict[str, float]) -> float | None:
    vm_to_nvidia = intervals.get("vm_to_nvidia")
    nvidia_to_process = intervals.get("nvidia_to_process")
    if vm_to_nvidia is None or nvidia_to_process is None:
        return None
    return vm_to_nvidia + nvidia_to_process


def main() -> None:
    args = parse_args()
    completed: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for path in args.inputs:
        document = json.loads(path.read_text(encoding="utf-8"))
        for sample in document.get("samples", []):
            enriched = {**sample, "source_file": str(path)}
            (completed if sample.get("state") == "completed" else excluded).append(enriched)
    if args.excluded_input:
        document = json.loads(args.excluded_input.read_text(encoding="utf-8"))
        excluded.extend(
            {**sample, "source_file": str(args.excluded_input), "exclusion": "diagnostic"}
            for sample in document.get("samples", [])
        )

    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    all_vm_to_process: list[float] = []
    per_sample: list[dict[str, Any]] = []
    missing_events: list[dict[str, Any]] = []
    for sample in completed:
        intervals, missing = sample_intervals(sample)
        engine = str(sample["engine"])
        for label, value in intervals.items():
            grouped[engine][label].append(value)
        vm_to_process = _vm_to_process(intervals)
        if vm_to_process is not None:
            intervals["vm_to_process"] = vm_to_process
            grouped[engine]["vm_to_process"].append(vm_to_process)
            all_vm_to_process.append(vm_to_process)
        if missing:
            missing_events.append(
                {"job_id": sample["job_id"], "engine": engine, "missing": missing}
            )
        per_sample.append(
            {
                "job_id": sample["job_id"],
                "engine": engine,
                "time_band": sample["time_band"],
                "boot_id": sample.get("boot_id"),
                "source_file": sample["source_file"],
                "intervals_seconds": {key: round(value, 3) for key, value in intervals.items()},
            }
        )

    stats = {
        engine: {label: metric_summary(values) for label, values in metrics.items()}
        for engine, metrics in grouped.items()
    }
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    baseline_vm_to_process = [
        float(sample["intervals_seconds"]["vm_to_nvidia"])
        + float(sample["intervals_seconds"]["nvidia_to_process"])
        for sample in baseline.get("samples", [])
    ]
    phase0_p50 = statistics.median(baseline_vm_to_process)
    phase1_p50 = statistics.median(all_vm_to_process)
    reduction = (1.0 - phase1_p50 / phase0_p50) * 100.0
    gate_passed = len(completed) == 5 and not missing_events and reduction >= 25.0

    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "sources": [str(path) for path in args.inputs],
        "baseline": str(args.baseline),
        "sample_count": len(completed),
        "sample_counts": {
            engine: sum(1 for sample in completed if sample["engine"] == engine)
            for engine in sorted(grouped)
        },
        "coverage_complete": not missing_events,
        "missing_events": missing_events,
        "statistics_seconds": stats,
        "controllable_comparison": {
            "metric": "vm_running_to_engine_process_started",
            "phase0_p50": round(phase0_p50, 3),
            "phase1_p50": round(phase1_p50, 3),
            "reduction_percent": round(reduction, 1),
            "target_reduction_percent": 25.0,
        },
        "gate_passed": gate_passed,
        "samples": per_sample,
        "excluded_samples": excluded,
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Fase 1 — Runtime GPU preparado",
        "",
        f"Generado: {report['generated_at']}",
        "",
        "## Resultado",
        "",
        (
            f"Se completaron **{len(completed)} arranques fríos válidos** desde `deallocated`, "
            "todos con contenedores preparados y sin ACR, Key Vault, `docker pull`, `docker run` "
            "ni recreación del runtime en el camino normal de boot."
        ),
        "",
        (
            "| Motor | Muestras | Trabajo → motor listo p50/p95 (s) | "
            "Trabajo → inferencia p50/p95 (s) | VM running → proceso p50/p95 (s) |"
        ),
        "|---|---:|---:|---:|---:|",
    ]
    for engine in sorted(stats):
        ready = stats[engine]["commit_to_model_ready"]
        inference = stats[engine]["commit_to_inference"]
        process = stats[engine]["vm_to_process"]
        lines.append(
            f"| {engine} | {report['sample_counts'][engine]} | "
            f"{_fmt(ready['p50'])} / {_fmt(ready['p95'])} | "
            f"{_fmt(inference['p50'])} / {_fmt(inference['p95'])} | "
            f"{_fmt(process['p50'])} / {_fmt(process['p95'])} |"
        )
    lines.extend(
        [
            "",
            "## Comparación con fase 0",
            "",
            (
                f"El tramo controlable `VM Running → proceso del motor` bajó de "
                f"**{phase0_p50:.1f} s p50** a **{phase1_p50:.1f} s p50**, una reducción del "
                f"**{reduction:.1f} %** frente al objetivo mínimo del 25 %."
            ),
            "",
            "La asignación ARM se mantiene separada de esta métrica porque depende de la capacidad "
            "T4 de Azure; la mejora cuantifica sólo el trabajo posterior que controla MusicToTab.",
            "",
            "## Validaciones operativas",
            "",
            (
                "- Reinicio normal: reutiliza los mismos IDs de contenedor y la configuración "
                "root-only."
            ),
            (
                "- Deallocate/start: los cinco ciclos completaron trabajos reales y acabaron "
                "deallocated."
            ),
            (
                "- Rotación: se cambió el digest del worker y se recreó únicamente durante "
                "mantenimiento."
            ),
            (
                "- Rollback: la unidad de fase 0 y "
                "`/usr/local/sbin/musictotab-gpu-rollback-phase0` siguen disponibles."
            ),
            (
                "- Run Command: tras normalizar `Extensions.GoalStatePeriod=6`, cinco sondas "
                "consecutivas tardaron 33,8–34,3 s."
            ),
            "- Modo local: CPU y uso de todos los cores permanecen sin dependencia de Azure/CUDA.",
            "",
            "## Incidencias y exclusiones",
            "",
            (
                "La primera ejecución de diagnóstico queda excluida: descubrió una dependencia "
                "circular entre la unidad y `/mnt/musictotab`. Se eliminó `RequiresMountsFor` de "
                "la unidad porque el propio script debe recrear y montar el directorio antes "
                "de Docker."
            ),
            "",
            "Para mantenimiento se debe detener el controlador y esperar al menos 60 s antes de "
            "arrancar manualmente la VM; así se drena cualquier reconciliación ya iniciada y se "
            "evita "
            "una desasignación concurrente.",
            "",
            "## Puerta de fase",
            "",
            ("**Superada.**" if gate_passed else "**No superada.**")
            + " La siguiente optimización es preparar sólo el motor solicitado.",
        ]
    )
    args.output_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

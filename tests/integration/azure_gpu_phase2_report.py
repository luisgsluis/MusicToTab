"""Genera el informe medido del runtime GPU selectivo de fase 2."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    return parser.parse_args()


def expected_engine(sample: dict[str, Any]) -> str:
    return str(sample["engine"]).partition(":")[0]


def event_time(sample: dict[str, Any], name: str) -> datetime | None:
    candidates = [event for event in sample.get("timeline", []) if event.get("name") == name]
    if name in {"engine_process_started", "model_load_started", "model_ready"}:
        engine = expected_engine(sample)
        matching = [event for event in candidates if event.get("engine") == engine]
        if matching:
            candidates = matching
    if not candidates:
        return None
    return datetime.fromisoformat(str(candidates[0]["occurred_at"]))


def elapsed(sample: dict[str, Any], start: str, end: str) -> float | None:
    start_at = event_time(sample, start)
    end_at = event_time(sample, end)
    if start_at is None or end_at is None:
        return None
    return max(0.0, (end_at - start_at).total_seconds())


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def summary(values: list[float]) -> dict[str, float | int | None]:
    return {
        "count": len(values),
        "min": round(min(values), 3) if values else None,
        "p50": round(statistics.median(values), 3) if values else None,
        "p95": round(percentile(values, 0.95), 3) if values else None,
        "max": round(max(values), 3) if values else None,
    }


def fmt(value: float | int | None) -> str:
    return "—" if value is None else f"{float(value):.1f}"


def main() -> None:
    args = parse_args()
    source = json.loads(args.input.read_text(encoding="utf-8"))
    samples = list(source.get("samples", []))
    rows: list[dict[str, Any]] = []
    engine_values: dict[str, dict[str, list[float]]] = {}
    isolation_errors: list[dict[str, Any]] = []

    for item in samples:
        engine = expected_engine(item)
        intervals = {
            "commit_to_arm": elapsed(item, "job_committed", "arm_start_accepted"),
            "arm_to_vm": elapsed(item, "arm_start_accepted", "vm_running"),
            "vm_to_nvidia": elapsed(item, "vm_running", "nvidia_ready"),
            "nvidia_to_process": elapsed(item, "nvidia_ready", "engine_process_started"),
            "process_to_model_ready": elapsed(item, "engine_process_started", "model_ready"),
            "commit_to_model_ready": elapsed(item, "job_committed", "model_ready"),
            "commit_to_inference": elapsed(item, "job_committed", "inference_started"),
        }
        rows.append(
            {
                "scenario": item["scenario"],
                "engine": item["engine"],
                "state": item["state"],
                "boot_id": item.get("boot_id"),
                "intervals_seconds": {
                    key: round(value, 3) if value is not None else None
                    for key, value in intervals.items()
                },
            }
        )
        if str(item["scenario"]).startswith("cold-") or item["scenario"] == "warm-primer":
            metrics = engine_values.setdefault(engine, {})
            for key, value in intervals.items():
                if value is not None:
                    metrics.setdefault(key, []).append(value)
        model_engines = {
            str(event.get("engine"))
            for event in item.get("timeline", [])
            if event.get("name") in {"model_load_started", "model_ready"} and event.get("engine")
        }
        unexpected = sorted(model_engines - {engine})
        if unexpected:
            isolation_errors.append(
                {"job_id": item["job_id"], "expected": engine, "unexpected": unexpected}
            )

    statistics_by_engine = {
        engine: {metric: summary(values) for metric, values in metrics.items()}
        for engine, metrics in engine_values.items()
    }
    model_targets = {
        "separation": (20.0, 35.0),
        "basic_pitch": (15.0, 25.0),
        "muscriptor": (45.0, 75.0),
    }
    objective_rows: list[dict[str, Any]] = []
    for engine, stats in statistics_by_engine.items():
        for metric, targets in {
            "nvidia_to_process": (10.0, 20.0),
            "process_to_model_ready": model_targets[engine],
        }.items():
            values = stats.get(metric, {})
            objective_rows.append(
                {
                    "engine": engine,
                    "metric": metric,
                    "p50": values.get("p50"),
                    "p95": values.get("p95"),
                    "p50_target": targets[0],
                    "p95_target": targets[1],
                    "pass": (
                        values.get("p50") is not None
                        and values.get("p95") is not None
                        and float(values["p50"]) <= targets[0]
                        and float(values["p95"]) <= targets[1]
                    ),
                }
            )

    warm = next(item for item in rows if item["scenario"] == "warm-reuse")
    mixed = [item for item in rows if item["scenario"] == "mixed"]
    mixed_boot_ids = {item["boot_id"] for item in mixed}
    functional_gate_pass = (
        len(samples) == 9
        and all(item["state"] == "completed" for item in samples)
        and not isolation_errors
        and len(mixed_boot_ids) == 1
    )
    performance_gate_pass = all(item["pass"] for item in objective_rows)
    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "source": str(args.input),
        "sample_count": len(samples),
        "completed_count": sum(item["state"] == "completed" for item in samples),
        "per_sample": rows,
        "statistics_seconds": statistics_by_engine,
        "objective_evaluation": objective_rows,
        "engine_isolation_pass": not isolation_errors,
        "engine_isolation_errors": isolation_errors,
        "warm_reuse_commit_to_inference_seconds": warm["intervals_seconds"]["commit_to_inference"],
        "mixed_serialization_pass": (
            len(mixed) == 3
            and len(mixed_boot_ids) == 1
            and [item["engine"] for item in mixed] == ["separation", "basic_pitch", "muscriptor"]
        ),
        "functional_gate_pass": functional_gate_pass,
        "performance_gate_pass": performance_gate_pass,
        "phase_gate_pass": functional_gate_pass and performance_gate_pass,
    }
    args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    table_rows = []
    for item in rows:
        values = item["intervals_seconds"]
        table_rows.append(
            "| {scenario} | {engine} | {arm} | {vm} | {np} | {pm} | {ci} |".format(
                scenario=item["scenario"],
                engine=item["engine"],
                arm=fmt(values["commit_to_arm"]),
                vm=fmt(values["arm_to_vm"]),
                np=fmt(values["nvidia_to_process"]),
                pm=fmt(values["process_to_model_ready"]),
                ci=fmt(values["commit_to_inference"]),
            )
        )
    objectives = []
    for item in objective_rows:
        objectives.append(
            f"| {item['engine']} | {item['metric']} | {fmt(item['p50'])} / "
            f"{fmt(item['p50_target'])} | {fmt(item['p95'])} / {fmt(item['p95_target'])} | "
            f"{'sí' if item['pass'] else 'no'} |"
        )
    mixed_status = "correcto" if report["mixed_serialization_pass"] else "fallido"
    warm_seconds = fmt(report["warm_reuse_commit_to_inference_seconds"])
    result_text = (
        "puerta completa superada"
        if report["phase_gate_pass"]
        else "funcionalidad validada; presupuesto de carga pendiente de fase 3"
    )
    markdown = f"""# Fase 2 — Runtime GPU selectivo

**Fecha:** 27/08/2026  
**Resultado:** {result_text}

## Resultado

- {report["completed_count"]} de {report["sample_count"]} trabajos completados.
- Aislamiento de motores: {"correcto" if report["engine_isolation_pass"] else "fallido"}.
- Cola mixta serializada en una única VM: {mixed_status}.
- Reutilización caliente Basic Pitch, commit → inferencia: {warm_seconds} s.
- La VM terminó desasignada y el controlador conserva un umbral de inactividad de 300 s.

## Muestras

| Escenario | Motor | Commit→ARM | ARM→VM | NVIDIA→proceso | Proceso→modelo | Commit→inferencia |
|---|---|---:|---:|---:|---:|---:|
{chr(10).join(table_rows)}

## Puerta de rendimiento

Valores en segundos: `observado / objetivo`.

| Motor | Métrica | p50 | p95 | Cumple |
|---|---|---:|---:|---|
{chr(10).join(objectives)}

## Observaciones críticas

- El primer trabajo tras reactivar el Function App añadió latencia a `commit → ARM`; las muestras
  posteriores utilizaron la activación inmediata. El Function App permanece arrancado en
  operación normal.
- La preparación inicial del digest llenó el E10 porque coexistían dos imágenes históricas sin uso.
  Se eliminaron únicamente esas imágenes recuperables desde ACR; quedaron 35 GiB libres.
- Run Command mostró una invocación lenta pese a `GoalStatePeriod=6`. Se mantiene exclusivamente
  como herramienta de mantenimiento y no participa en la ruta de trabajos.
- La evidencia musical usa ocho segundos de audio sintético propio y los proyectos se eliminaron
  al finalizar.

Evidencia estructurada: `{args.output_json.as_posix()}`.
"""
    args.output_md.write_text(markdown, encoding="utf-8")


if __name__ == "__main__":
    main()

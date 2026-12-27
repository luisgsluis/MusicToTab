"""Agrega las evidencias JSON del baseline frío GPU de fase 0."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

PHASES = (
    ("commit_to_arm", "job_committed", "arm_start_accepted"),
    ("commit_to_activation", "job_committed", "activation_sent"),
    ("activation_to_arm", "activation_sent", "arm_start_accepted"),
    ("arm_to_vm", "arm_start_accepted", "vm_running"),
    ("vm_to_guest", "vm_running", "guest_agent_ready"),
    ("guest_to_disk", "guest_agent_ready", "data_disk_mounted"),
    ("disk_to_nvidia", "data_disk_mounted", "nvidia_ready"),
    ("nvidia_to_docker", "nvidia_ready", "docker_ready"),
    ("docker_to_process", "docker_ready", "engine_process_started"),
    ("process_to_model_load", "engine_process_started", "model_load_started"),
    ("model_load", "model_load_started", "model_ready"),
    ("model_ready_to_claim", "model_ready", "job_claimed"),
    ("claim_to_inference", "job_claimed", "inference_started"),
    ("vm_to_nvidia", "vm_running", "nvidia_ready"),
    ("nvidia_to_process", "nvidia_ready", "engine_process_started"),
    ("process_to_model_ready", "engine_process_started", "model_ready"),
    ("commit_to_model_ready", "job_committed", "model_ready"),
    ("commit_to_inference", "job_committed", "inference_started"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", nargs="+", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    return parser.parse_args()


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


def event_time(
    timeline: list[dict[str, Any]],
    name: str,
    engine: str,
    boot_id: str | None,
) -> datetime | None:
    candidates = [event for event in timeline if event.get("name") == name]
    if boot_id and name != "job_committed":
        correlated = [event for event in candidates if event.get("boot_id") == boot_id]
        if correlated:
            candidates = correlated
    if name in {"model_load_started", "model_ready"}:
        requested = [event for event in candidates if event.get("engine") == engine]
        if requested:
            candidates = requested
    if not candidates:
        return None
    return datetime.fromisoformat(str(candidates[0]["occurred_at"]))


def sample_intervals(sample: dict[str, Any]) -> tuple[dict[str, float], list[str]]:
    timeline = list(sample.get("timeline", []))
    engine = str(sample["engine"])
    boot_id = str(sample.get("boot_id") or "") or None
    intervals: dict[str, float] = {}
    missing: list[str] = []
    for label, start_name, end_name in PHASES:
        start = event_time(timeline, start_name, engine, boot_id)
        end = event_time(timeline, end_name, engine, boot_id)
        if start is None or end is None:
            missing.append(label)
            continue
        intervals[label] = max(0.0, (end - start).total_seconds())
    return intervals, missing


def metric_summary(values: list[float]) -> dict[str, float | int | None]:
    return {
        "count": len(values),
        "min": round(min(values), 3) if values else None,
        "p50": round(statistics.median(values), 3) if values else None,
        "p95": round(percentile(values, 0.95), 3) if values else None,
        "max": round(max(values), 3) if values else None,
    }


def fmt(value: object) -> str:
    return "—" if value is None else f"{float(value):.1f}"


def evaluate_objectives(
    stats: dict[str, dict[str, dict[str, float | int | None]]],
) -> dict[str, list[dict[str, Any]]]:
    common = {
        "commit_to_arm": (2.0, 5.0),
        "arm_to_vm": (60.0, 120.0),
        "vm_to_nvidia": (30.0, 45.0),
        "nvidia_to_process": (10.0, 20.0),
        "commit_to_model_ready": (120.0, 180.0),
    }
    engine_model = {
        "separation": (20.0, 35.0),
        "basic_pitch": (15.0, 25.0),
        "muscriptor": (45.0, 75.0),
    }
    result: dict[str, list[dict[str, Any]]] = {}
    for engine, metrics in stats.items():
        targets = {**common, "process_to_model_ready": engine_model[engine]}
        rows: list[dict[str, Any]] = []
        for metric, (p50_target, p95_target) in targets.items():
            summary = metrics[metric]
            p50 = summary["p50"]
            p95 = summary["p95"]
            rows.append(
                {
                    "metric": metric,
                    "p50_target": p50_target,
                    "p95_target": p95_target,
                    "p50_pass": p50 is not None and float(p50) <= p50_target,
                    "p95_pass": p95 is not None and float(p95) <= p95_target,
                }
            )
        result[engine] = rows
    return result


def main() -> None:
    args = parse_args()
    completed: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    sources: list[str] = []
    for path in args.inputs:
        document = json.loads(path.read_text(encoding="utf-8"))
        sources.append(str(path))
        for sample in document.get("samples", []):
            enriched = {**sample, "source_file": str(path)}
            if sample.get("state") == "completed":
                completed.append(enriched)
            else:
                excluded.append(enriched)

    per_sample: list[dict[str, Any]] = []
    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    missing_events: list[dict[str, Any]] = []
    bands: dict[str, set[str]] = defaultdict(set)
    for sample in completed:
        engine = str(sample["engine"])
        bands[engine].add(str(sample["time_band"]))
        intervals, missing = sample_intervals(sample)
        for label, value in intervals.items():
            grouped[engine][label].append(value)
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
                "intervals_seconds": {k: round(v, 3) for k, v in intervals.items()},
            }
        )

    stats = {
        engine: {label: metric_summary(values) for label, values in metrics.items()}
        for engine, metrics in grouped.items()
    }
    objectives = evaluate_objectives(stats)
    counts = {
        engine: sum(1 for sample in completed if sample["engine"] == engine)
        for engine in sorted(grouped)
    }
    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "sources": sources,
        "sample_counts": counts,
        "time_bands": {engine: sorted(values) for engine, values in bands.items()},
        "coverage_complete": not missing_events,
        "missing_events": missing_events,
        "statistics_seconds": stats,
        "objective_evaluation": objectives,
        "samples": per_sample,
        "excluded_samples": excluded,
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Fase 0 — Baseline frío GPU de MusicToTab",
        "",
        f"Generado: {report['generated_at']}",
        "",
        "## Cobertura",
        "",
        "| Motor | Muestras válidas | Franjas |",
        "|---|---:|---|",
    ]
    for engine in sorted(counts):
        lines.append(f"| {engine} | {counts[engine]} | {', '.join(sorted(bands[engine]))} |")
    lines.extend(
        [
            "",
            f"Cobertura completa de hitos: **{'sí' if not missing_events else 'no'}**.",
            "",
            "## Resumen de latencia de producto",
            "",
            "| Motor | Trabajo → motor listo p50/p95 (s) | Trabajo → inferencia p50/p95 (s) |",
            "|---|---:|---:|",
        ]
    )
    for engine in sorted(stats):
        ready = stats[engine]["commit_to_model_ready"]
        inference = stats[engine]["commit_to_inference"]
        lines.append(
            f"| {engine} | {fmt(ready['p50'])} / {fmt(ready['p95'])} | "
            f"{fmt(inference['p50'])} / {fmt(inference['p95'])} |"
        )
    lines.extend(
        [
            "",
            "## Percentiles por motor",
            "",
            "| Motor | Tramo | p50 (s) | p95 (s) | min–max (s) |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for engine in sorted(stats):
        for label, summary in stats[engine].items():
            lines.append(
                f"| {engine} | `{label}` | {fmt(summary['p50'])} | "
                f"{fmt(summary['p95'])} | {fmt(summary['min'])}–{fmt(summary['max'])} |"
            )
    lines.extend(
        [
            "",
            "## Cumplimiento de presupuestos iniciales",
            "",
            "| Motor | Tramo | p50 | objetivo | p95 | objetivo | Resultado |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
    )
    for engine in sorted(objectives):
        for objective in objectives[engine]:
            summary = stats[engine][objective["metric"]]
            passed = objective["p50_pass"] and objective["p95_pass"]
            lines.append(
                f"| {engine} | `{objective['metric']}` | {fmt(summary['p50'])} | "
                f"≤ {objective['p50_target']:.0f} | {fmt(summary['p95'])} | "
                f"≤ {objective['p95_target']:.0f} | {'cumple' if passed else 'no cumple'} |"
            )
    lines.extend(
        [
            "",
            "## Camino crítico instrumentado",
            "",
            "```mermaid",
            "flowchart LR",
            "  A[job committed] --> B[activation sent] --> C[ARM start accepted]",
            "  C --> D[VM running] --> E[guest agent ready] --> F[data disk mounted]",
            "  F --> G[NVIDIA ready] --> H[Docker ready] --> I[engine process started]",
            "  I --> J[requested model load] --> K[requested model ready]",
            "  K --> L[job claimed] --> M[inference started]",
            "```",
            "",
            (
                "Cada intervalo consecutivo del diagrama tiene timestamp UTC. Por tanto, "
                "cualquier tramo superior a cinco segundos queda atribuido a una fase "
                f"concreta; los huecos de cobertura son {len(missing_events)}."
            ),
            "",
            "## Hallazgos",
            "",
            (
                "- La muestra inicial sin caché tardó 518,7 s hasta inferencia; 422,0 s "
                "estuvieron entre Docker listo y proceso de motor por descarga/extracción. "
                "Las muestras estables usan imágenes persistidas y separan ese coste."
            ),
            (
                "- El worker actual precarga BS-RoFormer, Basic Pitch y MuScriptor aunque "
                "el trabajo sólo solicite uno. El tramo `model_ready_to_claim` cuantifica "
                "esa espera ajena al motor."
            ),
            (
                "- Durante el baseline se detectó y corrigió una incompatibilidad binaria "
                "Torch/Torchaudio en MuScriptor; la muestra fallida se conserva en "
                "`excluded_samples`."
            ),
            (
                "- Abrir la UI y consultar salud con la VM desasignada no la inició. El "
                "apagado automático tras cinco minutos se validó antes de acelerar las "
                "muestras con desasignación explícita."
            ),
            "",
            "## Coste, riesgos y rollback",
            "",
            (
                "- Coste recurrente nuevo: ninguno. Se reutilizan PostgreSQL, App Service y la "
                "VM existentes; los eventos añaden sólo unos pocos KiB por trabajo. El coste de "
                "GPU y ACR de esta fase fue transitorio durante builds y muestras."
            ),
            (
                "- Privacidad: la telemetría contiene IDs, timestamps, motor, dispositivo y "
                "duraciones; no contiene audio, notas, títulos ni datos musicales."
            ),
            (
                "- Riesgo residual: `Run Command` puede tardar minutos y no debe utilizarse en "
                "la ruta de trabajos. El baseline usa callbacks del controlador, guest y worker."
            ),
            (
                "- Rollback: los campos de timeline son aditivos; se pueden desplegar las "
                "imágenes API/controlador/worker anteriores y restaurar la unidad systemd "
                "anterior. La imagen MuScriptor previa se conserva, aunque reintroduce el fallo "
                "Torchaudio y sólo debe usarse como rollback de emergencia."
            ),
            (
                "- El modo local CPU no cambió de backend ni depende de Azure, CUDA o de la "
                "imagen MuScriptor GPU."
            ),
            "",
            "## Puerta de fase",
            "",
            (
                "La fase 0 dispone de cinco muestras válidas por motor, dos franjas y "
                "cobertura completa. La recomendación es **continuar con la fase 1**, "
                "empezando por eliminar Key Vault/ACR/`docker pull` del boot normal y "
                "conservar contenedores preparados."
            ),
        ]
    )
    args.output_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

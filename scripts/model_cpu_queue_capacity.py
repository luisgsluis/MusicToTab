"""Modelo determinista de capacidad para el único benchmark quality CPU disponible.

No pretende sustituir una prueba de carga con canciones representativas. Convierte la medición
procedural versionada en escenarios de ráfaga reproducibles para decidir si hace falta más
infraestructura durante el prototipo.
"""

import argparse
import json
import math
from pathlib import Path
from typing import Any


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def model_scenario(song_count: int, service_seconds: float, cpu_threads: int) -> dict[str, Any]:
    waits = [index * service_seconds for index in range(song_count)]
    completions = [(index + 1) * service_seconds for index in range(song_count)]
    return {
        "songs": song_count,
        "arrival": "simultaneous_burst",
        "workers": 1,
        "worker_concurrency": 1,
        "queue_wait_seconds": {
            "min": min(waits),
            "p50": percentile(waits, 0.50),
            "p95": percentile(waits, 0.95),
            "max": max(waits),
        },
        "drain_seconds": max(completions),
        "cpu_core_seconds": song_count * service_seconds * cpu_threads,
        "recovery": (
            "La cola conserva el backlog en Redis; reiniciar worker-quality reanuda el drenaje."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    source = json.loads(args.benchmark.read_text(encoding="utf-8"))
    service_seconds = float(source["measurements"]["processing_seconds"])
    duration_seconds = float(source["input"]["duration_seconds"])
    cpu_threads = int(source["runtime"]["cpu_threads_configured"])
    result = {
        "schema_version": 1,
        "scope": "preliminary-synthetic-cpu-capacity-model",
        "source_benchmark": args.benchmark.as_posix(),
        "assumptions": {
            "song_duration_seconds": duration_seconds,
            "service_seconds": service_seconds,
            "end_to_end_rtf": service_seconds / duration_seconds,
            "cpu_threads_per_worker": cpu_threads,
            "quality_workers": 1,
            "quality_worker_concurrency": 1,
            "fast_and_publish_have_separate_queues": True,
            "monetary_cost": "not_applicable_local_hardware; use cpu_core_seconds",
        },
        "scenarios": [
            model_scenario(song_count, service_seconds, cpu_threads)
            for song_count in (1, 5, 20)
        ],
        "decision": {
            "prototype": "keep_single_quality_cpu_worker",
            "reason": "No concurrent user demand is in scope; queue growth is visible and bounded.",
            "revisit_when": "Representative jobs or an SLO reveal unacceptable p95 queue wait.",
        },
        "limitations": [
            "Deterministic model derived from a 2-second procedural fixture, not a live load test.",
            "It must not be extrapolated linearly to production songs without new measurements.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

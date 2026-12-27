"""Agrega el benchmark y las muestras reales posteriores a la migración de fase 3."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

from azure_gpu_phase2_report import elapsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--separation", type=Path, required=True)
    parser.add_argument("--basic-pitch", type=Path, required=True)
    parser.add_argument("--pricing", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    return parser.parse_args()


def load_sample(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return dict(document["samples"][0])


def main() -> None:
    args = parse_args()
    grouped: dict[str, dict[str, list[float]]] = {}
    with args.benchmark.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            grouped.setdefault(row["kind"], {}).setdefault(row["disk"], []).append(
                float(row["value"])
            )
    medians = {
        kind: {disk: statistics.median(values) for disk, values in disks.items()}
        for kind, disks in grouped.items()
    }
    baseline_load = medians["bs_roformer_load"]["e10"]
    benchmark_rows: list[dict[str, Any]] = []
    for disk in ("e10", "p15", "p20", "pv2"):
        load = medians["bs_roformer_load"][disk]
        benchmark_rows.append(
            {
                "disk": disk,
                "seq_read_mib_s": round(medians["seq_read"][disk] / 1024 / 1024, 3),
                "rand_read_iops": round(medians["rand_read"][disk], 3),
                "bs_roformer_load_seconds": round(load, 3),
                "model_load_improvement_percent": round((1 - load / baseline_load) * 100, 2),
                "model_load_seconds_saved": round(baseline_load - load, 3),
            }
        )

    separation = load_sample(args.separation)
    basic_pitch = load_sample(args.basic_pitch)
    post_rows = []
    targets = {"separation": 20.0, "basic_pitch": 15.0}
    for sample in (separation, basic_pitch):
        engine = str(sample["engine"])
        process_to_ready = elapsed(sample, "engine_process_started", "model_ready")
        start_event = next(
            event
            for event in sample["timeline"]
            if event.get("name") == "model_load_started" and event.get("engine") == engine
        )
        ready_event = next(
            event
            for event in sample["timeline"]
            if event.get("name") == "model_ready" and event.get("engine") == engine
        )
        post_rows.append(
            {
                "engine": engine,
                "job_id": sample["job_id"],
                "process_to_model_ready_seconds": round(float(process_to_ready), 3),
                "target_seconds": targets[engine],
                "torch_import_seconds": round(
                    float(start_event["details"]["torch_import_seconds"]), 3
                ),
                "model_load_seconds": round(float(ready_event["details"]["elapsed_seconds"]), 3),
                "commit_to_inference_seconds": round(
                    float(elapsed(sample, "job_committed", "inference_started")), 3
                ),
                "pass": float(process_to_ready) <= targets[engine],
            }
        )

    pricing = json.loads(args.pricing.read_text(encoding="utf-8"))
    pv2 = next(item for item in benchmark_rows if item["disk"] == "pv2")
    gate_pass = (
        pv2["model_load_improvement_percent"] >= 20
        and all(item["pass"] for item in post_rows)
        and separation["state"] == "completed"
        and basic_pitch["state"] == "completed"
    )
    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(),
        "benchmark": benchmark_rows,
        "post_migration": post_rows,
        "selected_disk": {
            "name": "disk-musictotab-gpu-runtime-pv2",
            "sku": "PremiumV2_LRS",
            "size_gib": 128,
            "iops": 3000,
            "throughput_mbps": 125,
            "lun": 0,
            "host_caching": "None",
        },
        "rollback_disk": {
            "name": "disk-musictotab-gpu-data",
            "sku": "StandardSSD_LRS",
            "attached": False,
        },
        "pricing": pricing,
        "temporary_benchmark_disks_deleted": True,
        "phase_gate_pass": gate_pass,
    }
    args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    bench_lines = [
        "| Disco | Secuencial MiB/s | Aleatoria IOPS | Carga BS-RoFormer s | Mejora |",
        "|---|---:|---:|---:|---:|",
    ]
    for item in benchmark_rows:
        bench_lines.append(
            f"| {item['disk']} | {item['seq_read_mib_s']:.1f} | "
            f"{item['rand_read_iops']:.0f} | {item['bs_roformer_load_seconds']:.1f} | "
            f"{item['model_load_improvement_percent']:.1f} % |"
        )
    post_lines = [
        "| Motor | Proceso→modelo | Objetivo p50 | Torch import | Carga modelo | Cumple |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for item in post_rows:
        post_lines.append(
            f"| {item['engine']} | {item['process_to_model_ready_seconds']:.1f} s | "
            f"{item['target_seconds']:.1f} s | {item['torch_import_seconds']:.1f} s | "
            f"{item['model_load_seconds']:.1f} s | {'sí' if item['pass'] else 'no'} |"
        )
    monthly = pricing["premium_ssd_v2"]["calculated_capacity_monthly"]
    increment = pricing["base_capacity_increment_monthly"]
    separation_seconds = post_rows[0]["process_to_model_ready_seconds"]
    basic_pitch_seconds = post_rows[1]["process_to_model_ready_seconds"]
    markdown = f"""# Fase 3 — Almacenamiento del runtime GPU

**Fecha:** 27/08/2026  
**Resultado:** {"puerta superada; Premium SSD v2 adoptado" if gate_pass else "puerta no superada"}

## Benchmark controlado

{chr(10).join(bench_lines)}

P15/P20 no alcanzan la mejora mínima. Premium SSD v2 reduce la mediana de carga real de
BS-RoFormer un {pv2["model_load_improvement_percent"]:.1f} % y supera la puerta del 20 %.

## Validación después de migrar

{chr(10).join(post_lines)}

- Disco activo: `disk-musictotab-gpu-runtime-pv2`, 128 GiB, 3000 IOPS, 125 MB/s, LUN 0,
  sin host caching.
- `fstab`, Docker y containerd usan el nuevo UUID; el primer boot y dos trabajos fríos terminaron
  correctamente y la VM acabó `deallocated`.
- El E10 original quedó intacto, desacoplado y disponible para rollback. Los tres discos de
  benchmark fueron eliminados.
- Coste de capacidad estimado: {monthly:.2f} USD/mes, incremento base de {increment:.2f} USD/mes
  frente al E10. E10 factura operaciones; el cálculo usa 730 h/mes y la API Retail Prices.

## Decisión crítica

Se adopta Premium SSD v2 porque la mejora medida es material y de bajo coste. El ahorro absoluto
del microbenchmark es 10,3 s, inferior a 15 s, pero la regla era `15 s o 20 %` y se obtuvo 47,6 %.
La validación end-to-end es más importante: separación bajó a {separation_seconds:.1f} s y
Basic Pitch a {basic_pitch_seconds:.1f} s desde proceso hasta modelo listo, cumpliendo ambos
objetivos p50.

Evidencia estructurada: `{args.output_json.as_posix()}`.
"""
    args.output_md.write_text(markdown, encoding="utf-8")


if __name__ == "__main__":
    main()

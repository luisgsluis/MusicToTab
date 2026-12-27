"""Harness determinista de evaluación musical (IM-301/302). Sólo biblioteca estándar."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ONSET_TOLERANCE_SECONDS = 0.05
HIGHER_IS_BETTER = {
    "note_f1",
    "note_precision",
    "note_recall",
    "drum_f1",
    "beat_f1",
    "downbeat_f1",
    "tablature_exact",
    "sdr_db",
    "si_sdr_db",
    "sir_db",
    "sar_db",
}
CALIBRATION_BINS = 10
FALSE_ACCEPT_COST = 4.0
REVIEW_COST = 1.0


class EvaluationError(ValueError):
    pass


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvaluationError(f"No se pudo leer JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise EvaluationError(f"{path} debe contener un objeto JSON")
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_manifest(manifest: dict[str, Any], root: Path, *, verify_assets: bool) -> None:
    if manifest.get("schema_version") != 1:
        raise EvaluationError("schema_version debe ser 1")
    dataset = manifest.get("dataset")
    if not isinstance(dataset, dict):
        raise EvaluationError("dataset es obligatorio")
    for field in ("name", "version", "license", "rights_basis"):
        value = dataset.get(field)
        if not isinstance(value, str) or not value.strip() or value.startswith("REPLACE_"):
            raise EvaluationError(f"dataset.{field} debe declarar un valor real")
    if not isinstance(dataset.get("redistributable"), bool):
        raise EvaluationError("dataset.redistributable debe ser booleano")

    items = manifest.get("items")
    splits = manifest.get("splits")
    if not isinstance(items, list) or not items or not isinstance(splits, dict):
        raise EvaluationError("items y splits son obligatorios")
    ids = [item.get("id") for item in items if isinstance(item, dict)]
    if len(ids) != len(items) or len(set(ids)) != len(ids):
        raise EvaluationError("cada item debe tener un id único")
    split_ids: list[str] = []
    for split in ("train", "validation", "test"):
        values = splits.get(split)
        if not isinstance(values, list):
            raise EvaluationError(f"splits.{split} debe ser una lista")
        split_ids.extend(values)
    if len(split_ids) != len(set(split_ids)) or set(split_ids) != set(ids):
        raise EvaluationError("cada item debe aparecer exactamente en una partición")

    split_by_id = {
        item_id: split
        for split in ("train", "validation", "test")
        for item_id in splits[split]
    }
    group_splits: dict[str, set[str]] = defaultdict(set)
    for item in items:
        group_id = item.get("group_id")
        if not isinstance(group_id, str) or not group_id:
            raise EvaluationError(f"{item['id']}: group_id es obligatorio")
        group_splits[group_id].add(split_by_id[item["id"]])
    leaked_groups = [group for group, assigned in group_splits.items() if len(assigned) > 1]
    if leaked_groups:
        raise EvaluationError(f"fuga entre splits para group_id: {', '.join(leaked_groups)}")

    for item in items:
        audio = item.get("audio", {})
        tags = item.get("tags", {})
        required_tags = (
            "genre",
            "instrumentation",
            "difficulty",
            "density",
            "tempo_band",
            "tuning",
            "meter",
            "mix_quality",
        )
        if not all(tags.get(field) for field in required_tags):
            raise EvaluationError(f"{item['id']}: faltan etiquetas de estratificación")
        annotation_path = root / str(item.get("annotations", ""))
        if not annotation_path.is_file():
            raise EvaluationError(f"{item['id']}: no existe {annotation_path}")
        digest = audio.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64:
            raise EvaluationError(f"{item['id']}: sha256 inválido")
        if not isinstance(audio.get("duration_seconds"), (int, float)):
            raise EvaluationError(f"{item['id']}: duration_seconds inválido")
        if verify_assets:
            audio_path = root / str(audio.get("path", ""))
            if not audio_path.is_file() or sha256_file(audio_path) != digest:
                raise EvaluationError(f"{item['id']}: audio ausente o hash incorrecto")


def _match_events(
    reference: list[dict[str, Any]],
    predicted: list[dict[str, Any]],
    *,
    time_field: str,
    class_field: str | None,
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], int, int]:
    candidates: list[tuple[float, int, int]] = []
    for ref_index, ref in enumerate(reference):
        for pred_index, pred in enumerate(predicted):
            if class_field and ref.get(class_field) != pred.get(class_field):
                continue
            delta = abs(float(ref[time_field]) - float(pred[time_field]))
            if delta <= ONSET_TOLERANCE_SECONDS:
                candidates.append((delta, ref_index, pred_index))
    matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    used_reference: set[int] = set()
    used_prediction: set[int] = set()
    for _delta, ref_index, pred_index in sorted(candidates):
        if ref_index in used_reference or pred_index in used_prediction:
            continue
        used_reference.add(ref_index)
        used_prediction.add(pred_index)
        matches.append((reference[ref_index], predicted[pred_index]))
    return matches, len(predicted) - len(matches), len(reference) - len(matches)


def _classification(matches: int, false_positive: int, false_negative: int) -> dict[str, float]:
    precision = matches / (matches + false_positive) if matches + false_positive else 1.0
    recall = matches / (matches + false_negative) if matches + false_negative else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def _prediction_confidence(prediction: dict[str, Any]) -> float | None:
    direct = prediction.get("confidence")
    if isinstance(direct, (int, float)) and not isinstance(direct, bool):
        return min(1.0, max(0.0, float(direct)))
    components = [
        prediction.get(name)
        for name in ("onset_confidence", "pitch_confidence", "duration_confidence")
        if isinstance(prediction.get(name), (int, float))
        and not isinstance(prediction.get(name), bool)
    ]
    if not components:
        return None
    return min(1.0, max(0.0, statistics.fmean(float(value) for value in components)))


def calibration_summary(
    samples: list[dict[str, Any]],
    *,
    bins: int = CALIBRATION_BINS,
    false_accept_cost: float = FALSE_ACCEPT_COST,
    review_cost: float = REVIEW_COST,
) -> dict[str, Any]:
    """Calcula ECE/Brier y un umbral mínimo de coste para la cola de revisión preliminar."""
    if not samples:
        return {
            "sample_count": 0,
            "brier": None,
            "ece": None,
            "review_threshold": None,
            "expected_cost_per_prediction": None,
            "auto_accept_rate": None,
            "auto_accept_precision": None,
            "false_accept_cost": false_accept_cost,
            "review_cost": review_cost,
            "bins": [],
        }
    normalized = [
        (min(1.0, max(0.0, float(sample["confidence"]))), bool(sample["correct"]))
        for sample in samples
    ]
    brier = statistics.fmean(
        (confidence - float(correct)) ** 2 for confidence, correct in normalized
    )
    bin_rows: list[dict[str, Any]] = []
    ece = 0.0
    for index in range(bins):
        lower = index / bins
        upper = (index + 1) / bins
        members = [
            (confidence, correct)
            for confidence, correct in normalized
            if lower <= confidence <= upper and (index == bins - 1 or confidence < upper)
        ]
        if not members:
            continue
        mean_confidence = statistics.fmean(confidence for confidence, _correct in members)
        accuracy = statistics.fmean(float(correct) for _confidence, correct in members)
        ece += len(members) / len(normalized) * abs(accuracy - mean_confidence)
        bin_rows.append(
            {
                "lower": lower,
                "upper": upper,
                "count": len(members),
                "mean_confidence": mean_confidence,
                "accuracy": accuracy,
            }
        )

    thresholds = sorted({0.0, 1.0, *(confidence for confidence, _correct in normalized)})
    candidates: list[tuple[float, float, int, int]] = []
    for threshold in thresholds:
        accepted = [item for item in normalized if item[0] >= threshold]
        reviewed = [item for item in normalized if item[0] < threshold]
        false_accepts = sum(not correct for _confidence, correct in accepted)
        cost = (false_accepts * false_accept_cost + len(reviewed) * review_cost) / len(normalized)
        candidates.append((cost, threshold, len(accepted), false_accepts))
    expected_cost, threshold, accepted_count, false_accepts = min(
        candidates,
        key=lambda item: (item[0], -item[1]),
    )
    return {
        "sample_count": len(normalized),
        "brier": brier,
        "ece": ece,
        "review_threshold": threshold,
        "expected_cost_per_prediction": expected_cost,
        "auto_accept_rate": accepted_count / len(normalized),
        "auto_accept_precision": (
            (accepted_count - false_accepts) / accepted_count if accepted_count else 1.0
        ),
        "false_accept_cost": false_accept_cost,
        "review_cost": review_cost,
        "bins": bin_rows,
    }


def evaluate_item(
    item: dict[str, Any], reference: dict[str, Any], prediction: dict[str, Any]
) -> dict[str, Any]:
    ref_notes = list(reference.get("notes", []))
    pred_notes = list(prediction.get("notes", []))
    note_matches, note_fp, note_fn = _match_events(
        ref_notes,
        pred_notes,
        time_field="onset_seconds",
        class_field="pitch_midi",
    )
    note_scores = _classification(len(note_matches), note_fp, note_fn)
    matched_predictions = {id(prediction) for _reference, prediction in note_matches}
    calibration_samples = [
        {"confidence": confidence, "correct": id(prediction) in matched_predictions}
        for prediction in pred_notes
        if (confidence := _prediction_confidence(prediction)) is not None
    ]
    duration_errors = [
        abs(float(ref.get("duration_seconds", 0)) - float(pred.get("duration_seconds", 0)))
        for ref, pred in note_matches
    ]

    ref_drums = list(reference.get("drums", []))
    pred_drums = list(prediction.get("drums", []))
    drum_matches, drum_fp, drum_fn = _match_events(
        ref_drums,
        pred_drums,
        time_field="onset_seconds",
        class_field="drum_class",
    )
    drum_scores = _classification(len(drum_matches), drum_fp, drum_fn)
    drum_class_scores: dict[str, float] = {}
    drum_classes = sorted(
        {str(event.get("drum_class")) for event in [*ref_drums, *pred_drums]}
    )
    for drum_class in drum_classes:
        class_reference = [event for event in ref_drums if event.get("drum_class") == drum_class]
        class_prediction = [
            event for event in pred_drums if event.get("drum_class") == drum_class
        ]
        class_matches, class_fp, class_fn = _match_events(
            class_reference,
            class_prediction,
            time_field="onset_seconds",
            class_field=None,
        )
        safe_class = "".join(character if character.isalnum() else "_" for character in drum_class)
        drum_class_scores[f"drum_f1_{safe_class}"] = _classification(
            len(class_matches), class_fp, class_fn
        )["f1"]

    ref_beats = list(reference.get("beats", []))
    pred_beats = list(prediction.get("beats", []))
    beat_matches, beat_fp, beat_fn = _match_events(
        ref_beats,
        pred_beats,
        time_field="time_seconds",
        class_field=None,
    )
    beat_scores = _classification(len(beat_matches), beat_fp, beat_fn)
    ref_downbeats = [beat for beat in ref_beats if beat.get("downbeat")]
    pred_downbeats = [beat for beat in pred_beats if beat.get("downbeat")]
    downbeat_matches, downbeat_fp, downbeat_fn = _match_events(
        ref_downbeats,
        pred_downbeats,
        time_field="time_seconds",
        class_field=None,
    )
    downbeat_scores = _classification(len(downbeat_matches), downbeat_fp, downbeat_fn)

    ref_tab = {
        (entry.get("onset_seconds"), entry.get("pitch_midi")): entry
        for entry in reference.get("tablature", [])
    }
    pred_tab = {
        (entry.get("onset_seconds"), entry.get("pitch_midi")): entry
        for entry in prediction.get("tablature", [])
    }
    common_tab = sorted(set(ref_tab) & set(pred_tab))
    tab_exact = sum(
        ref_tab[key].get("string") == pred_tab[key].get("string")
        and ref_tab[key].get("fret") == pred_tab[key].get("fret")
        for key in common_tab
    )
    tab_denominator = max(len(ref_tab), len(pred_tab), 1)
    invalid_tab = sum(
        not 1 <= int(entry.get("string", 0)) <= 7
        or not 0 <= int(entry.get("fret", -1)) <= 24
        for entry in pred_tab.values()
    )

    duration = float(item["audio"]["duration_seconds"])
    resources = prediction.get("resources", {})
    processing_seconds = float(resources.get("processing_seconds", 0))
    tempo_error = None
    if reference.get("tempo_bpm") is not None and prediction.get("tempo_bpm") is not None:
        tempo_error = abs(float(reference["tempo_bpm"]) - float(prediction["tempo_bpm"]))

    return {
        "id": item["id"],
        "tags": item["tags"],
        "duration_seconds": duration,
        "metrics": {
            "note_precision": note_scores["precision"],
            "note_recall": note_scores["recall"],
            "note_f1": note_scores["f1"],
            "duration_mae_seconds": statistics.fmean(duration_errors) if duration_errors else None,
            "drum_f1": drum_scores["f1"],
            **drum_class_scores,
            "beat_f1": beat_scores["f1"],
            "downbeat_f1": downbeat_scores["f1"],
            "tempo_mae_bpm": tempo_error,
            "tablature_exact": tab_exact / tab_denominator,
            "tablature_invalid_rate": invalid_tab / max(len(pred_tab), 1),
            "rtf": processing_seconds / duration if processing_seconds else None,
            "peak_memory_mb": resources.get("peak_memory_mb"),
            "gpu_memory_mb": resources.get("gpu_memory_mb"),
            **prediction.get("separation_metrics", {}),
        },
        "counts": {
            "reference_notes": len(ref_notes),
            "predicted_notes": len(pred_notes),
            "matched_notes": len(note_matches),
            "matched_drums": len(drum_matches),
        },
        "_calibration_samples": calibration_samples,
    }


def _mean_metrics(items: list[dict[str, Any]]) -> dict[str, float]:
    values: dict[str, list[float]] = defaultdict(list)
    for item in items:
        for name, value in item["metrics"].items():
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
            ):
                values[name].append(float(value))
    return {name: statistics.fmean(metric_values) for name, metric_values in sorted(values.items())}


def evaluate_manifest(
    manifest_path: Path,
    predictions_path: Path,
    *,
    split: str = "test",
    verify_assets: bool = False,
) -> dict[str, Any]:
    manifest = load_json(manifest_path)
    validate_manifest(manifest, manifest_path.parent, verify_assets=verify_assets)
    predictions = load_json(predictions_path)
    predicted_items = predictions.get("items")
    if not isinstance(predicted_items, dict):
        raise EvaluationError("predictions.items debe ser un objeto indexado por id")

    wanted = set(manifest["splits"].get(split, []))
    results: list[dict[str, Any]] = []
    for item in manifest["items"]:
        if item["id"] not in wanted:
            continue
        if item["id"] not in predicted_items:
            raise EvaluationError(f"Falta predicción para {item['id']}")
        reference = load_json(manifest_path.parent / item["annotations"])
        results.append(evaluate_item(item, reference, predicted_items[item["id"]]))
    if not results:
        raise EvaluationError(f"La partición {split} está vacía")

    calibration_samples = [
        sample for result in results for sample in result.pop("_calibration_samples")
    ]
    calibration = calibration_summary(calibration_samples)
    aggregate = _mean_metrics(results)
    if calibration["brier"] is not None:
        aggregate["note_confidence_brier"] = calibration["brier"]
        aggregate["note_confidence_ece"] = calibration["ece"]

    stratified: dict[str, dict[str, dict[str, float]]] = {}
    for tag in (
        "genre",
        "instrumentation",
        "difficulty",
        "density",
        "tempo_band",
        "tuning",
        "meter",
        "mix_quality",
    ):
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for result in results:
            groups[str(result["tags"][tag])].append(result)
        stratified[tag] = {name: _mean_metrics(group) for name, group in sorted(groups.items())}
    return {
        "schema_version": 1,
        "dataset": manifest["dataset"],
        "split": split,
        "run": predictions.get("run", {}),
        "aggregate": dict(sorted(aggregate.items())),
        "calibration": calibration,
        "stratified": stratified,
        "items": results,
    }


def compare_baseline(
    result: dict[str, Any], baseline: dict[str, Any], *, max_regression: float
) -> list[str]:
    regressions: list[str] = []
    for name, current in result.get("aggregate", {}).items():
        previous = baseline.get("aggregate", {}).get(name)
        if not isinstance(previous, (int, float)):
            continue
        delta = current - previous
        higher_is_better = name in HIGHER_IS_BETTER or name.startswith("drum_f1_")
        regressed = delta < -max_regression if higher_is_better else delta > max_regression
        if regressed:
            regressions.append(f"{name}: baseline={previous:.6f}, actual={current:.6f}")
    return regressions


def render_html(result: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr><th>{html.escape(name)}</th><td>{value:.6f}</td></tr>"
        for name, value in result["aggregate"].items()
    )
    item_rows = "".join(
        "<tr>"
        f"<td>{html.escape(item['id'])}</td>"
        f"<td>{item['metrics'].get('note_f1', 0):.4f}</td>"
        f"<td>{item['metrics'].get('drum_f1', 0):.4f}</td>"
        f"<td>{item['metrics'].get('beat_f1', 0):.4f}</td>"
        "</tr>"
        for item in result["items"]
    )
    calibration = result.get("calibration", {})
    calibration_rows = "".join(
        f"<tr><th>{html.escape(name)}</th><td>{html.escape(str(value))}</td></tr>"
        for name, value in calibration.items()
        if name != "bins"
    )
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Evaluación MusicToTab</title><style>
body{{font:16px system-ui;max-width:1000px;margin:40px auto;padding:0 20px;color:#172033}}
table{{border-collapse:collapse;width:100%;margin:16px 0}}
th,td{{padding:8px;border:1px solid #ccd3df;text-align:left}}
th{{background:#f2f5f9}}code{{background:#eef2f7;padding:2px 5px}}
</style></head><body><h1>Evaluación MusicToTab</h1>
<p>Dataset <strong>{html.escape(result['dataset']['name'])}</strong> · split
<code>{html.escape(result['split'])}</code> · {len(result['items'])} piezas.</p>
<h2>Métricas agregadas</h2><table>{rows}</table>
<h2>Calibración de confianza</h2><table>{calibration_rows}</table>
<h2>Resultados por pieza</h2><table><thead><tr>
<th>ID</th><th>Note F1</th><th>Drum F1</th><th>Beat F1</th>
</tr></thead><tbody>{item_rows}</tbody></table>
</body></html>"""


def write_reports(result: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "evaluation.json"
    html_path = output_dir / "evaluation.html"
    json_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    html_path.write_text(render_html(result), encoding="utf-8")
    return json_path, html_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--split", default="test")
    parser.add_argument("--verify-assets", action="store_true")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--max-regression", type=float, default=0.02)
    args = parser.parse_args(argv)
    try:
        result = evaluate_manifest(
            args.manifest,
            args.predictions,
            split=args.split,
            verify_assets=args.verify_assets,
        )
        json_path, html_path = write_reports(result, args.output_dir)
        print(f"JSON: {json_path}")
        print(f"HTML: {html_path}")
        if args.baseline:
            regressions = compare_baseline(
                result,
                load_json(args.baseline),
                max_regression=args.max_regression,
            )
            if regressions:
                print("Regresiones detectadas:", file=sys.stderr)
                print("\n".join(f"- {item}" for item in regressions), file=sys.stderr)
                return 2
    except EvaluationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

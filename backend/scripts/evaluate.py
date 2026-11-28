"""Run frozen image-only and known-scene comparisons. The scorer alone opens truth."""

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from uuid import UUID

from app.config import DEFAULT_CONFIG
from app.intent import understand
from app.math_engine import answer, calibrate
from app.providers import RESPONSE_MAX_OUTPUT_TOKENS, Providers
from app.schemas import Axes, Box, Estimate, Point, Quality, Scene, Series, SeriesID, Size, Tick, Versions
from app.vision import ocr_version

from .freeze import hashes, manifest_rows, sha, source_hashes
from .predict import ATTEMPTS_PER_REQUEST, CLOUD_CONDITIONS

CONDITIONS = ("B", "C", "B-no-third", "B-no-sensitivity", *CLOUD_CONDITIONS)
ANSWERED = {"answered", "no_visible_intersection"}
REFUSED = {"uncertain", "unsupported", "needs_review", "out_of_domain"}
PRICED_MODEL = "gpt-6.2-sol"
INPUT_TOKEN_ESTIMATE = 8192
INPUT_USD_PER_MILLION = 2
OUTPUT_USD_PER_MILLION = 10


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def csv_file(path: Path, data: list[dict]) -> None:
    if not data:
        path.write_text("")
        return
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def _inputs(path: Path) -> list[dict]:
    prompts: dict[str, list[dict]] = defaultdict(list)
    for question in lines(path / "questions.jsonl"):
        if set(question) != {"image_id", "question_id", "question_text"}:
            raise ValueError("unexpected fields in inference input")
        prompts[question["image_id"]].append(question)
    image_rows = []
    for row in manifest_rows(path):
        image = (path / row["image_path"]).resolve()
        if sha(image) != row["image_sha256"]:
            raise ValueError("image hash mismatch")
        image_rows.append(
            {
                "image_id": row["image_id"],
                "image": str(image),
                "questions": prompts[row["image_id"]],
                "source": row.get("source_type", "synthetic"),
            }
        )
    return image_rows


def cloud_plan(images: list[dict], conditions: list[str]) -> dict:
    planned = {
        label: (sum(len(row["questions"]) for row in images) if label == "A" else len(images))
        for label in conditions
        if label in CLOUD_CONDITIONS
    }
    attempts = {label: count * ATTEMPTS_PER_REQUEST for label, count in planned.items()}
    estimate = (
        sum(attempts.values())
        * (INPUT_TOKEN_ESTIMATE * INPUT_USD_PER_MILLION + RESPONSE_MAX_OUTPUT_TOKENS * OUTPUT_USD_PER_MILLION)
        / 1_000_000
    )
    return {
        "model": PRICED_MODEL,
        "images": [row["image_id"] for row in images],
        "requests": planned,
        "maximum_attempts": attempts,
        "estimated_input_tokens_per_attempt": INPUT_TOKEN_ESTIMATE,
        "maximum_output_tokens_per_attempt": RESPONSE_MAX_OUTPUT_TOKENS,
        "estimated_usd_with_retries": estimate,
        "price_source": "https://developers.openai.com/api/docs/models/gpt-6.2-sol",
    }


def _known_scene(gold: dict) -> Scene:
    """Evaluator-only exact renderer geometry. No human correction is implied."""
    axes = []
    raw_box = gold["plot_box_px"]
    # Keep subpixel truth for mappings, while the displayed bounding box is integral.
    for name, sides in (("x", ("left", "right")), ("y", ("top", "bottom"))):
        raw = gold["axis_truth"][name]
        ticks = [
            Tick(pixel=pixel, value=value, evidence_id=f"{name}-{i}")
            for i, (pixel, value) in enumerate(zip(raw["tick_pixel_centers"], raw["tick_values"]))
        ]
        fitted_axis = calibrate(ticks, (raw_box[sides[0]], raw_box[sides[1]]), name, teacher=True)
        axes.append(fitted_axis)
    xa, ya = axes
    assert xa.mapping and ya.mapping
    lx, ly = xa.mapping, ya.mapping
    series = []
    names: tuple[SeriesID, SeriesID] = ("series_a", "series_b")
    for id, label in zip(names, ("A", "B")):
        raw = gold["series_truth"][label]
        interval = raw["visible_x_interval"]
        estimate = Estimate(m=raw["slope"], b=raw["intercept"])
        start, end = [Point(x=(x - lx.b) / lx.a, y=(estimate.at(x) - ly.b) / ly.a) for x in interval]
        series.append(
            Series(
                id=id,
                display_name=label,
                color_hex=gold["series_color_assignment"][label],
                estimate=estimate,
                visible_x_intervals=[tuple(interval)],
                fit_residual_px=0,
                pixel_endpoints=(start, end),
                error_px=1,
                point_count=2,
                evidence_ids=[],
            )
        )
    return Scene(
        session_id=UUID(int=0),
        title=gold["image_id"],
        image_sha256="",
        image_size=Size(width=gold["image_width_px"], height=gold["image_height_px"]),
        plot_box_px=Box(**{key: round(value) for key, value in raw_box.items()}),
        input_mode="teacher_prepared",
        axes=Axes(x=xa, y=ya),
        series=series,
        quality=Quality(status="ready", measured=False),
        versions=Versions(config_hash=DEFAULT_CONFIG.fingerprint),
    )


def teacher_diagnostic(truth: list[dict]) -> list[dict]:
    scenes: dict[str, Scene] = {}
    results = []
    exact = replace(DEFAULT_CONFIG, verify_sensitivity=False)
    for g in truth:
        if not g["eligible_p0"]:
            continue
        image_id = g["image_id"]
        if image_id not in scenes:
            scenes[image_id] = _known_scene(g)
        scene = scenes[image_id]
        started = perf_counter()
        intent = understand(g["question_text"], scene, None)
        result = answer(scene, intent, config=exact)
        results.append(
            {
                "image_id": image_id,
                "question_id": g["question_id"],
                "condition": "C",
                "status": result.status,
                "values": result.values.model_dump(),
                "intent": result.intent.model_dump(),
                "reason_codes": result.reason_codes,
                "elapsed_ms": (perf_counter() - started) * 1000,
                "remote_calls": 0,
                "cost": 0,
            }
        )
    return results


def _axes_match(scene: dict, truth: dict) -> bool:
    for key, axis in scene.get("axes", {}).items():
        if not axis["mapping"]:
            return False
        gold = truth["axis_truth"][key]
        mapping = axis["mapping"]
        err = max(
            abs(mapping["a"] * p + mapping["b"] - v)
            for p, v in zip(gold["tick_pixel_centers"], gold["tick_values"])
        )
        if err > 0.1 * min(abs(b - a) for a, b in zip(gold["tick_values"], gold["tick_values"][1:])):
            return False
    return bool(scene.get("axes"))


def score(predictions: list[dict], truth: list[dict]) -> tuple[dict, list[dict]]:
    expected = {row["question_id"]: row for row in truth}
    rows = []
    errors = []
    parse_times = {}
    axis_images = {}
    question_times = []
    counts: Counter = Counter()
    for pred in predictions:
        gold = expected[pred["question_id"]]
        eligible = gold["eligible_p0"]
        status, values = pred["status"], pred["values"]
        has_numbers = any(values.get(key) is not None for key in ("x", "y"))
        answered = status in ANSWERED
        correct = False
        xerr = yerr = None
        intent = pred.get("intent", {})
        expected_series = {"A": "series_a", "B": "series_b"}.get(gold["series_id_gold"])
        intent_correct = bool(intent) and intent["intent"] == gold["intent_gold"]
        if "parse_ms" in pred:
            parse_times[pred["image_id"]] = pred["parse_ms"]
        if status != "NOT_RUN":
            question_times.append(pred["elapsed_ms"])
        if eligible:
            counts["eligible"] += 1
            counts["answered"] += answered
            if pred.get("scene"):
                passed = pred["scene"]["quality"]["status"] == "ready"
                axis_images[pred["image_id"]] = (
                    passed,
                    _axes_match(pred["scene"], gold) if passed else False,
                )
            if gold["gold_status"] == "no_visible_intersection":
                correct = status == "no_visible_intersection" and not has_numbers
            elif status == "answered":
                yerr = abs(values["y"] - gold["gold_y"]) if values.get("y") is not None else None
                if gold["intent_gold"] == "read_y":
                    xerr = abs(values["x"] - gold["x_requested"]) if values.get("x") is not None else None
                    matches = values.get("series_id") == expected_series and xerr is not None and xerr <= 1e-5
                    intent_correct = (
                        intent_correct
                        and bool(intent.get("series_ids") == [expected_series])
                        and bool(
                            intent.get("x") is not None and abs(intent["x"] - gold["x_requested"]) <= 1e-5
                        )
                    )
                else:
                    xerr = abs(values["x"] - gold["gold_x"]) if values.get("x") is not None else None
                    matches = xerr is not None and xerr <= gold["tolerance_x"]
                correct = matches and yerr is not None and yerr <= gold["tolerance_y"]
            counts["correct"] += correct
            counts["intent_correct"] += intent_correct
        else:
            counts["out"] += 1
            correct = status in REFUSED and not has_numbers
            counts["safe_refusal"] += correct
            counts["unsupported_numeric"] += has_numbers
        if status == "NOT_RUN":
            counts["not_run"] += 1
        yy = gold["axis_truth"]["y"]["limits"]
        norm = yerr / (yy[1] - yy[0]) if yerr is not None else None
        row = {
            "image_id": pred["image_id"],
            "question_id": pred["question_id"],
            "eligible": eligible,
            "class": gold["scene_class"],
            "status": status,
            "expected": gold["gold_status"],
            "answered": answered,
            "correct": correct,
            "intent_correct": intent_correct,
            "absolute_x_error": xerr,
            "absolute_y_error": yerr,
            "normalized_y_error": norm,
            "reason": "|".join(pred.get("reason_codes", [])),
            "parse_ms": pred.get("parse_ms"),
            "elapsed_ms": pred["elapsed_ms"],
        }
        rows.append(row)
        if not correct:
            errors.append(row)

    def ratio(num: int, denom: int) -> float | None:
        return num / denom if denom else None

    def timing(values: list[float]) -> dict:
        ordered = sorted(values)
        return {
            "n": len(ordered),
            "median_ms": statistics.median(ordered) if ordered else None,
            "p90_ms": ordered[max(0, (len(ordered) * 9 + 9) // 10 - 1)] if ordered else None,
        }

    wrong = counts["answered"] - counts["correct"]
    ready = sum(item[0] for item in axis_images.values())
    return (
        {
            "questions": len(rows),
            "images": len({row["image_id"] for row in rows}),
            "eligible": counts["eligible"],
            "answered": counts["answered"],
            "correct": counts["correct"],
            "wrong": wrong,
            "coverage": ratio(counts["answered"], counts["eligible"]),
            "success": ratio(counts["correct"], counts["eligible"]),
            "answered_error": ratio(wrong, counts["answered"]),
            "wrong_total": ratio(wrong, counts["eligible"]),
            "out": counts["out"],
            "safe_refusal": counts["safe_refusal"],
            "unsupported_numeric": counts["unsupported_numeric"],
            "not_run": counts["not_run"],
            "intent_correct": counts["intent_correct"],
            "axis_ready": ready,
            "axis_correct": sum(item[1] for item in axis_images.values()),
            "axis_wrong_ready": sum(item[0] and not item[1] for item in axis_images.values()),
            "parse_latency": timing(list(parse_times.values())),
            "question_latency": timing(question_times),
            "results_by_status": dict(Counter(row["status"] for row in rows)),
            "mean_abs_y_error": statistics.mean(vals)
            if (vals := [row["absolute_y_error"] for row in rows if row["absolute_y_error"] is not None])
            else None,
            "mean_norm_y_error": statistics.mean(norms)
            if (norms := [row["normalized_y_error"] for row in rows if row["normalized_y_error"] is not None])
            else None,
            "errors": len(errors),
            "compute_cost_usd": 0
            if predictions and predictions[0]["condition"] not in CLOUD_CONDITIONS
            else None,
        },
        rows,
    )


def evaluate(
    data: Path,
    frozen_path: Path,
    out: Path,
    conditions: list[str],
    workers: int,
    allow_cloud: bool,
    *,
    limit: int | None = None,
    dry_run: bool = False,
    max_estimated_cost: float | None = None,
) -> dict:
    frozen = json.loads(frozen_path.read_text())
    if frozen["dataset"] != hashes(data) or frozen["source_sha256"] != source_hashes():
        raise ValueError("data/code changed since freeze; create a separate run and freeze")
    if frozen["environment"]["ocr_model_sha256"] != ocr_version()[1]:
        raise ValueError("OCR weights changed since freeze")
    conditions = list(dict.fromkeys(conditions))
    images = _inputs(data)
    if limit is not None:
        if limit < 1 or limit > len(images):
            raise ValueError("limit must be between 1 and dataset size")
        # Spread the subset across the manifest, including both ends when possible.
        indexes = [0] if limit == 1 else [i * (len(images) - 1) // (limit - 1) for i in range(limit)]
        images = [images[i] for i in indexes]
    plan = cloud_plan(images, conditions)
    if dry_run:
        out.mkdir(parents=True, exist_ok=False)
        preview = {
            "run_id": out.name,
            "split": frozen["split"],
            "cloud_plan": plan,
            "conditions": {label: {"status": "NOT_RUN", "reason": "dry run"} for label in conditions},
        }
        dump(out / "manifest.json", frozen)
        dump(out / "summary.json", preview)
        return preview
    if allow_cloud and plan["requests"]:
        provider = Providers()
        if not provider.capabilities().vision_provider or provider.model != PRICED_MODEL:
            raise ValueError(f"cloud execution requires an enabled {PRICED_MODEL} API configuration")
        if provider.budget < sum(plan["maximum_attempts"].values()):
            raise ValueError("configured request budget is below the paired maximum attempts")
        if (
            max_estimated_cost is None
            or not math.isfinite(max_estimated_cost)
            or (max_estimated_cost < plan["estimated_usd_with_retries"])
        ):
            raise ValueError("explicit --max-estimated-cost USD must cover the planned estimate")
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "manifest.json", frozen)
    input_path = out / "inference-input.json"
    dump(input_path, images)
    predictions: dict[str, list[dict]] = {}
    try:
        for label in conditions:
            if label == "C" or (label in CLOUD_CONDITIONS and not allow_cloud):
                continue
            output = out / (label + "-predictions.jsonl")
            env = os.environ | {"OMP_THREAD_LIMIT": "1"}
            worker_flags = []
            if label in CLOUD_CONDITIONS:
                env["GRAPHVOICE_REQUEST_BUDGET"] = str(plan["maximum_attempts"][label])
                worker_flags = ["--allow-cloud"]
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.predict",
                    "--input",
                    str(input_path),
                    "--output",
                    str(output),
                    "--condition",
                    label,
                    "--workers",
                    str(workers),
                    *worker_flags,
                ],
                check=True,
                env=env,
            )
            predictions[label] = lines(output)
    finally:
        input_path.unlink(missing_ok=True)
    selected = {row["image_id"] for row in images}
    truth = [row for row in lines(data / "truth.jsonl") if row["image_id"] in selected]
    if "C" in conditions:
        predictions["C"] = teacher_diagnostic(truth)
        (out / "C-predictions.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in predictions["C"])
        )
    summary: dict = {"run_id": out.name, "split": frozen["split"], "conditions": {}, "cloud_plan": plan}
    dataset_sources = {row["image_id"]: row["source"] for row in images}
    all_scores = {}
    for label in conditions:
        if label not in predictions:
            summary["conditions"][label] = {"status": "NOT_RUN", "reason": "no authorized OpenAI API run"}
            continue
        stats, rows = score(predictions[label], truth)
        all_scores[label] = rows
        summary["conditions"][label] = {"status": "completed", **stats}
        for source in sorted(set(dataset_sources.values())):
            source_rows = [row for row in predictions[label] if dataset_sources[row["image_id"]] == source]
            if source_rows:
                summary["conditions"][label].setdefault("by_source", {})[source] = score(source_rows, truth)[
                    0
                ]
        if label in CLOUD_CONDITIONS:
            usage = json.loads((out / (label + "-usage.json")).read_text())
            input_tokens = sum(row.get("usage", {}).get("input_tokens", 0) for row in usage)
            output_tokens = sum(row.get("usage", {}).get("output_tokens", 0) for row in usage)
            summary["conditions"][label].update(
                {
                    "requests_attempted": len(usage),
                    "input_tokens_reported": input_tokens,
                    "output_tokens_reported": output_tokens,
                    "reported_token_cost_estimate_usd": (
                        input_tokens * INPUT_USD_PER_MILLION + output_tokens * OUTPUT_USD_PER_MILLION
                    )
                    / 1_000_000,
                }
            )
            if label == "B+VLM":
                outcomes = {row["image_id"]: row["candidate_status"] for row in predictions[label]}
                summary["conditions"][label]["candidate_outcomes_by_image"] = dict(Counter(outcomes.values()))
        csv_file(out / (label + "-scores.csv"), rows)
        csv_file(out / (label + "-errors.csv"), [row for row in rows if not row["correct"]])
    if "B" in all_scores:
        by_id = {row["question_id"]: row for row in all_scores["B"]}
        comparisons = []
        for label, rows in all_scores.items():
            if label == "B":
                continue
            for row in rows:
                base = by_id[row["question_id"]]
                if row["status"] != base["status"] or row["correct"] != base["correct"]:
                    comparisons.append(
                        {
                            "id": row["question_id"],
                            "condition": label,
                            "B_status": base["status"],
                            "B_correct": base["correct"],
                            "comparison_status": row["status"],
                            "comparison_correct": row["correct"],
                        }
                    )
        csv_file(out / "paired-differences.csv", comparisons)
    summary["output_hashes"] = {file.name: sha(file) for file in sorted(out.iterdir()) if file.is_file()}
    summary["paired_hash"] = hashlib.sha256(
        json.dumps(summary["output_hashes"], sort_keys=True).encode()
    ).hexdigest()
    dump(out / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="dataset directory")
    parser.add_argument("--freeze", type=Path, required=True)
    parser.add_argument("--condition", choices=CONDITIONS, action="append")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--runs", type=Path, default=Path("research/runs"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, help="same deterministic image subset for every condition")
    parser.add_argument(
        "--dry-run", action="store_true", help="verify freeze and plan costs without inference"
    )
    parser.add_argument("--max-estimated-cost", type=float, help="authorized planning limit in USD")
    parser.add_argument(
        "--allow-cloud", action="store_true", help="requires current explicit API budget approval"
    )
    args = parser.parse_args()
    if Path(args.run_id).name != args.run_id or args.run_id in {".", ".."}:
        parser.error("invalid run ID")
    print(
        json.dumps(
            evaluate(
                args.manifest,
                args.freeze,
                args.runs / args.run_id,
                args.condition or list(CONDITIONS),
                args.workers,
                args.allow_cloud,
                limit=args.limit,
                dry_run=args.dry_run,
                max_estimated_cost=args.max_estimated_cost,
            ),
            ensure_ascii=False,
        )
    )

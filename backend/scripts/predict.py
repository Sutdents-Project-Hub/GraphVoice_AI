"""Image-only prediction worker. Reads an input JSON containing only image paths and questions."""

import argparse
import hashlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from time import perf_counter, sleep
from uuid import UUID

from app.config import DEFAULT_CONFIG
from app.intent import understand
from app.math_engine import answer
from app.providers import Providers, ProviderUnavailable
from app.schemas import Scene
from app.vision import enrich_candidates, normalize, parse

SESSION = UUID(int=0)
CLOUD_CONDITIONS = ("A", "B+VLM")
ATTEMPTS_PER_REQUEST = 2


def summarize_scene(scene: Scene) -> dict:
    return {
        "quality": scene.quality.model_dump(mode="json"),
        "versions": scene.versions.model_dump(),
        "axes": scene.axes.model_dump(),
        "series": [series.model_dump() for series in scene.series],
        "mode": scene.input_mode,
        "box": scene.plot_box_px.model_dump() if scene.plot_box_px else None,
        "tick_evidence": [item.model_dump(mode="json") for item in scene.evidence if item.kind == "ocr_tick"],
    }


def cloud_call(provider: Providers, request: Callable[[], dict]) -> tuple[dict, str, list[dict]]:
    previous = len(provider.usage)
    try:
        return request(), "completed", provider.usage[previous:]
    except ProviderUnavailable:
        attempts = provider.usage[previous:]
        if attempts and attempts[-1].get("retryable"):
            sleep(1)
            try:
                return request(), "completed", provider.usage[previous:]
            except ProviderUnavailable:
                pass
        attempts = provider.usage[previous:]
        return {}, "error" if attempts else "NOT_RUN", attempts


def predict(item: dict, condition: str, provider: Providers | None = None) -> list[dict]:
    image_id = item["image_id"]
    png = Path(item["image"]).read_bytes()
    common = {
        "image_id": image_id,
        "condition": condition,
        "source": item.get("source", "synthetic"),
        "remote_calls": 0,
        "cost": 0,
    }
    if condition == "A":
        assert provider
        rows = []
        for question in item["questions"]:
            started = perf_counter()
            data, outcome, attempts = cloud_call(
                provider, partial(provider.direct_baseline, png, question["question_text"], {})
            )
            rows.append(
                {
                    **common,
                    "question_id": question["question_id"],
                    "status": data["status"] if outcome == "completed" else outcome,
                    "values": data,
                    "elapsed_ms": (perf_counter() - started) * 1000,
                    "remote_calls": len(attempts),
                    "usage": attempts,
                    "model": provider.model,
                    "effort": provider.effort or None,
                    "cost": None,
                }
            )
        return rows
    cfg = replace(
        DEFAULT_CONFIG,
        verify_third=condition != "B-no-third",
        verify_sensitivity=condition != "B-no-sensitivity",
    )
    started = perf_counter()
    parsed = parse(normalize(png), image_id, SESSION, cfg)
    local_parse_ms = (perf_counter() - started) * 1000
    candidate_stats = {}
    if condition == "B+VLM":
        assert provider
        candidates, outcome, attempts = cloud_call(provider, lambda: provider.extract_candidates(png))
        if outcome == "completed":
            parsed = enrich_candidates(parsed, candidates, provider.model)
        candidate_stats = {
            "candidate_status": outcome,
            "model": provider.model,
            "effort": provider.effort,
            "local_parse_ms": local_parse_ms,
        }
        common["cost"] = None
        common["remote_calls"] = len(attempts)
    parse_ms = (perf_counter() - started) * 1000
    scene = parsed.scene
    summary = summarize_scene(scene)
    scene_hash = hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
    rows = []
    for index, question in enumerate(item["questions"]):
        start_question = perf_counter()
        intent = understand(question["question_text"], scene, None)
        result = answer(scene, intent, config=cfg)
        candidate_status = candidate_stats.get("candidate_status", "completed")
        evaluated = candidate_status == "completed"
        rows.append(
            {
                **common,
                **candidate_stats,
                "remote_calls": common["remote_calls"] if index == 0 else 0,
                "question_id": question["question_id"],
                "status": result.status if evaluated else candidate_status,
                "values": result.values.model_dump() if evaluated else {},
                "intent": intent.model_dump(),
                "display_text": result.display_text if evaluated else "",
                "reason_codes": (result.reason_codes + scene.quality.reason_codes)
                if evaluated
                else ["CANDIDATE_PROVIDER_UNAVAILABLE"],
                "sensitivity": result.sensitivity.model_dump() if evaluated and result.sensitivity else None,
                "parse_ms": parse_ms,
                "elapsed_ms": (perf_counter() - start_question) * 1000,
                "scene_sha256": scene_hash,
                "scene": summary,
            }
        )
    return rows


def execute(input_file: Path, output: Path, condition: str, workers: int, allow_cloud: bool) -> None:
    images = json.loads(input_file.read_text())
    if condition in CLOUD_CONDITIONS:
        if not allow_cloud:
            raise ValueError("cloud execution requires --allow-cloud")
        provider = Providers()
        if not provider.capabilities().vision_provider:
            raise ValueError(f"{condition} NOT_RUN: OpenAI configuration unavailable")
        total = sum(len(row["questions"]) for row in images) if condition == "A" else len(images)
        if provider.budget < total:
            raise ValueError(f"{condition} NOT_RUN: request limit smaller than dataset")
        answers = [predict(item, condition, provider) for item in images]
        (output.parent / f"{condition}-usage.json").write_text(json.dumps(provider.usage, indent=2) + "\n")
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            answers = list(pool.map(lambda row: predict(row, condition), images))
    with output.open("x") as file:
        for batch in answers:
            for row in batch:
                file.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--condition", required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--allow-cloud", action="store_true")
    args = parser.parse_args()
    execute(args.input, args.output, args.condition, args.workers, args.allow_cloud)

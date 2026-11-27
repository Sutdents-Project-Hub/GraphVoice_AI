"""Image-only prediction worker. Reads an input JSON containing only image paths and questions."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from uuid import UUID

from app.config import DEFAULT_CONFIG
from app.intent import understand
from app.math_engine import answer
from app.providers import Providers, ProviderUnavailable
from app.schemas import Scene
from app.vision import normalize, parse

SESSION = UUID(int=0)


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


def predict(item: dict, condition: str, provider: Providers | None = None) -> list[dict]:
    image_id = item["image_id"]
    png = Path(item["image"]).read_bytes()
    common = {
        "image_id": image_id,
        "condition": condition,
        "source": "synthetic",
        "remote_calls": 0,
        "cost": 0,
    }
    if condition == "A":
        assert provider
        rows = []
        for question in item["questions"]:
            started = perf_counter()
            attempted = len(provider.usage)
            try:
                data = provider.direct_baseline(png, question["question_text"], {})
                status = data["status"]
            except ProviderUnavailable:
                data, status = {}, "error" if len(provider.usage) > attempted else "NOT_RUN"
            rows.append(
                {
                    **common,
                    "question_id": question["question_id"],
                    "status": status,
                    "values": data,
                    "elapsed_ms": (perf_counter() - started) * 1000,
                    "remote_calls": len(provider.usage) - attempted,
                    "usage": provider.usage[attempted:],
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
    scene = parse(normalize(png), image_id, SESSION, cfg).scene
    parse_ms = (perf_counter() - started) * 1000
    summary = summarize_scene(scene)
    scene_hash = hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
    rows = []
    for question in item["questions"]:
        start_question = perf_counter()
        intent = understand(question["question_text"], scene, None)
        result = answer(scene, intent, config=cfg)
        rows.append(
            {
                **common,
                "question_id": question["question_id"],
                "status": result.status,
                "values": result.values.model_dump(),
                "intent": intent.model_dump(),
                "display_text": result.display_text,
                "reason_codes": result.reason_codes + scene.quality.reason_codes,
                "sensitivity": result.sensitivity.model_dump() if result.sensitivity else None,
                "parse_ms": parse_ms,
                "elapsed_ms": (perf_counter() - start_question) * 1000,
                "scene_sha256": scene_hash,
                "scene": summary,
            }
        )
    return rows


def execute(input_file: Path, output: Path, condition: str, workers: int) -> None:
    images = json.loads(input_file.read_text())
    if condition == "A":
        provider = Providers()
        if not provider.capabilities().vision_provider:
            raise ValueError("A NOT_RUN: OpenAI configuration unavailable")
        total = sum(len(row["questions"]) for row in images)
        if provider.budget < total:
            raise ValueError("A NOT_RUN: request limit smaller than dataset")
        answers = [predict(item, condition, provider) for item in images]
        (output.parent / "A-usage.json").write_text(json.dumps(provider.usage, indent=2) + "\n")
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
    args = parser.parse_args()
    execute(args.input, args.output, args.condition, args.workers)

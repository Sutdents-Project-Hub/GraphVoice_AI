"""Score stored predictions only. No truth enters the application or predictor."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path


def score(directory: Path, spec: Path) -> dict:
    frozen = json.loads((directory / "freeze.json").read_text())
    if frozen["protocol"]["spec.json"] != hashlib.sha256(spec.read_bytes()).hexdigest():
        raise ValueError("Specification changed")
    protocol = json.loads(spec.read_text())
    source = directory / "predictions.jsonl"
    raw = (
        source.read_bytes()
        if source.exists()
        else gzip.decompress(source.with_suffix(".jsonl.gz").read_bytes())
    )
    rows = [json.loads(row) for row in raw.splitlines()]
    items = protocol["items"]
    if len(rows) != 3 * len(items):
        raise ValueError("Incomplete predictions")
    results = []
    for i, item in enumerate(items):
        triple = rows[3 * i : 3 * i + 3]
        if (
            frozen["images"][item["filename"]] != item["input_sha256"]
            or len({row["scene_sha256"] for row in triple}) != 1
        ):
            raise ValueError("Image or scene mismatch")
        for j, (row, question) in enumerate(zip(triple, item["questions"], strict=True)):
            task = frozen["questions"][i][j]
            if (
                task["question_text"] != question["text"]
                or task["question_id"] != row["question_id"]
                or row["image_id"] != item["image_id"]
                or row["scene"]["mode"] != "image_only"
                or row["condition"] != "B"
                or row["remote_calls"]
            ):
                raise ValueError("Question or condition mismatch")
        intersection, first, second = triple
        expected = item["expected"]["intersection"]
        points = [intersection["values"][k] for k in ("x", "y")]
        if expected == "no_visible_intersection":
            ok = intersection["status"] == expected and points == [None, None]
        else:
            ok = intersection["status"] == "answered" and all(
                abs(a - b) <= protocol["intersection_tolerance"][key]
                for key, a, b in zip(("x", "y"), points, expected, strict=True)
            )
        readings = [first, second]
        x = item["questions"][1]["x"]
        complete = all(row["status"] == "answered" for row in readings)
        pair = (
            complete
            and {row["values"]["series_id"] for row in readings} == {"series_a", "series_b"}
            and all(abs(row["values"]["x"] - x) <= 1e-6 for row in readings)
            and all(
                abs(a - b) <= protocol["read_y_tolerance"]
                for a, b in zip(
                    sorted(row["values"]["y"] for row in readings),
                    sorted(item["expected"]["read_y_unordered"]),
                    strict=True,
                )
            )
        )
        results.append(
            {
                "image": item["image_id"],
                "intersection_correct": ok,
                "pair_correct": pair,
                "status": [r["status"] for r in triple],
                "predictions": [r["values"] for r in triple],
                "reasons": [r["reason_codes"] for r in triple],
            }
        )
    return {
        "prediction_sha256": hashlib.sha256(raw).hexdigest(),
        "images": len(items),
        "intersection_correct": sum(r["intersection_correct"] for r in results),
        "pair_correct": sum(r["pair_correct"] for r in results),
        "results": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("directory", type=Path)
    cli.add_argument("spec", type=Path)
    args = cli.parse_args()
    print(json.dumps(score(args.directory, args.spec), ensure_ascii=False, indent=2))

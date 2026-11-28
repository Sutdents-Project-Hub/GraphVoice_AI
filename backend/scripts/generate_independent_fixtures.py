"""Build evaluator-compatible fixtures rendered independently with Swift CoreGraphics.

This renderer does not use Matplotlib. The images are programmatically engineered
fixtures, not scans or source textbook images. Run from ``backend``:

    .venv/bin/python -m scripts.generate_independent_fixtures \
      --seed 20261128 --output research/generated/independent-coregraphics-v2-final2-20261128
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "scripts" / "render_independent_coregraphics.swift"


def _visible_interval(m: float, b: float, xlim: list[float], ylim: list[float]) -> list[float] | None:
    if abs(m) < 1e-12:
        return list(xlim) if ylim[0] <= b <= ylim[1] else None
    bounds = sorted(((ylim[0] - b) / m, (ylim[1] - b) / m))
    lo, hi = max(xlim[0], bounds[0]), min(xlim[1], bounds[1])
    return [round(lo, 6), round(hi, 6)] if lo < hi else None


def _hex(rgb: list[float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(channel * 255))):02x}" for channel in rgb)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
                    encoding="utf-8")


def generate(seed: int, output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(["swift", str(RENDERER), str(output.resolve())], check=True)
    records = json.loads((output / "renderer_truth.json").read_text(encoding="utf-8"))
    rng = np.random.default_rng(seed)
    images: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    truths: list[dict[str, Any]] = []
    for record in records:
        image_path = output / record["image_path"]
        digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        record["image_sha256"] = digest
        image_id, family_id = record["image_id"], record["family_id"]
        images.append({
            "image_id": image_id,
            "family_id": family_id,
            "image_sha256": digest,
            "source_type": "independent_engine_fixture",
            "split": "independent-dev-v2",
            "image_path": record["image_path"],
            "license_ref": "locally_generated_swift_coregraphics",
        })
        xlim, ylim = record["xlim"], record["ylim"]
        m_a, b_a, m_b, b_b = (record[key] for key in ("m_a", "b_a", "m_b", "b_b"))
        va = _visible_interval(m_a, b_a, xlim, ylim)
        vb = _visible_interval(m_b, b_b, xlim, ylim)
        assert va is not None and vb is not None
        xa = round(float(rng.uniform(va[0] * 0.85 + va[1] * 0.15, va[0] * 0.15 + va[1] * 0.85)), 6)
        xb = round(float(rng.uniform(vb[0] * 0.85 + vb[1] * 0.15, vb[0] * 0.15 + vb[1] * 0.85)), 6)
        denom = m_a - m_b
        xi = (b_b - b_a) / denom
        yi = m_a * xi + b_a
        axis_truth = {
            "x": {"limits": xlim, "tick_values": record["x_ticks"],
                  "tick_pixel_centers": record["x_pixels"]},
            "y": {"limits": ylim, "tick_values": record["y_ticks"],
                  "tick_pixel_centers": record["y_pixels"]},
        }
        series = {
            "A": {"slope": m_a, "intercept": b_a, "orientation": "linear", "visible_x_interval": va},
            "B": {"slope": m_b, "intercept": b_b, "orientation": "linear", "visible_x_interval": vb},
        }
        query_rows = [
            ("read_y_a", f"A 線在 x={xa:g} 時，y 是多少？", "read_y", "A", xa, round(m_a * xa + b_a, 6)),
            ("read_y_b", f"B 線在 x={xb:g} 時，y 是多少？", "read_y", "B", xb, round(m_b * xb + b_b, 6)),
            ("intersection", "A 線和 B 線的交點座標是多少？", "intersection", None, None, None),
        ]
        for qkind, text, intent, series_id, x_requested, y_gold in query_rows:
            question_id = f"{image_id}-{qkind}"
            questions.append({"image_id": image_id, "question_id": question_id, "question_text": text})
            truths.append({
                "image_id": image_id,
                "family_id": family_id,
                "eligible_p0": True,
                "ineligibility_reason": None,
                "question_id": question_id,
                "question_text": text,
                "intent_gold": intent,
                "series_id_gold": series_id,
                "x_requested": x_requested,
                "gold_status": "answerable",
                "gold_x": round(xi, 6) if intent == "intersection" else None,
                "gold_y": round(yi, 6) if intent == "intersection" else y_gold,
                "tolerance_x": record["step_x"] * 0.1 if intent == "intersection" else None,
                "tolerance_y": record["step_y"] * 0.1,
                "annotation_source": "programmatic_exact_parameters",
                "verifier_status": "independent_renderer_geometry",
                "axis_truth": axis_truth,
                "plot_box_px": record["plot_box"],
                "image_width_px": record["width"],
                "image_height_px": record["height"],
                "series_truth": series,
                "series_color_assignment": {"A": _hex(record["color_a"]), "B": _hex(record["color_b"])},
                "ablation_tag": None,
                "scene_class": "independent_engine_fixture",
                "renderer": record["renderer"],
                "style_truth": {key: record[key] for key in ("frame", "grid", "tick_direction", "legend", "font")},
            })
    (output / "manifest.json").write_text(json.dumps({"images": images}, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    _write_jsonl(output / "questions.jsonl", questions)
    _write_jsonl(output / "truth.jsonl", truths)
    (output / "renderer_truth.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
    return {"images": len(images), "eligible": len(images), "questions": len(questions),
            "renderer": "Swift CoreGraphics/CoreText", "output": str(output)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.seed, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()

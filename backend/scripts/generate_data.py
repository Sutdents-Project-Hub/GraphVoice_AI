"""Generate deterministic synthetic chart evaluation data.

Run from ``backend`` with ``python -m scripts.generate_data --seed 123 --split dev
--output research/generated/dev``. ``questions.jsonl`` is safe model input;
``truth.jsonl`` is evaluator-only and must never be loaded by the runtime app.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import to_rgb

DEV_SUPPORTED = 15
DEV_UNSUPPORTED = 5
HOLDOUT_SUPPORTED = 30
HOLDOUT_UNSUPPORTED = 10


@dataclass(frozen=True)
class Scene:
    m_a: float
    b_a: float
    m_b: float
    b_b: float
    xlim: tuple[float, float]
    ylim: tuple[float, float]
    step_x: float
    step_y: float
    category: str = "supported"
    ablation_tag: str | None = None


def _round(value: float) -> float:
    return round(float(value), 6)


def _clean_number(value: float) -> str:
    return f"{value:g}"


def _hue(color: str) -> float:
    r, g, b = to_rgb(color)
    mx, mn = max(r, g, b), min(r, g, b)
    delta = mx - mn
    if delta == 0:
        return 0.0
    if mx == r:
        hue = ((g - b) / delta) % 6
    elif mx == g:
        hue = (b - r) / delta + 2
    else:
        hue = (r - g) / delta + 4
    return hue / 6


def _ticks(limits: tuple[float, float], step: float) -> np.ndarray:
    lo, hi = limits
    start = math.ceil((lo - 1e-8) / step) * step
    end = math.floor((hi + 1e-8) / step) * step
    return np.arange(start, end + step * 0.25, step)


def _scene(rng: np.random.Generator, split: str, index: int) -> Scene:
    """Build non-overlapping split families with a mix of clean and edge cases."""
    if split == "dev" and index < 10:
        # First ten are uncomplicated, answerable linear charts.
        mx = float(rng.choice([-2, -1.5, -1, 0.5, 1, 1.5, 2]))
        rng.choice([-3, -2, -1, 0, 1, 2, 3])
        xlim, ylim = (-6.0, 6.0), (-7.0, 7.0)
        crossing_x = float(rng.choice([-2, -1, 1, 2]))
        crossing_y = float(rng.choice([-2, -1, 1, 2]))
        ma = mx
        ba = crossing_y - ma * crossing_x
        mb_slope = float(rng.choice([-2, -1, 0.5, 1, 2]))
        while abs(mb_slope - ma) < 0.5:
            mb_slope = float(rng.choice([-2, -1, 0.5, 1, 2]))
        return Scene(ma, ba, mb_slope, crossing_y - mb_slope * crossing_x, xlim, ylim, 2.0, 2.0)

    # Holdout supported set has varied axis origins, decimals and crossings.
    # Dev remainder provides hard-but-supported style and range variants.
    if split == "dev" and index in (10, 11, 12):
        categories = ("same_color", "missing_ticks", "vertical")
        category = categories[index - 10]
        if category == "same_color":
            return Scene(0.7, 0.5, -0.8, 1.7, (-6, 6), (-6, 6), 2, 2, category)
        if category == "missing_ticks":
            return Scene(1.0, 0.0, -0.5, 2.0, (-6, 6), (-6, 6), 2, 2, category)
        return Scene(0.8, 0.0, -0.6, 1.5, (-6, 6), (-6, 6), 2, 2, category)

    if split == "dev" and index == 13:
        # One deliberately false middle x tick for third-tick-check ablation.
        return Scene(0.75, -0.5, -0.5, 1.0, (-6, 6), (-6, 6), 2, 2, "wrong_middle_tick", "third_tick_check")
    if split == "dev" and index == 14:
        return Scene(0.61, 0.30, 0.5, 0.50, (-6, 6), (-6, 6), 2, 2, "near_parallel", "sensitivity_gate")

    # The remaining dev items and all supported holdout items vary family,
    # axis origin, decimal tick spacing, slope and presentation style.
    is_dev_challenge = split == "dev"
    span_x = float(rng.choice([8, 10, 12, 14]))
    xcenter = float(rng.choice([-2, 0, 2])) if not is_dev_challenge else float(rng.choice([-1, 1]))
    xlim = (xcenter - span_x / 2, xcenter + span_x / 2)
    ycenter = float(rng.choice([-1.5, 0, 1.5])) if not is_dev_challenge else 0.0
    span_y = float(rng.choice([8, 10, 12]))
    ylim = (ycenter - span_y / 2, ycenter + span_y / 2)
    step_x = float(rng.choice([1, 2, 2.5]))
    step_y = float(rng.choice([1, 2, 2.5]))
    crossing_x = float(rng.uniform(xlim[0] * 0.45, xlim[1] * 0.45))
    crossing_y = float(rng.uniform(ylim[0] * 0.4, ylim[1] * 0.4))
    m_a = float(rng.choice([-1.25, -0.75, -0.5, 0.5, 0.75, 1.25]))
    m_b = float(rng.choice([-1.5, -1, -0.25, 0.25, 1, 1.5]))
    while abs(m_a - m_b) < 0.5:
        m_b = float(rng.choice([-1.5, -1, -0.25, 0.25, 1, 1.5]))
    if index % 9 == 7:
        crossing_x = xlim[1] + 2.5
        m_a, m_b, crossing_y = 0.25, -0.35, 0.0
    return Scene(
        m_a, crossing_y - m_a * crossing_x, m_b, crossing_y - m_b * crossing_x, xlim, ylim, step_x, step_y
    )


def _unsupported_extra(rng: np.random.Generator, index: int) -> Scene:
    categories = [
        "wrong_middle_tick",
        "near_parallel",
        "coincident",
        "curved",
        "same_color",
        "vertical",
        "log_scale",
        "broken_axis",
        "missing_ticks",
        "blurred",
    ]
    category = categories[index]
    center = float(rng.uniform(-0.8, 0.8))
    if category == "near_parallel":
        return Scene(0.49, center - 0.18, 0.39, center, (-8, 8), (-6, 6), 2, 2, category, "sensitivity_gate")
    if category == "coincident":
        return Scene(0.65, center, 0.65, center, (-8, 8), (-6, 6), 2, 2, category)
    if category == "vertical":
        return Scene(0.7, center, -0.63, 1.4, (-8, 8), (-6, 6), 2, 2, category)
    return Scene(
        0.65,
        center,
        -0.48,
        1.2,
        (-8, 8),
        (-6, 6),
        2,
        2,
        category,
        "third_tick_check" if category == "wrong_middle_tick" else None,
    )


def _render(scene: Scene, image_path: Path, variant: int) -> dict[str, Any]:
    # Lower HSV hue is assigned A, then B. This is recorded in truth.
    color_candidates = ["#e4572e", "#1769aa"]
    color_candidates.sort(key=_hue)
    color_a, color_b = color_candidates
    fig, ax = plt.subplots(figsize=(8.4, 6.3), dpi=120)
    fig.subplots_adjust(left=0.13, bottom=0.14, right=0.80, top=0.91)
    ax.set_xlim(scene.xlim)
    ax.set_ylim(scene.ylim)
    x_ticks, y_ticks = _ticks(scene.xlim, scene.step_x), _ticks(scene.ylim, scene.step_y)
    ax.set_xticks(x_ticks)
    ax.set_yticks(y_ticks)
    ax.tick_params(axis="both", labelsize=12, colors="#111111", length=4)
    if variant % 2 == 0:
        ax.grid(True, color="#c7c7c7", linewidth=0.8, alpha=0.85)
    else:
        ax.grid(False)
    for side in ax.spines.values():
        side.set_color("black")
        side.set_linewidth(1.35)
    ax.set_xlabel("x", fontsize=13, color="#111111", labelpad=8)
    ax.set_ylabel("y", fontsize=13, color="#111111", labelpad=8)

    xx = np.linspace(scene.xlim[0] - 0.1, scene.xlim[1] + 0.1, 900)
    ya = scene.m_a * xx + scene.b_a
    yb = scene.m_b * xx + scene.b_b
    if scene.category == "curved":
        ya = ya + 0.035 * (xx - (scene.xlim[0] + scene.xlim[1]) / 2) ** 2
    if scene.category == "coincident":
        yb = ya.copy()
    width = 1.65 if scene.category == "near_parallel" else 3.1
    ax.plot(xx, ya, color=color_a, linewidth=width, solid_capstyle="round", label="A")
    if scene.category == "vertical":
        ax.axvline(0.5, color=color_b, linewidth=3.1, solid_capstyle="round", label="B")
    else:
        ax.plot(xx, yb, color=color_b, linewidth=width, solid_capstyle="round", label="B")

    if scene.category == "wrong_middle_tick" and len(x_ticks) >= 3:
        # Keep positions and grid unchanged, falsify only the middle x label.
        labels = [_clean_number(v) for v in x_ticks]
        middle = len(labels) // 2
        labels[middle] = _clean_number(float(x_ticks[middle]) + scene.step_x * 0.7)
        ax.set_xticklabels(labels)
    if scene.category == "same_color":
        ax.lines[1].set_color(color_a)
    if scene.category == "missing_ticks":
        ax.set_xticks([])
        ax.set_yticks([])
    if scene.category == "log_scale":
        ax.set_xscale("log")
        ax.set_xlim(0.2, max(10, scene.xlim[1]))
    if scene.category == "broken_axis":
        ax.set_xticklabels([_clean_number(v if v < 0 else v + 10) for v in x_ticks])
        # Conventional pair of slash marks at the x-axis indicates an axis break.
        ax.plot(
            [0.495, 0.505],
            [-0.014, 0.014],
            transform=ax.transAxes,
            color="black",
            linewidth=1.5,
            clip_on=False,
        )
    if scene.category == "blurred":
        ax.lines[0].set_alpha(0.30)
        ax.lines[1].set_alpha(0.30)

    ax.legend(loc="center left", bbox_to_anchor=(1.03, 0.5), frameon=False, fontsize=12)
    fig.canvas.draw()
    width, height = fig.canvas.get_width_height()
    # Transform plot-box corners to top-left-origin image pixels.
    p0 = ax.transData.transform((scene.xlim[0], scene.ylim[0]))
    p1 = ax.transData.transform((scene.xlim[1], scene.ylim[1]))
    plot_box = {
        "left": round(float(p0[0]), 2),
        "top": round(float(height - p1[1]), 2),
        "right": round(float(p1[0]), 2),
        "bottom": round(float(height - p0[1]), 2),
    }
    shown_x_ticks = np.asarray(ax.get_xticks(), dtype=float)
    shown_y_ticks = np.asarray(ax.get_yticks(), dtype=float)
    x_centers = [round(float(ax.transData.transform((x, 0))[0]), 2) for x in shown_x_ticks]
    y_centers = [round(float(height - ax.transData.transform((0, y))[1]), 2) for y in shown_y_ticks]
    shown_x_labels = [label.get_text() for label in ax.get_xticklabels()]
    shown_y_labels = [label.get_text() for label in ax.get_yticklabels()]
    fig.savefig(image_path, format="png", dpi=120, facecolor="white", metadata={})
    plt.close(fig)

    # Re-encode through Pillow to strip all ancillary metadata chunks.
    from PIL import Image

    with Image.open(image_path) as im:
        pixels = im.convert("RGB")
        pixels.save(image_path, format="PNG", optimize=False)
    sha = hashlib.sha256(image_path.read_bytes()).hexdigest()
    return {
        "image_width_px": width,
        "image_height_px": height,
        "plot_box_px": plot_box,
        "axes": {
            "x": {
                "limits": list(map(_round, scene.xlim)),
                "tick_values": [_round(v) for v in shown_x_ticks],
                "tick_labels": shown_x_labels,
                "tick_pixel_centers": x_centers,
            },
            "y": {
                "limits": list(map(_round, scene.ylim)),
                "tick_values": [_round(v) for v in shown_y_ticks],
                "tick_labels": shown_y_labels,
                "tick_pixel_centers": y_centers,
            },
        },
        "series_color_assignment": {
            "rule": "ascending_hsv_hue",
            "A": color_a,
            "B": color_a if scene.category == "same_color" else color_b,
        },
        "image_sha256": sha,
    }


def _question_id(image_id: str, kind: str) -> str:
    return f"{image_id}-{kind}"


def _visible_interval(
    slope: float, intercept: float, xlim: tuple[float, float], ylim: tuple[float, float]
) -> list[float] | None:
    """Return the x segment where a linear series is inside the rectangular plot box."""
    if abs(slope) < 1e-12:
        return list(map(_round, xlim)) if ylim[0] <= intercept <= ylim[1] else None
    y_at_edges = sorted(((ylim[0] - intercept) / slope, (ylim[1] - intercept) / slope))
    left, right = max(xlim[0], y_at_edges[0]), min(xlim[1], y_at_edges[1])
    return [_round(left), _round(right)] if left <= right else None


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8"
    )


def generate(seed: int, split: str, output: Path) -> dict[str, Any]:
    if split not in ("dev", "holdout"):
        raise ValueError("split must be dev or holdout")
    count_supported, count_unsupported = (
        (DEV_SUPPORTED, DEV_UNSUPPORTED) if split == "dev" else (HOLDOUT_SUPPORTED, HOLDOUT_UNSUPPORTED)
    )
    output.mkdir(parents=True, exist_ok=True)
    images_dir = output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    seed_offset = 0 if split == "dev" else 1_000_003
    rng = np.random.default_rng(seed + seed_offset)
    manifest: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    truths: list[dict[str, Any]] = []
    total = count_supported + count_unsupported

    for index in range(total):
        is_supported = (index < 10 or index >= 15) if split == "dev" else index < count_supported
        if split == "dev" and index in (10, 11, 12, 13, 14) or is_supported:
            scene = _scene(rng, split, index)
        else:
            scene = _unsupported_extra(rng, index - count_supported)

        family_id = f"{split}-family-{index + 1:03d}"
        image_id = f"{split}-{index + 1:03d}"
        image_rel = f"images/{image_id}.png"
        metadata = _render(scene, images_dir / f"{image_id}.png", index)
        manifest.append(
            {
                "image_id": image_id,
                "family_id": family_id,
                "image_sha256": metadata["image_sha256"],
                "source_type": "synthetic",
                "split": split,
                "image_path": image_rel,
                "license_ref": "programmatic_synthetic",
            }
        )

        m_a, b_a, m_b, b_b = map(_round, (scene.m_a, scene.b_a, scene.m_b, scene.b_b))
        x_intersect = (
            None
            if math.isclose(scene.m_a, scene.m_b, abs_tol=1e-12)
            else (scene.b_b - scene.b_a) / (scene.m_a - scene.m_b)
        )
        y_intersect = None if x_intersect is None else scene.m_a * x_intersect + scene.b_a
        series_truth = {
            "A": {
                "slope": m_a,
                "intercept": b_a,
                "visible_x_interval": _visible_interval(scene.m_a, scene.b_a, scene.xlim, scene.ylim),
            },
            "B": (
                {
                    "orientation": "vertical",
                    "x_constant": 0.5,
                    "slope": None,
                    "intercept": None,
                    "visible_x_interval": None,
                    "visible_y_interval": list(map(_round, scene.ylim)),
                }
                if scene.category == "vertical"
                else {
                    "orientation": "linear",
                    "slope": m_b,
                    "intercept": b_b,
                    "visible_x_interval": _visible_interval(scene.m_b, scene.b_b, scene.xlim, scene.ylim),
                }
            ),
        }
        if is_supported:
            # Ask within the visible x range and away from endpoints.
            interval_a = _visible_interval(scene.m_a, scene.b_a, scene.xlim, scene.ylim) or list(scene.xlim)
            interval_b = _visible_interval(scene.m_b, scene.b_b, scene.xlim, scene.ylim) or list(scene.xlim)
            x_a = _round(
                float(
                    rng.uniform(
                        interval_a[0] * 0.9 + interval_a[1] * 0.1, interval_a[0] * 0.1 + interval_a[1] * 0.9
                    )
                )
            )
            x_b = _round(
                float(
                    rng.uniform(
                        interval_b[0] * 0.9 + interval_b[1] * 0.1, interval_b[0] * 0.1 + interval_b[1] * 0.9
                    )
                )
            )
            requests = [
                (
                    "read_y_a",
                    f"A 線在 x={_clean_number(x_a)} 時，y 是多少？",
                    "read_y",
                    "A",
                    x_a,
                    _round(scene.m_a * x_a + scene.b_a),
                ),
                (
                    "read_y_b",
                    f"B 線在 x={_clean_number(x_b)} 時，y 是多少？",
                    "read_y",
                    "B",
                    x_b,
                    _round(scene.m_b * x_b + scene.b_b),
                ),
                ("intersection", "A 線和 B 線的交點座標是多少？", "intersection", None, None, None),
            ]
        else:
            requests = [("intersection", "A 線和 B 線的交點座標是多少？", "intersection", None, None, None)]

        for kind, text, intent, series_id, x_req, y_ans in requests:
            qid = _question_id(image_id, kind)
            questions.append({"image_id": image_id, "question_id": qid, "question_text": text})
            reason = None if is_supported else scene.category
            in_axes = (
                x_intersect is not None
                and scene.xlim[0] <= x_intersect <= scene.xlim[1]
                and scene.ylim[0] <= y_intersect <= scene.ylim[1]
            )
            if not is_supported:
                status = "unsupported"
            elif intent == "intersection" and not in_axes:
                status = "no_visible_intersection"
            else:
                status = "answerable"
            truths.append(
                {
                    "image_id": image_id,
                    "family_id": family_id,
                    "eligible_p0": is_supported,
                    "ineligibility_reason": reason,
                    "question_id": qid,
                    "question_text": text,
                    "intent_gold": intent,
                    "series_id_gold": series_id,
                    "x_requested": x_req,
                    "gold_status": status,
                    "gold_x": _round(x_intersect) if intent == "intersection" and in_axes else None,
                    "gold_y": _round(y_intersect) if intent == "intersection" and in_axes else y_ans,
                    "tolerance_x": scene.step_x * 0.1 if intent == "intersection" else None,
                    "tolerance_y": scene.step_y * 0.1,
                    "annotation_source": "programmatic_exact_parameters",
                    "verifier_status": "synthetic_ground_truth",
                    "axis_truth": metadata["axes"],
                    "plot_box_px": metadata["plot_box_px"],
                    "image_width_px": metadata["image_width_px"],
                    "image_height_px": metadata["image_height_px"],
                    "series_truth": series_truth,
                    "series_color_assignment": metadata["series_color_assignment"],
                    "ablation_tag": scene.ablation_tag,
                    "scene_class": scene.category,
                }
            )

    manifest_path = output / "manifest.json"
    manifest_path.write_text(
        json.dumps({"images": manifest}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_jsonl(output / "questions.jsonl", questions)
    _write_jsonl(output / "truth.jsonl", truths)
    return {
        "split": split,
        "seed": seed,
        "images": len(manifest),
        "questions": len(questions),
        "truth_rows": len(truths),
        "manifest": str(manifest_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--split", choices=("dev", "holdout"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.seed, args.split, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()

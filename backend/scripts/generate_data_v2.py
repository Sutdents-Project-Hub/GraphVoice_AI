"""Generate deterministic, visually varied v2–v5 evaluation charts.

Run from ``backend`` with ``python -m scripts.generate_data_v2 --seed 20261128
--split dev --output research/generated/dev-v2``. Inference input is limited to
``questions.jsonl`` and the image files. ``truth.jsonl`` is evaluator-only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.font_manager import FontProperties, findfont
from PIL import Image

PALETTES = (
    ("#e4572e", "#1769aa"),  # orange / blue
    ("#9f2d4f", "#087f8c"),  # muted crimson / teal
    ("#2f855a", "#654ea3"),  # green / violet
    ("#d18b00", "#30545f"),  # amber / slate
)
FONTS = ("Arial", "Verdana", "Tahoma", "Trebuchet MS")
SUITES = ("v2", "v3", "v4", "v5")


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
    width: int
    height: int
    frame: str = "rectangle"  # rectangle | l_axis | cross
    grid: bool = True
    tick_direction: str = "inout"
    legend: str = "outside"  # outside | inside_ul | inside_ur
    palette: int = 0
    font: str = "Arial"
    font_size: int = 12
    line_width: float = 2.8
    image_format: str = "png"
    category: str = "supported"
    ablation_tag: str | None = None
    arrows: bool = False
    dashed_grid: bool = False
    show_origin: bool = False
    end_labels: bool = False


def _num(value: float) -> float:
    return round(float(value), 6)


def _ticks(limits: tuple[float, float], step: float) -> np.ndarray:
    lo, hi = limits
    first = math.ceil((lo - 1e-8) / step) * step
    last = math.floor((hi + 1e-8) / step) * step
    return np.arange(first, last + step * 0.25, step)


def _family_scene(split: str, i: int, rng: np.random.Generator) -> Scene:
    # A fixed, documented style cycle gives development data coverage of each
    # parser feature. Test uses the same feature classes but independent seeds
    # and independent graph families.
    width, height = ((640, 480), (800, 600), (960, 720), (1200, 900))[i % 4]
    frame = "l_axis" if i % 2 else "rectangle"
    palette = i % len(PALETTES)
    font = FONTS[(i // 2) % len(FONTS)]
    direction = ("in", "out", "inout")[i % 3]
    grid = i % 2 == 0
    legend = ("outside", "inside_ul", "inside_ur")[i % 3]
    step_x, step_y = ((1.0, 1.0), (2.0, 1.0), (1.5, 2.0), (2.5, 2.5))[i % 4]
    # Keep 640x480 L-axis data's axes >=360 px: margins leave 82% of height
    # and 78% of width for the data area.
    xcenter = float(rng.choice([-2.0, 0.0, 2.0]))
    ycenter = float(rng.choice([-1.0, 0.0, 1.0]))
    xlim = (xcenter - 7.0, xcenter + 7.0)
    ylim = (ycenter - 6.0, ycenter + 6.0)
    cross_x = float(rng.uniform(xlim[0] * 0.42, xlim[1] * 0.42))
    cross_y = float(rng.uniform(ylim[0] * 0.38, ylim[1] * 0.38))
    slope_a = float(rng.choice([-1.25, -0.75, -0.5, 0.5, 0.75, 1.25]))
    slope_b = float(rng.choice([-1.5, -1.0, -0.25, 0.25, 1.0, 1.5]))
    while abs(slope_a - slope_b) < 0.5:
        slope_b = float(rng.choice([-1.5, -1.0, -0.25, 0.25, 1.0, 1.5]))
    # These are still eligible charts: both lines are visible, but their
    # crossing lies just beyond the plot. Score the intersection query as
    # no_visible_intersection rather than as an unsupported chart.
    no_visible = (split == "dev" and i in {7, 15}) or (split == "holdout" and i in {7, 15, 23, 31, 39})
    if no_visible:
        cross_x, cross_y = xlim[1] + 3.5 + float(rng.uniform(0.0, 0.5)), 0.0
        slope_a, slope_b = 0.25, -0.25
    return Scene(
        slope_a,
        cross_y - slope_a * cross_x,
        slope_b,
        cross_y - slope_b * cross_x,
        xlim,
        ylim,
        step_x,
        step_y,
        width,
        height,
        frame=frame,
        grid=grid,
        tick_direction=direction,
        legend=legend,
        palette=palette,
        font=font,
        font_size=(11, 12, 13, 14)[i % 4],
        line_width=(2.0, 2.6, 3.2, 4.0)[i % 4],
        image_format="jpg" if i % 5 == 4 else "png",
        category="no_visible_intersection" if no_visible else "supported",
    )


def _refusal_scene(rng: np.random.Generator, i: int, split: str, suite: str) -> Scene:
    classes = (
        "wrong_middle_tick",
        "broken_axis",
        "near_parallel",
        "coincident",
        "curved",
        "same_color",
        "vertical",
        "logarithmic_axis",
        "missing_ticks",
        "low_clarity",
        "multiple_frames",
        "line_occlusion",
    )
    category = classes[i]
    center = float(rng.uniform(-0.72, 0.72))
    holdout = split == "holdout"
    defaults: dict[str, Any] = {}
    if category == "near_parallel":
        ma, mb = ((0.52, 0.495) if not holdout else (0.518, 0.493))
        cross_x, cross_y = 4.0, 0.5
        if suite in ("v3", "v4", "v5"):
            ma, mb = 0.511, 0.487
            cross_x, cross_y = 3.5 + center, 0.32
        defaults = {"m_a": ma, "b_a": cross_y - ma * cross_x,
                    "m_b": mb, "b_b": cross_y - mb * cross_x,
                    "ablation_tag": "sensitivity_gate"}
    elif category == "coincident":
        slope = 0.75 if not holdout else 0.875
        defaults = {"m_a": slope, "b_a": center, "m_b": slope, "b_b": center}
    elif category == "wrong_middle_tick":
        defaults = {"ablation_tag": "third_tick_check"}
    width, height = (1200, 900) if category == "multiple_frames" else (640, 480)
    return Scene(
        defaults.get("m_a", 0.75),
        defaults.get("b_a", center - 0.75),
        defaults.get("m_b", -0.5),
        defaults.get("b_b", center + 1.0),
        (-9.0, 9.0) if holdout else (-8.0, 8.0),
        (-7.0, 7.0) if holdout else (-6.0, 6.0),
        2.0,
        2.0,
        width,
        height,
        frame="l_axis" if (i % 2 == 0 if holdout else i % 2 == 1) else "rectangle",
        grid=i % 2 == (1 if holdout else 0),
        tick_direction=("out", "inout", "in")[i % 3] if holdout else ("in", "out", "inout")[i % 3],
        legend="outside",
        palette=(i + 2) % len(PALETTES) if holdout else i % len(PALETTES),
        font=FONTS[(i + 1) % len(FONTS)] if holdout else FONTS[i % len(FONTS)],
        line_width=3.2 if holdout else 2.8,
        category=category,
        ablation_tag=defaults.get("ablation_tag"),
    )


def _visible_interval(m: float, b: float, xlim: tuple[float, float], ylim: tuple[float, float]) -> list[float] | None:
    if abs(m) < 1e-12:
        return [_num(xlim[0]), _num(xlim[1])] if ylim[0] <= b <= ylim[1] else None
    yrange = sorted(((ylim[0] - b) / m, (ylim[1] - b) / m))
    lo, hi = max(xlim[0], yrange[0]), min(xlim[1], yrange[1])
    return [_num(lo), _num(hi)] if lo < hi else None


def _cross_style(scene: Scene, index: int) -> Scene:
    # Keep logarithmic axes and the multiple-plot control in their v3 layouts.
    if scene.category in {"logarithmic_axis", "multiple_frames"}:
        return scene
    if scene.category in {"supported", "no_visible_intersection"} and index % 5 == 1:
        return scene
    return replace(
        scene, frame="cross", tick_direction="inout", legend="outside",
        grid=index % 3 != 0, dashed_grid=index % 3 == 2, arrows=index % 4 != 0,
        show_origin=index % 2 == 0, end_labels=index % 4 in (0, 1),
    )


def _render(scene: Scene, path: Path) -> dict[str, Any]:
    color_a, color_b = PALETTES[scene.palette]
    fig = plt.figure(figsize=(scene.width / 100, scene.height / 100), dpi=100, facecolor="white")
    if scene.legend == "outside":
        margins = (0.15, 0.14, 0.80, 0.94)
    else:
        margins = (0.15, 0.14, 0.91, 0.94)
    fig.subplots_adjust(left=margins[0], bottom=margins[1], right=margins[2], top=margins[3])
    ax = fig.add_subplot(111)
    ax.set_xlim(scene.xlim)
    ax.set_ylim(scene.ylim)
    xticks = _ticks(scene.xlim, scene.step_x)
    yticks = _ticks(scene.ylim, scene.step_y)
    ax.set_xticks(xticks)
    ax.set_yticks(yticks)
    font = FontProperties(family=scene.font, size=scene.font_size)
    ax.set_xticklabels([f"{v:g}" for v in xticks], fontproperties=font)
    ax.set_yticklabels([f"{v:g}" for v in yticks], fontproperties=font)
    ax.set_xlabel("x", fontproperties=font)
    ax.set_ylabel("y", fontproperties=font)
    findfont(font, fallback_to_default=False)
    ax.tick_params(axis="both", direction=scene.tick_direction, labelsize=scene.font_size, colors="#111111")
    if scene.grid:
        ax.grid(True, color="#d0d0d0", linewidth=0.6)
    else:
        ax.grid(False)
    for side, spine in ax.spines.items():
        spine.set_visible(scene.frame == "rectangle" or side in ("left", "bottom"))
        spine.set_color("black")
        spine.set_linewidth(1.35)
    if scene.frame == "cross":
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.spines["left"].set_position("zero")
        ax.spines["bottom"].set_position("zero")
        for spine in ax.spines.values():
            spine.set_zorder(1.9)
        ax.tick_params(direction="inout", length=6)
        # Leave room for the perpendicular spine and for the nearby axis titles.
        ax.set_xticklabels([f"{v:g}" if abs(v) > 1e-8 else "" for v in xticks], fontproperties=font)
        ax.set_yticklabels([f"{v:g}" if abs(v) > 1e-8 else "" for v in yticks], fontproperties=font)
        if scene.show_origin:
            ax.annotate("0", (0, 0), xytext=(-7, -7), textcoords="offset points",
                        ha="right", va="top", fontproperties=font)
        if scene.grid:
            ax.grid(True, color="#d8d8d8", linewidth=0.65, linestyle="--" if scene.dashed_grid else "-")
        for marker, point, offset, title in (
            (">", (scene.xlim[1], 0), (8, 0), "x"),
            ("^", (0, scene.ylim[1]), (0, 4), "y"),
        ):
            if scene.arrows:
                ax.plot(*point, marker=marker, markersize=5.5, color="black", clip_on=False, zorder=1.9)
            ax.annotate(title, point, xytext=offset, textcoords="offset points",
                        ha="left", va="bottom", fontproperties=font)

    xs = np.linspace(scene.xlim[0], scene.xlim[1], 900)
    ya = scene.m_a * xs + scene.b_a
    yb = scene.m_b * xs + scene.b_b
    if scene.category == "curved":
        ya = ya + 0.035 * (xs - (scene.xlim[0] + scene.xlim[1]) / 2) ** 2
    if scene.category == "coincident":
        yb = ya.copy()
    pixel_line_width = scene.line_width * 72 / 100
    line_a = ax.plot(xs, ya, color=color_a, linewidth=pixel_line_width, solid_capstyle="round", label="A")[0]
    if scene.category == "vertical":
        line_b = ax.axvline(0.5, color=color_b, linewidth=pixel_line_width, label="B")
    else:
        line_b = ax.plot(xs, yb, color=color_b, linewidth=pixel_line_width, solid_capstyle="round", label="B")[0]
    if scene.category == "wrong_middle_tick":
        labels = [f"{v:g}" for v in xticks]
        labels[len(labels) // 2] = f"{xticks[len(labels) // 2] + scene.step_x * 0.75:g}"
        ax.set_xticklabels(labels, fontproperties=font)
    if scene.category == "same_color":
        line_b.set_color(color_a)
    if scene.category == "missing_ticks":
        ax.set_xticks([])
        ax.set_yticks([])
    if scene.category == "broken_axis":
        ax.set_xticklabels([f"{v if v < 0 else v + 8:g}" for v in xticks], fontproperties=font)
    if scene.category == "logarithmic_axis":
        ax.set_xscale("log")
        ax.set_xlim(0.2, 8.0)
    if scene.category == "low_clarity":
        line_a.set_alpha(0.15)
        line_b.set_alpha(0.15)
    if scene.category == "line_occlusion":
        ax.axvspan(-0.15, 0.15, color="white", zorder=4)
    inset = None
    if scene.category == "multiple_frames":
        inset = ax.inset_axes([0.16, 0.16, 0.66, 0.68], facecolor="white", zorder=5)
        inset.set_xlim(-4, 4)
        inset.set_ylim(-4, 4)
        inset.set_xticks([-4, -2, 0, 2, 4])
        inset.set_yticks([-4, -2, 0, 2, 4])
        inset.grid(True, color="#d0d0d0", linewidth=0.6)
        inset.plot([-4, 4], [-2, 2], color=color_a, linewidth=2)
        inset.plot([-4, 4], [3, -1], color=color_b, linewidth=2)
        inset.tick_params(labelsize=scene.font_size - 1)
        for spine in inset.spines.values():
            spine.set_color("black")
            spine.set_linewidth(1.2)

    if scene.end_labels and scene.category in {"supported", "no_visible_intersection"}:
        for label, color, m, b in (("a", color_a, scene.m_a, scene.b_a), ("b", color_b, scene.m_b, scene.b_b)):
            visible = _visible_interval(m, b, scene.xlim, scene.ylim)
            assert visible is not None
            x = visible[0]
            y = m * x + b
            if abs(x - scene.xlim[0]) < 1e-5:
                offset, ha, va = (-7, 0), "right", "center"
            else:
                offset, ha, va = ((4, 4), "center", "bottom") if y > 0 else ((4, -4), "center", "top")
            ax.annotate(label, (x, y), xytext=offset, textcoords="offset points",
                        ha=ha, va=va, color=color, fontproperties=font, annotation_clip=False)

    if scene.legend == "outside":
        # Keep the key away from the x arrow and axis title on the cross layout.
        legend_y = 0.78 if scene.frame == "cross" else 0.5
        ax.legend(loc="center left", bbox_to_anchor=(1.02, legend_y), frameon=False,
                  prop=font, handlelength=2.2, handleheight=0.65)
    else:
        loc = "upper left" if scene.legend == "inside_ul" else "upper right"
        ax.legend(loc=loc, frameon=True, framealpha=0.94, facecolor="white", edgecolor="#aaaaaa",
                  prop=font, handlelength=2.2, handleheight=0.65)

    fig.canvas.draw()
    width, height = fig.canvas.get_width_height()
    plot_extent = ax.get_window_extent()
    box = {"left": float(plot_extent.x0), "top": float(height - plot_extent.y1),
           "right": float(plot_extent.x1), "bottom": float(height - plot_extent.y0)}
    secondary_boxes: list[dict[str, float]] = []
    if inset is not None:
        inset_box = inset.get_window_extent()
        secondary_boxes.append({"left": float(inset_box.x0), "top": float(height - inset_box.y1),
                                "right": float(inset_box.x1), "bottom": float(height - inset_box.y0)})
    actual_x = np.asarray(ax.get_xticks(), dtype=float)
    actual_y = np.asarray(ax.get_yticks(), dtype=float)
    x_pixels = [float(ax.transData.transform((x, 0))[0]) for x in actual_x]
    y_pixels = [float(height - ax.transData.transform((0, y))[1]) for y in actual_y]
    suffix = ".jpg" if scene.image_format == "jpg" else ".png"
    path = path.with_suffix(suffix)
    if scene.image_format == "jpg":
        fig.savefig(path, format="jpg", dpi=100, facecolor="white", pil_kwargs={"quality": 85, "optimize": True})
        with Image.open(path) as image:
            image.convert("RGB").save(path, "JPEG", quality=85, optimize=True)
    else:
        fig.savefig(path, format="png", dpi=100, facecolor="white", metadata={})
        with Image.open(path) as image:
            image.convert("RGB").save(path, "PNG", optimize=False)
    plt.close(fig)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "path": path,
        "sha256": digest,
        "width": width,
        "height": height,
        "plot_box": box,
        "secondary_plot_boxes": secondary_boxes,
        "axes": {
            "x": {"limits": list(map(_num, ax.get_xlim())), "tick_values": list(map(_num, actual_x)),
                  "tick_labels": [label.get_text() for label in ax.get_xticklabels()],
                  "tick_pixel_centers": x_pixels},
            "y": {"limits": list(map(_num, ax.get_ylim())), "tick_values": list(map(_num, actual_y)),
                  "tick_labels": [label.get_text() for label in ax.get_yticklabels()],
                  "tick_pixel_centers": y_pixels},
        },
        "colors": {"A": color_a, "B": color_b},
    }


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
                    encoding="utf-8")


def _family_id(scene: Scene) -> str:
    """Stable family key from actual geometry, not from the split label."""
    geometry = {
        "class": scene.category,
        "series": [scene.m_a, scene.b_a, scene.m_b, scene.b_b],
        "xlim": scene.xlim,
        "ylim": scene.ylim,
        "ticks": [scene.step_x, scene.step_y],
    }
    canonical = json.dumps(geometry, sort_keys=True, separators=(",", ":"), allow_nan=False)
    suffix = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"v2-family-{suffix}"


def generate(seed: int, split: str, output: Path, suite: str = "v2") -> dict[str, Any]:
    if split not in ("dev", "holdout"):
        raise ValueError("split must be dev or holdout")
    if suite not in SUITES:
        raise ValueError(f"suite must be one of {', '.join(SUITES)}")
    n_supported, n_rejected = (16, 12) if split == "dev" else (40, 12)
    output.mkdir(parents=True, exist_ok=True)
    images_dir = output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed + (0 if split == "dev" else 20_261_128))
    manifest: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    truths: list[dict[str, Any]] = []
    scenes = [_family_scene(split, i, rng) for i in range(n_supported)]
    scenes += [_refusal_scene(rng, i, split, suite) for i in range(n_rejected)]
    if suite == "v5":
        scenes = [_cross_style(scene, i) for i, scene in enumerate(scenes)]

    for i, scene in enumerate(scenes):
        image_id = f"{suite}-{split}-{i + 1:03d}"
        family_id = _family_id(scene)
        rendered = _render(scene, images_dir / image_id)
        image_rel = f"images/{rendered['path'].name}"
        manifest.append({"image_id": image_id, "family_id": family_id,
                         "image_sha256": rendered["sha256"], "source_type": "synthetic",
                         "split": f"{split}-{suite}", "image_path": image_rel,
                         "license_ref": "programmatic_synthetic_matplotlib_v2"})
        m_a, b_a, m_b, b_b = map(_num, (scene.m_a, scene.b_a, scene.m_b, scene.b_b))
        denom = scene.m_a - scene.m_b
        x_intersection = None if abs(denom) < 1e-12 else (scene.b_b - scene.b_a) / denom
        y_intersection = None if x_intersection is None else scene.m_a * x_intersection + scene.b_a
        visible_a = _visible_interval(scene.m_a, scene.b_a, scene.xlim, scene.ylim)
        visible_b = _visible_interval(scene.m_b, scene.b_b, scene.xlim, scene.ylim)
        series_truth: dict[str, Any] = {
            "A": {"slope": m_a, "intercept": b_a, "visible_x_interval": visible_a,
                  "orientation": "linear"},
            "B": ({"slope": None, "intercept": None, "orientation": "vertical", "x_constant": 0.5,
                   "visible_x_interval": None, "visible_y_interval": list(map(_num, scene.ylim))}
                  if scene.category == "vertical" else
                  {"slope": m_b, "intercept": b_b, "visible_x_interval": visible_b,
                   "orientation": "linear"}),
        }
        if scene.category == "curved":
            series_truth["A"] = {"orientation": "quadratic", "coefficient_x2": 0.035,
                                 "slope": m_a, "intercept": b_a, "visible_x_interval": visible_a}
        if scene.category == "line_occlusion":
            series_truth["visible_occlusion_x_interval"] = [-0.15, 0.15]
        is_supported = i < n_supported
        if is_supported:
            # Always choose x values within the visible support of each series.
            assert visible_a and visible_b
            xa = float(rng.uniform(visible_a[0] * 0.85 + visible_a[1] * 0.15,
                                   visible_a[0] * 0.15 + visible_a[1] * 0.85))
            xb = float(rng.uniform(visible_b[0] * 0.85 + visible_b[1] * 0.15,
                                   visible_b[0] * 0.15 + visible_b[1] * 0.85))
            requests = [
                ("read_y_a", f"A 線在 x={xa:g} 時，y 是多少？", "read_y", "A", _num(xa),
                 _num(scene.m_a * xa + scene.b_a)),
                ("read_y_b", f"B 線在 x={xb:g} 時，y 是多少？", "read_y", "B", _num(xb),
                 _num(scene.m_b * xb + scene.b_b)),
                ("intersection", "A 線和 B 線的交點座標是多少？", "intersection", None, None, None),
            ]
        else:
            requests = [("intersection", "A 線和 B 線的交點座標是多少？", "intersection", None, None, None)]
        intersection_visible = (x_intersection is not None and scene.xlim[0] <= x_intersection <= scene.xlim[1]
                                and scene.ylim[0] <= y_intersection <= scene.ylim[1])
        for qkind, text, intent, series, x_req, y_gold in requests:
            qid = f"{image_id}-{qkind}"
            questions.append({"image_id": image_id, "question_id": qid, "question_text": text})
            rejected_reason = None if is_supported else scene.category
            gold_status = ("unsupported" if not is_supported else
                           "no_visible_intersection" if intent == "intersection" and not intersection_visible else
                           "answerable")
            truths.append({
                "image_id": image_id,
                "family_id": family_id,
                "eligible_p0": is_supported,
                "ineligibility_reason": rejected_reason,
                "question_id": qid,
                "question_text": text,
                "intent_gold": intent,
                "series_id_gold": series,
                "x_requested": x_req,
                "gold_status": gold_status,
                "gold_x": _num(x_intersection) if intent == "intersection" and intersection_visible else None,
                "gold_y": _num(y_intersection) if intent == "intersection" and intersection_visible else y_gold,
                "tolerance_x": scene.step_x * 0.1 if intent == "intersection" else None,
                "tolerance_y": scene.step_y * 0.1,
                "annotation_source": "programmatic_exact_parameters",
                "verifier_status": "synthetic_ground_truth",
                "axis_truth": rendered["axes"],
                "plot_box_px": rendered["plot_box"],
                "secondary_plot_boxes_px": rendered["secondary_plot_boxes"],
                "image_width_px": rendered["width"],
                "image_height_px": rendered["height"],
                "series_truth": series_truth,
                "series_color_assignment": rendered["colors"],
                "ablation_tag": scene.ablation_tag,
                "scene_class": scene.category,
                "renderer": "matplotlib-v2",
                "style_truth": {"frame": scene.frame, "grid": scene.grid,
                                "tick_direction": scene.tick_direction, "legend": scene.legend,
                                "palette": scene.palette, "font": scene.font,
                                "line_width_px": scene.line_width,
                                "encoding": scene.image_format,
                                "seed": seed, "split_family": family_id},
            })

    (output / "manifest.json").write_text(json.dumps({"images": manifest}, ensure_ascii=False, indent=2) + "\n",
                                            encoding="utf-8")
    _write_jsonl(output / "questions.jsonl", questions)
    _write_jsonl(output / "truth.jsonl", truths)
    return {"split": split, "seed": seed, "images": len(manifest), "eligible": n_supported,
            "rejected": n_rejected, "questions": len(questions), "output": str(output)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--split", choices=("dev", "holdout"), required=True)
    parser.add_argument("--suite", choices=SUITES, default="v2")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.seed, args.split, args.output, args.suite), ensure_ascii=False))


if __name__ == "__main__":
    main()

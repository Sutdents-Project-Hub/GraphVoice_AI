"""Generate in-memory board photos and score their recovered physical endpoints."""

from __future__ import annotations

import argparse
import json
import math
import platform
from collections import Counter
from dataclasses import dataclass
from statistics import median
from time import perf_counter
from typing import Any

import cv2
import numpy as np

from app import board

DEV_SEED = 20261229
FINAL_SEED = 20261231
USABLE_COUNT = 100
REJECT_COUNT_PER_CLASS = 20
TOLERANCE_MM = 5.0
AXES = (board.AxisRange(min=-3, max=9, tick=1), board.AxisRange(min=-2, max=5, tick=1))
REJECT_CASES = {
    "parallel": "INTERSECTION_UNSTABLE",
    "outside": "INTERSECTION_OUTSIDE",
    "missing_rope": "LINE_MISSING",
    "missing_markers": "MARKERS_INSUFFICIENT",
}
P = 4


@dataclass(frozen=True)
class Example:
    image: bytes
    endpoints: np.ndarray
    kind: str
    hidden_markers: int


def _xy(mm):
    return tuple(np.rint(np.asarray(mm) * P).astype(int))


def _endpoints(rng, kind: str) -> np.ndarray:
    x = rng.uniform(81, 129)
    y = rng.uniform(51, 90)
    if kind == "parallel":
        m = rng.uniform(-0.31, 0.30)
        slopes = (m, m + rng.uniform(-0.025, 0.025))
        return np.asarray([[(left, y + offset + slope * (left - x)),
                            (right, y + offset + slope * (right - x))]
                           for offset, slope in zip((-14, 14), slopes, strict=True)
                           for left, right in [(rng.uniform(0, 16), rng.uniform(194, 210))]])
    if kind == "outside":
        # These in-frame segments diverge to the right; their supporting lines meet left of the plot.
        sign = rng.choice((-1, 1))
        left_x = rng.uniform(-85, -15)
        slopes = (rng.uniform(0.15, 0.23), rng.uniform(-0.23, -0.15))
        return np.asarray([[(column, 70 + sign * slope * (column - left_x))
                            for column in (rng.uniform(0, 14), rng.uniform(190, 210))]
                           for slope in slopes])

    while True:
        slopes = rng.uniform(-0.93, 0.93, size=2)
        if abs(slopes[0] - slopes[1]) >= 0.35:
            break
    endpoints = []
    for slope in slopes:
        # Some configurations use both edges and others have shorter segments entirely in frame.
        left, right = rng.uniform(1, 32), rng.uniform(178, 209)
        y_limits = sorted((x + (0 - y) / slope, x + (140 - y) / slope))
        left, right = max(left, y_limits[0]), min(right, y_limits[1])
        endpoints.append([(left, y + slope * (left - x)), (right, y + slope * (right - x))])
    return np.asarray(endpoints)


def _rope(page, ends, color, rng):
    t = np.linspace(0, 1, 100)
    delta = ends[1] - ends[0]
    normal = np.array([-delta[1], delta[0]]) / np.linalg.norm(delta)
    amplitude = rng.uniform(-2, 2)
    curve = ends[0] + t[:, None] * delta + np.sin(2 * np.pi * t)[:, None] * amplitude * normal
    curve += [board.PLOT_LEFT_MM, board.PLOT_TOP_MM]
    wiggle = np.sin(t * rng.uniform(4, 9) + rng.uniform(0, math.tau))
    radius = rng.uniform(0.9, 2.2) + 0.36 * wiggle
    points = np.rint(curve * P).astype(np.int32)
    cv2.polylines(page, [points + [P, P]], False, (133, 127, 121),
                  int(1.8 * radius.mean() * P), cv2.LINE_AA)
    for point, r in zip(points, radius, strict=True):
        cv2.circle(page, tuple(point), round(r * P), color, -1, cv2.LINE_AA)
    return curve


def make_example(rng, kind: str, hidden: int) -> Example:
    width, height = board.SHEET_WIDTH_MM * P, board.SHEET_HEIGHT_MM * P
    paper = np.full((height, width, 3), (237, 238, 235), dtype=np.uint8)
    left, top, pw, ph = board.PLOT_LEFT_MM, board.PLOT_TOP_MM, board.PLOT_WIDTH_MM, board.PLOT_HEIGHT_MM
    for x in range(left, left + pw + 1, pw // 6):
        cv2.line(paper, _xy((x, top)), _xy((x, top + ph)), (175, 178, 174), 1, cv2.LINE_AA)
    for y in range(top, top + ph + 1, ph // 4):
        cv2.line(paper, _xy((left, y)), _xy((left + pw, y)), (175, 178, 174), 1, cv2.LINE_AA)
    cv2.rectangle(paper, _xy((left, top)), _xy((left + pw, top + ph)), (74, 78, 72), 2, cv2.LINE_AA)

    dictionary = cv2.aruco.getPredefinedDictionary(board.MARKER_DICTIONARY)
    markers = rng.choice(len(board.MARKER_CENTERS_MM), hidden, replace=False)
    for marker_id, at in enumerate(board.MARKER_CENTERS_MM):
        x, y = _xy(np.asarray(at) - board.MARKER_SIZE_MM / 2)
        size = board.MARKER_SIZE_MM * P
        if marker_id not in markers:
            tag = cv2.aruco.generateImageMarker(dictionary, marker_id, size)
            paper[y:y + size, x:x + size] = tag[:, :, None]
        else:
            cv2.rectangle(paper, (x - 3, y - 3), (x + size + 3, y + size + 3),
                          (206, 202, 194), -1)

    endpoints = _endpoints(rng, kind)
    colors = [(int(rng.integers(155, 229)), int(rng.integers(18, 65)), int(rng.integers(28, 80))),
              (int(rng.integers(24, 69)), int(rng.integers(52, 110)), int(rng.integers(155, 229)))]
    ropes = 1 if kind == "missing_rope" else 2
    for k in range(ropes):
        curve = _rope(paper, endpoints[k], colors[k], rng)
        if rng.random() < 0.6:
            # Simulated finger or clip over an interior segment, leaving both ends visible.
            center = _xy(curve[int(rng.integers(18, 82))])
            color = (185, 138, 106) if rng.random() < 0.5 else (91, 95, 95)
            cv2.ellipse(paper, center, (int(rng.integers(3, 8)) * P, int(rng.integers(4, 9)) * P),
                        float(rng.uniform(0, 180)), 0, 360, color, -1, cv2.LINE_AA)

    # Procedural desk texture and a directional sheet shadow.
    w, h = 1100, 860
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    grain = (4 * np.sin(yy * 0.13 + np.sin(xx * 0.014)) + 2 * np.sin(yy * 0.49 + xx * 0.012))
    desk = np.clip(np.asarray([151, 131, 111]) + grain[:, :, None], 0, 255).astype(np.uint8)
    scale, angle = rng.uniform(0.53, 0.77), rng.uniform(-0.32, 0.32)
    if rng.random() < 0.20:
        angle += rng.choice((math.pi, -math.pi / 2, math.pi / 2))
        scale = min(scale, 0.61)
    origin = np.array([width / 2, height / 2])
    frame = np.asarray([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                       dtype=np.float32)
    rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    corners = (frame - origin) @ rotation.T * scale + [w / 2, h / 2]
    corners += rng.uniform(-45, 45, size=(4, 2))
    corners = np.clip(corners, [8, 8], [w - 9, h - 9]).astype(np.float32)
    camera = cv2.getPerspectiveTransform(frame, corners)
    cv2.fillConvexPoly(desk, np.rint(corners + [6, 8]).astype(np.int32), (108, 94, 82))
    photo = cv2.warpPerspective(paper, camera, (w, h), dst=desk, borderMode=cv2.BORDER_TRANSPARENT)

    xx, yy = xx / w - 0.5, yy / h - 0.5
    lighting = rng.uniform(0.70, 1.05) + rng.uniform(-0.36, 0.36) * xx + rng.uniform(-0.32, 0.32) * yy
    if rng.random() < 0.66:
        shadow = xx * rng.uniform(-1.2, 1.2) + yy - rng.uniform(-0.28, 0.28)
        lighting -= rng.uniform(0.10, 0.32) / (1 + np.exp(-shadow * 50))
    gain = rng.uniform(0.78, 1.23, size=3).astype(np.float32)
    grain = rng.normal(0, rng.uniform(0, 3.2), size=(h, w)).astype(np.float32)
    photo = np.clip(photo * (lighting[:, :, None] * gain) + grain[:, :, None], 0, 255).astype(np.uint8)
    sigma = rng.uniform(0.35, 1.0)
    photo = cv2.GaussianBlur(photo, (0, 0), sigma)
    encoded, data = cv2.imencode(".jpg", cv2.cvtColor(photo, cv2.COLOR_RGB2BGR),
                                  [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(59, 95))])
    if not encoded:
        raise RuntimeError("Could not encode synthetic board JPEG.")
    return Example(data.tobytes(), endpoints, kind, hidden)


def _endpoint_errors(lesson: board.Lesson, truth: np.ndarray) -> list[float]:
    errors = []
    for line, ends in zip(lesson.lines, truth, strict=True):
        columns = np.array([line.from_, line.to])
        values = line.m * columns + line.b
        estimate = np.column_stack((
            (columns - AXES[0].min) / (AXES[0].max - AXES[0].min) * board.PLOT_WIDTH_MM,
            (AXES[1].max - values) / (AXES[1].max - AXES[1].min) * board.PLOT_HEIGHT_MM,
        ))
        errors.extend(float(error) for error in np.linalg.norm(estimate - ends, axis=1))
    return errors


def evaluate(split: str) -> dict[str, Any]:
    seed = FINAL_SEED if split == "final" else DEV_SEED
    usable_count = USABLE_COUNT if split == "final" else 40
    reject_count = REJECT_COUNT_PER_CLASS if split == "final" else 8
    rng = np.random.default_rng(seed)
    cases = [("usable", index % 5) for index in range(usable_count)]
    for kind in REJECT_CASES:
        cases.extend((kind, 5 + index % 3 if kind == "missing_markers" else index % 5)
                     for index in range(reject_count))
    timings: list[float] = []
    endpoint_maxima: list[float] = []
    counts: dict[str, Counter[str]] = {kind: Counter() for kind in ("usable", *REJECT_CASES)}
    hidden_counts: dict[int, Counter[str]] = {n: Counter() for n in range(5)}
    failures = []
    for index, (kind, hidden) in enumerate(cases):
        example = make_example(rng, kind, hidden)
        started = perf_counter()
        result = board.read_board(example.image, *AXES)
        timings.append((perf_counter() - started) * 1000)
        if result.lesson is None:
            status = result.reason or "UNKNOWN"
            if kind == "usable" or status != REJECT_CASES[kind]:
                failures.append({"index": index, "class": kind, "hidden_markers": hidden, "outcome": status})
        elif kind == "usable":
            error = max(_endpoint_errors(result.lesson, example.endpoints))
            endpoint_maxima.append(error)
            status = "within_5_mm" if error <= TOLERANCE_MM else "over_5_mm"
            if status == "over_5_mm":
                failures.append({"index": index, "class": kind, "hidden_markers": hidden,
                                 "outcome": status, "max_error_mm": round(error, 3)})
        else:
            status = "false_accept"
            failures.append({"index": index, "class": kind, "hidden_markers": hidden, "outcome": status})
        counts[kind][status] += 1
        if kind == "usable":
            hidden_counts[hidden][status] += 1
    return {
        "split": split,
        "seed": seed,
        "environment": {"platform": platform.platform(), "python": platform.python_version(),
                        "opencv": cv2.__version__, "opencv_threads": cv2.getNumThreads(), "processes": 1},
        "total": len(cases),
        "usable_total": usable_count,
        "within_5_mm": counts["usable"]["within_5_mm"],
        "required_reject_total": len(REJECT_CASES) * reject_count,
        "false_accepts": sum(counts[kind]["false_accept"] for kind in REJECT_CASES),
        "processing_ms": {"median": round(median(timings), 3),
                          "p95": round(float(np.percentile(timings, 95)), 3),
                          "max": round(max(timings), 3)},
        "accepted_usable_endpoint_max_mm": {
            "median": round(median(endpoint_maxima), 3) if endpoint_maxima else None,
            "max": round(max(endpoint_maxima), 3) if endpoint_maxima else None,
        },
        "by_class": {kind: dict(counts[kind]) for kind in counts},
        "usable_by_hidden_markers": {n: dict(counter) for n, counter in hidden_counts.items()},
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("dev", "final"))
    args = parser.parse_args()
    cv2.setNumThreads(1)
    print(json.dumps(evaluate(args.split), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

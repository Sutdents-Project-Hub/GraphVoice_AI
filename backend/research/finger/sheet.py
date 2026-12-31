"""A4 tactile sheet renderer and ArUco homography estimator.

Reads SHEET and SAMPLE_LESSON directly from web/lib/lesson.ts so sheet geometry
stays aligned with the shared TypeScript contract.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
LESSON_TS_PATH = REPO_ROOT / "web" / "lib" / "lesson.ts"


@dataclass(frozen=True)
class SheetConfig:
    width_mm: float
    height_mm: float
    plot_left_mm: float
    plot_top_mm: float
    plot_width_mm: float
    plot_height_mm: float
    marker_size_mm: float
    marker_centers_mm: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class LessonLine:
    id: str
    name: str
    m: float
    b: float
    x_from: float
    x_to: float


@dataclass(frozen=True)
class LessonConfig:
    id: str
    title: str
    x_min: float
    x_max: float
    x_tick: float
    y_min: float
    y_max: float
    y_tick: float
    lines: tuple[LessonLine, ...]
    goal_x: float
    goal_y: float


def _strip_ts_comments(text: str) -> str:
    text = re.sub(r"//.*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return text


def _extract_ts_object(text: str, marker: str) -> str:
    idx = text.index(marker)
    start = text.index("{", idx)
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise ValueError(f"Unclosed object literal after {marker!r}")


def _ts_obj_to_json(obj_text: str) -> Any:
    s = _strip_ts_comments(obj_text)
    s = re.sub(r"([\{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', s)
    s = re.sub(r",\s*([}\]])", r"\1", s)
    return json.loads(s)


def load_lesson_contract(path: Path = LESSON_TS_PATH) -> tuple[SheetConfig, LessonConfig]:
    """Parse SHEET and SAMPLE_LESSON from web/lib/lesson.ts."""
    raw = path.read_text(encoding="utf-8")
    sheet_raw = _ts_obj_to_json(_extract_ts_object(raw, "export const SHEET"))
    lesson_raw = _ts_obj_to_json(_extract_ts_object(raw, "export const SAMPLE_LESSON"))

    sheet = SheetConfig(
        width_mm=float(sheet_raw["width"]),
        height_mm=float(sheet_raw["height"]),
        plot_left_mm=float(sheet_raw["plot"]["left"]),
        plot_top_mm=float(sheet_raw["plot"]["top"]),
        plot_width_mm=float(sheet_raw["plot"]["width"]),
        plot_height_mm=float(sheet_raw["plot"]["height"]),
        marker_size_mm=float(sheet_raw["marker"]["size"]),
        marker_centers_mm=tuple((float(p[0]), float(p[1])) for p in sheet_raw["marker"]["at"]),
    )
    lines = tuple(
        LessonLine(
            id=str(ln["id"]),
            name=str(ln["name"]),
            m=float(ln["m"]),
            b=float(ln["b"]),
            x_from=float(ln["from"]),
            x_to=float(ln["to"]),
        )
        for ln in lesson_raw["lines"]
    )
    lesson = LessonConfig(
        id=str(lesson_raw["id"]),
        title=str(lesson_raw["title"]),
        x_min=float(lesson_raw["x"]["min"]),
        x_max=float(lesson_raw["x"]["max"]),
        x_tick=float(lesson_raw["x"]["tick"]),
        y_min=float(lesson_raw["y"]["min"]),
        y_max=float(lesson_raw["y"]["max"]),
        y_tick=float(lesson_raw["y"]["tick"]),
        lines=lines,
        goal_x=float(lesson_raw["goal"]["x"]),
        goal_y=float(lesson_raw["goal"]["y"]),
    )
    return sheet, lesson


def data_to_sheet(sheet: SheetConfig, lesson: LessonConfig, x: float, y: float) -> tuple[float, float]:
    sx = sheet.plot_left_mm + ((x - lesson.x_min) / (lesson.x_max - lesson.x_min)) * sheet.plot_width_mm
    sy = sheet.plot_top_mm + ((lesson.y_max - y) / (lesson.y_max - lesson.y_min)) * sheet.plot_height_mm
    return sx, sy


def marker_corners_mm(sheet: SheetConfig, marker_id: int) -> np.ndarray:
    """Return 4x2 marker corner coordinates in sheet mm, matching OpenCV ArUco order (TL, TR, BR, BL)."""
    cx, cy = sheet.marker_centers_mm[marker_id]
    half = sheet.marker_size_mm / 2.0
    return np.array(
        [
            [cx - half, cy - half],
            [cx + half, cy - half],
            [cx + half, cy + half],
            [cx - half, cy + half],
        ],
        dtype=np.float64,
    )


def get_aruco_dict() -> cv2.aruco.Dictionary:
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def render_sheet(
    sheet: SheetConfig,
    lesson: LessonConfig,
    px_per_mm: float = 6.0,
) -> np.ndarray:
    """Render the A4 landscape tactile sheet as a BGR uint8 image.

    Does NOT highlight the intersection point so the rendered sheet matches what
    a student explores before finding the answer.
    """
    w = int(round(sheet.width_mm * px_per_mm))
    h = int(round(sheet.height_mm * px_per_mm))
    img = np.full((h, w, 3), 255, dtype=np.uint8)

    def to_px(x_mm: float, y_mm: float) -> tuple[int, int]:
        return int(round(x_mm * px_per_mm)), int(round(y_mm * px_per_mm))

    # Subtle plot border and grid lines
    p0 = to_px(sheet.plot_left_mm, sheet.plot_top_mm)
    p1 = to_px(sheet.plot_left_mm + sheet.plot_width_mm, sheet.plot_top_mm + sheet.plot_height_mm)
    grid_color = (225, 225, 225)
    axis_color = (30, 30, 30)

    # Vertical grid lines & x ticks
    x_val = lesson.x_min
    while x_val <= lesson.x_max + 1e-9:
        sx, sy_bot = data_to_sheet(sheet, lesson, x_val, lesson.y_min)
        _, sy_top = data_to_sheet(sheet, lesson, x_val, lesson.y_max)
        cv2.line(img, to_px(sx, sy_top), to_px(sx, sy_bot), grid_color, max(1, int(px_per_mm * 0.25)), cv2.LINE_AA)
        cv2.line(img, to_px(sx, sy_bot), to_px(sx, sy_bot + 2.2), axis_color, max(2, int(px_per_mm * 0.45)), cv2.LINE_AA)
        label = f"{x_val:g}"
        tx, ty = to_px(sx - 1.5, sy_bot + 7.2)
        cv2.putText(img, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.16 * px_per_mm, axis_color, max(1, int(px_per_mm * 0.35)), cv2.LINE_AA)
        x_val += lesson.x_tick

    # Horizontal grid lines & y ticks
    y_val = lesson.y_min
    while y_val <= lesson.y_max + 1e-9:
        sx_l, sy = data_to_sheet(sheet, lesson, lesson.x_min, y_val)
        sx_r, _ = data_to_sheet(sheet, lesson, lesson.x_max, y_val)
        cv2.line(img, to_px(sx_l, sy), to_px(sx_r, sy), grid_color, max(1, int(px_per_mm * 0.25)), cv2.LINE_AA)
        cv2.line(img, to_px(sx_l - 2.2, sy), to_px(sx_l, sy), axis_color, max(2, int(px_per_mm * 0.45)), cv2.LINE_AA)
        label = f"{y_val:g}"
        tx, ty = to_px(sx_l - 7.5, sy + 1.5)
        cv2.putText(img, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.16 * px_per_mm, axis_color, max(1, int(px_per_mm * 0.35)), cv2.LINE_AA)
        y_val += lesson.y_tick

    # Plot box / axes (slightly thicker x and y axes)
    cv2.rectangle(img, p0, p1, (160, 160, 160), max(1, int(px_per_mm * 0.3)))
    axis_thick = max(2, int(round(px_per_mm * 0.7)))
    cv2.line(img, to_px(sheet.plot_left_mm, sheet.plot_top_mm + sheet.plot_height_mm), to_px(sheet.plot_left_mm + sheet.plot_width_mm, sheet.plot_top_mm + sheet.plot_height_mm), axis_color, axis_thick, cv2.LINE_AA)
    cv2.line(img, to_px(sheet.plot_left_mm, sheet.plot_top_mm), to_px(sheet.plot_left_mm, sheet.plot_top_mm + sheet.plot_height_mm), axis_color, axis_thick, cv2.LINE_AA)

    # Lines A (blue) and B (vermilion) in BGR
    palette = {"a": (190, 90, 20), "b": (30, 85, 220)}
    line_thick = max(3, int(round(px_per_mm * 1.1)))
    for ln in lesson.lines:
        y0 = ln.m * ln.x_from + ln.b
        y1 = ln.m * ln.x_to + ln.b
        s0 = data_to_sheet(sheet, lesson, ln.x_from, y0)
        s1 = data_to_sheet(sheet, lesson, ln.x_to, y1)
        color = palette.get(ln.id, (40, 40, 40))
        cv2.line(img, to_px(*s0), to_px(*s1), color, line_thick, cv2.LINE_AA)

    # Minimal ASCII header (cv2.putText does not render CJK glyphs)
    cv2.putText(
        img,
        f"GraphVoice Tactile Sheet ({lesson.id}) | A4 {sheet.width_mm:g}x{sheet.height_mm:g} mm",
        to_px(42, 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.13 * px_per_mm,
        (90, 90, 90),
        max(1, int(px_per_mm * 0.28)),
        cv2.LINE_AA,
    )

    # 8 ArUco DICT_4X4_50 markers
    aruco_dict = get_aruco_dict()
    marker_px = int(round(sheet.marker_size_mm * px_per_mm))
    for marker_id, (cx_mm, cy_mm) in enumerate(sheet.marker_centers_mm):
        marker_img = cv2.aruco.generateImageMarker(aruco_dict, marker_id, marker_px)
        x0 = int(round((cx_mm - sheet.marker_size_mm / 2.0) * px_per_mm))
        y0 = int(round((cy_mm - sheet.marker_size_mm / 2.0) * px_per_mm))
        img[y0 : y0 + marker_px, x0 : x0 + marker_px] = cv2.cvtColor(marker_img, cv2.COLOR_GRAY2BGR)

    return img


def make_detector() -> cv2.aruco.ArucoDetector:
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    return cv2.aruco.ArucoDetector(get_aruco_dict(), params)


def detect_homography(
    image_bgr: np.ndarray,
    sheet: SheetConfig,
    detector: cv2.aruco.ArucoDetector,
    min_markers: int = 2,
) -> tuple[np.ndarray | None, list[int]]:
    """Detect ArUco markers and compute image-pixel -> sheet-mm homography.

    Returns (H_img_to_mm, sorted_detected_ids). Uses all 4 corners of each valid
    marker (id 0..len(centers)-1). Requires at least `min_markers` markers so a
    single 16 mm marker does not extrapolate wildly across a 297 mm page.
    """
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = detector.detectMarkers(gray)
    if ids is None:
        return None, []

    valid_ids: list[int] = []
    src_pts: list[np.ndarray] = []
    dst_pts: list[np.ndarray] = []
    seen: set[int] = set()
    n_expected = len(sheet.marker_centers_mm)

    for c, raw_id in zip(corners, ids.flatten()):
        mid = int(raw_id)
        if 0 <= mid < n_expected and mid not in seen:
            seen.add(mid)
            valid_ids.append(mid)
            src_pts.append(c.reshape(4, 2).astype(np.float64))
            dst_pts.append(marker_corners_mm(sheet, mid))

    valid_ids.sort()
    if len(valid_ids) < min_markers:
        return None, valid_ids

    src = np.vstack(src_pts)
    dst = np.vstack(dst_pts)
    H, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    if H is None:
        return None, valid_ids

    # Refine with ordinary least squares on RANSAC inliers for sub-mm accuracy
    if inliers is not None:
        mask = inliers.ravel().astype(bool)
        if mask.sum() >= 4:
            H_ref, _ = cv2.findHomography(src[mask], dst[mask], method=0)
            if H_ref is not None:
                H = H_ref

    return H, valid_ids


def apply_homography(H: np.ndarray, pts_xy: np.ndarray) -> np.ndarray:
    """Apply 3x3 homography to Nx2 (or 2,) points."""
    arr = np.asarray(pts_xy, dtype=np.float64)
    single = arr.ndim == 1
    if single:
        arr = arr.reshape(1, 2)
    out = cv2.perspectiveTransform(arr.reshape(-1, 1, 2), H).reshape(-1, 2)
    return out[0] if single else out

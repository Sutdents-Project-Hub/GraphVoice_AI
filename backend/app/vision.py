import csv
import hashlib
import io
import itertools
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .config import DEFAULT_CONFIG, ParserConfig
from .math_engine import QualityError, calibrate, estimate_from_pixels
from .schemas import (
    Axes,
    Axis,
    Box,
    Evidence,
    Point,
    Quality,
    Scene,
    Series,
    SeriesID,
    Size,
    Tick,
    Versions,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
QUERIES = ["overview", "list_series", "read_y", "intersection", "compare_at_x", "compare_slope", "axis_intercept"]
IDS: tuple[SeriesID, SeriesID] = ("series_a", "series_b")
NAMES = ("線 A", "線 B")


class ImageError(ValueError):
    def __init__(self, code: str, status: int) -> None:
        self.code = code
        self.status = status


@dataclass
class Parsed:
    scene: Scene
    artifacts: dict[str, bytes]


@dataclass
class Fitted:
    mask: np.ndarray[Any, Any]
    hue: int
    endpoints: tuple[Point, Point]
    residual: float
    count: int
    color: str
    error: float
    samples: list[list[float]]
    legend: tuple[str, Evidence] | None = None
    visible_spans: list[tuple[int, int]] = field(default_factory=list)


def png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def normalize(data: bytes) -> Image.Image:
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError("IMAGE_TOO_LARGE", 413)
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as img:
            if img.format not in {"PNG", "JPEG"} or getattr(img, "n_frames", 1) != 1:
                raise ImageError("UNSUPPORTED_MEDIA", 415)
            if max(img.size) > 4096 or img.width * img.height > 12_000_000:
                raise ImageError("IMAGE_TOO_LARGE", 413)
            normalized = ImageOps.exif_transpose(img).convert("RGBA")
            white = Image.new("RGBA", normalized.size, "white")
            white.alpha_composite(normalized)
            return white.convert("RGB")
    except Image.DecompressionBombError as error:
        raise ImageError("IMAGE_TOO_LARGE", 413) from error
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        if isinstance(error, ImageError):
            raise
        raise ImageError("UNSUPPORTED_MEDIA", 415) from error


def _runs(values: np.ndarray[Any, Any]) -> list[tuple[int, int]]:
    points = np.flatnonzero(np.diff(np.r_[False, values, False]))
    return [(int(a), int(b)) for a, b in zip(points[::2], points[1::2])]


def _spines(mask: np.ndarray[Any, Any], minimum: int) -> list[tuple[int, int, int]]:
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, max(9, minimum // 2)), np.uint8))
    _, _, stats, centers = cv2.connectedComponentsWithStats(opened)
    return [
        (round(centers[i][1]), int(left), int(left + width - 1))
        for i, (left, _, width, height, _) in enumerate(stats)
        if i and width >= minimum and height <= 9
    ]


@dataclass(frozen=True)
class CrossAxes:
    x: int
    y: int
    tick_radius: int = 0
    grid_x: tuple[float, ...] = ()
    grid_y: tuple[float, ...] = ()
    dark_grid: bool = False


def _printed_grid(
    gray: np.ndarray[Any, Any], cross: CrossAxes, chroma: np.ndarray[Any, Any] | None = None
) -> CrossAxes:
    """Measure actual light rulings, independently from the dark tick ink."""
    axes: list[tuple[float, ...]] = []
    for aligned, origin, axis in ((gray, cross.x, cross.y), (gray.T, cross.y, cross.x)):
        ruled = aligned < 211
        if chroma is not None:
            ruled |= (chroma if not axes else chroma.T) >= 35
        bands = _runs(ruled.sum(axis=0) > aligned.shape[0] * 0.45)
        marks = [(i + j - 1) / 2 for i, j in bands if j - i <= 14]
        if (
            not 7 <= len(marks) <= 64
            or min(abs(x - origin) for x in marks) > 3
            or not marks[1] <= origin <= marks[-2]
        ):
            return cross
        steps = np.diff(marks)
        if min(steps) < 40 or np.ptp(steps) > 5:
            return cross
        # A grid by itself is not a ruler. Check the dark tick extensions
        # on both sides of the axis at the measured grid intersections.
        dark = aligned[axis - 7 : axis + 8] < 110
        observed = [
            m for m in marks if abs(m - origin) > 4 and dark[:, round(m) - 3 : round(m) + 4].any(axis=1).all()
        ]
        if len(observed) < max(3, 0.6 * (len(marks) - 1)):
            return cross
        # A thresholded band can be asymmetric after scaling. Measure
        # its ink centroid across the page without moving it to a fitted grid.
        refined = []
        for m in marks:
            if abs(m - origin) <= 4:
                continue
            lo, hi = max(0, round(m) - 4), min(aligned.shape[1], round(m) + 5)
            weights = np.median(255 - aligned[:, lo:hi], axis=0)
            center = float(np.average(np.arange(lo, hi), weights=weights)) if weights.sum() else m
            refined.append(center if abs(center - m) <= 1 else m)
        axes.append(tuple(refined))
    dark_grid = np.median(gray[:, [round(m) for m in axes[0]]]) < 160
    return CrossAxes(cross.x, cross.y, cross.tick_radius, axes[0], axes[1], bool(dark_grid))


def _dense_ink(gray: np.ndarray[Any, Any], cross: CrossAxes, evidence: list[Evidence]) -> None:
    """Subtract a measured gray ruling, retaining darker horizontal strokes."""
    y = cross.y + 17
    rows = gray[y:cross.y + 71]
    baseline = np.median(rows, axis=1)[:, None]
    ruling = baseline < 250
    dark_ruling = (baseline < 160) & (rows < 160)
    contrast = (ruling & (baseline - rows > 34)).astype(np.uint8)
    bars = cv2.morphologyEx(contrast, cv2.MORPH_OPEN, np.ones((1, 9), np.uint8))
    gray[gray >= 123] = 255
    restored = cv2.morphologyEx(rows, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8))
    rows[:] = np.where(bars, 50, np.where(ruling, restored, rows))
    # A faint bar only becomes visible after the first vertical pass.
    # Reconnect it to ink up to two pixels away, only where the original
    # pixels and their row both show a dark ruling, never across white.
    joined = cv2.morphologyEx(rows, cv2.MORPH_OPEN, np.ones((3, 1), np.uint8))
    rows[:] = np.where(dark_ruling & (rows == 255), joined, rows)

    # Two neighboring labels can be overprinted on the shared origin.
    # Identify a single tall, overlapping ink cluster, before reading
    # either axis. Do not remove any separate numeral at the origin.
    left = max(0, cross.x - 72)
    joint = rows[:, left:cross.x - 14]
    if not joint.size:
        return
    joined = cv2.dilate((joint < 145).astype(np.uint8), np.ones((3, 3), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
    for i, (u, v, w, h, _) in enumerate(stats):
        if i and h >= 40 and w >= 20 and v <= 6 and v + h >= 41 and u > 0:
            evidence.append(Evidence(
                id="shared-label", kind="quality_check", source="cv",
                bbox_px=Box(left=int(left+u), top=int(y+v), right=int(left+u+w), bottom=int(y+v+h)),
                metadata={"reason": "overprinted_labels", "excluded": True},
            ))
            joint[labels == i] = 255
            break


def _dense_boundary(row: np.ndarray[Any, Any], split: int) -> int:
    # Never bisect a tall numeral at the midpoint between adjacent ticks.
    # Ignore a thin horizontal sign when finding the end of that numeral.
    tall = (row < 145).sum(axis=0) >= 4
    for a, b in _runs(tall):
        if a < split < b and b - a <= 26:
            return b if split >= (a + b) / 2 else a
    return split



def _grid_label(
    gray: np.ndarray[Any, Any],
    cross: CrossAxes,
    axis: str,
    p: int,
) -> tuple[np.ndarray[Any, Any], int, int]:
    # In large print the minus occupies the space *before* the digit.
    # Limit each window to a single cell so a neighbouring sign cannot leak in.
    dx = float(np.median(np.diff(cross.grid_x)))
    dy = float(np.median(np.diff(cross.grid_y)))
    if axis == "x":
        x, y = max(0, p - round(dx * 0.66)), cross.y + cross.tick_radius + 3
        right, bottom = p + round(dx * 0.32), cross.y + round(dy * 0.88)
    else:
        x, y = max(0, cross.x - round(dx * 1.15)), max(0, p - round(dy * 0.42))
        right, bottom = cross.x - cross.tick_radius - 2, p + round(dy * 0.31)
    if cross.dark_grid:
        # In dense ruled plots the number can straddle the next gray
        # ruling. Keep the cell centered and exclude the longer black tick.
        if axis == "x":
            x, right = max(0, p - round(dx * 0.5)), p + round(dx * 0.5)
            y, bottom = cross.y + 17, cross.y + min(71, round(1.45 * dy))
            if max(dx, dy) <= 55:
                row = gray[y:bottom]
                x = max(0, p - 40) if p == round(cross.grid_x[0]) else _dense_boundary(row, x)
                right = p + 40 if p == round(cross.grid_x[-1]) else _dense_boundary(row, right)
        else:
            x, right = max(0, cross.x - 92), cross.x - 14
            y, bottom = max(0, p - 22), p + 21
    tile = gray[y:bottom, x:right].copy()
    if tile.size and cross.dark_grid and max(dx, dy) <= 55:
        _, parts, stats, _ = cv2.connectedComponentsWithStats((tile < 174).astype(np.uint8))
        tile[stats[parts, 4] < 7] = 255
    if axis == "y" and abs(p - cross.y - dy) <= 3:
        # The last x numeral may enter the top left corner of this crop.
        # Keep the horizontal minus on the tick's own baseline.
        _, parts, stats, _ = cv2.connectedComponentsWithStats((tile < 174).astype(np.uint8))
        for i, (u, v, w, h, _) in enumerate(stats):
            if i and v == 0 and u + w < 0.47 * dx and h < 0.35 * dy and h > w:
                tile[parts == i] = 255
    return tile, x, y


def _bridge_cross_gaps(mask: np.ndarray[Any, Any], chromatic: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    # A shallow colored stroke can cover a short piece of a spine. Join only gaps
    # backed by color, and only for axis detection, never for the data lines.
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 37), np.uint8))
    return mask | (closed & chromatic)


def _cross_frames(
    gray: np.ndarray[Any, Any], chroma: np.ndarray[Any, Any], minimum: int,
) -> list[tuple[Box, CrossAxes]]:
    dark = ((gray < 133) & (chroma < 35)).astype(np.uint8)
    chromatic = (chroma >= 35).astype(np.uint8)
    # A faded antialias fringe can split a gray axis next to a tick.
    # Permit only one or two pixels with measured gray ink, never white.
    fringe = (gray < 156) & (chroma < 35)
    h_join = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))
    v_join = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((3, 1), np.uint8))
    horizontal_ink = _bridge_cross_gaps(dark | ((h_join != 0) & fringe), chromatic)
    vertical_ink = _bridge_cross_gaps((dark | ((v_join != 0) & fringe)).T.copy(), chromatic.T.copy())
    horizontal = _spines(horizontal_ink, minimum)
    vertical = _spines(vertical_ink, minimum)
    intersections = horizontal_ink & vertical_ink.T
    frames = []
    for y, left, right in horizontal:
        for x, top, bottom in vertical:
            # Both strokes must extend well past their intersection. A corner,
            # or two strokes that nearly meet, cannot establish an interior origin.
            if (
                min(x - left, right - x) >= max(24, (right - left) * 0.10)
                and min(y - top, bottom - y) >= max(24, (bottom - top) * 0.10)
                and intersections[y - 1 : y + 2, x - 1 : x + 2].any()
            ):
                frames.append((Box(left=left, top=top, right=right, bottom=bottom), CrossAxes(x, y)))
    return frames


def _locate_frame(rgb: np.ndarray[Any, Any], config: ParserConfig) -> tuple[Box, str, CrossAxes | None]:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    max_v = rgb.max(axis=2).astype(np.int16)
    min_v = rgb.min(axis=2).astype(np.int16)
    chroma = max_v - min_v
    # Dark gray rulings often look like dozens of independent plots. A
    # unique dark axis pair must have its own tick AND grid evidence. Other
    # long dark spines (e.g. insets) forbid this shortcut.
    ink = np.where(chroma < 35, gray, 255)
    projected = [_runs((a < 100).sum(axis=0) > a.shape[0] * 0.55) for a in (ink, ink.T)]
    if all(len(bands) == 1 and 1 <= bands[0][1] - bands[0][0] <= 8 for bands in projected):
        x, y = (round((bands[0][0] + bands[0][1] - 1) / 2) for bands in projected)
        if min(x, y, gray.shape[1] - x, gray.shape[0] - y) >= 24:
            proposed = _printed_grid(ink, CrossAxes(x, y, 9), chroma)
            if proposed.grid_x and all(
                abs(p - axis) <= 5
                for mat, axis in ((ink, y), (ink.T, x))
                for p, _, _ in _spines((mat < 100).astype(np.uint8), config.minimum_plot_px)
            ):
                outer = Box(
                    left=int(np.floor(proposed.grid_x[0])),
                    right=int(np.ceil(proposed.grid_x[-1])),
                    top=int(np.floor(proposed.grid_y[0])),
                    bottom=int(np.ceil(proposed.grid_y[-1])),
                )
                if min(outer.right - outer.left, outer.bottom - outer.top) >= config.minimum_plot_px:
                    interior = gray[outer.top : outer.bottom, outer.left : outer.right]
                    if np.mean(interior > 220) < 0.72 or np.mean(interior < 100) > 0.12:
                        raise QualityError("LOW_IMAGE_CLARITY")
                    measured = _measure_ticks(ink, chroma, outer, proposed)
                    return (
                        outer,
                        "cross",
                        CrossAxes(
                            x, y, measured.tick_radius, proposed.grid_x, proposed.grid_y, proposed.dark_grid
                        ),
                    )
    mask = ((gray < 157) & (chroma < 50)).astype(np.uint8)
    horizontal = _spines(mask, config.minimum_plot_px)
    vertical = _spines(mask.T.copy(), config.minimum_plot_px)
    choices = []
    for top, left, right in horizontal:
        for bottom, left2, right2 in horizontal:
            if bottom - top < config.minimum_plot_px or abs(left - left2) > 8 or abs(right - right2) > 8:
                continue
            lefts = [(x, a, b) for x, a, b in vertical if abs(x - left) <= 8]
            rights = [(x, a, b) for x, a, b in vertical if abs(x - right) <= 8]
            for lx, ta, ba in lefts:
                for rx, tb, bb in rights:
                    if (
                        max(abs(ta - top), abs(tb - top)) <= 8
                        # Endpoint ticks may extend beyond the actual corner.
                        and -8 <= ba - bottom <= 12
                        and -8 <= bb - bottom <= 12
                        and lx >= 18
                        and bottom < rgb.shape[0] - 16
                        and rx - lx >= config.minimum_plot_px
                    ):
                        choices.append(Box(left=lx, right=rx, top=top, bottom=bottom))
    rectangles = list(choices)
    # Collect both styles before selecting any frame. Otherwise a rectangular
    # inset can silently hide a second, larger L-axis plot (or vice versa).
    # A rectangle's own left/bottom pair produces the same geometry and is
    # treated as the same frame by the shared geometry check below.
    for bottom, left, right in horizontal:
        for lx, top, end in vertical:
            if (
                abs(lx - left) <= 8
                and -8 <= end - bottom <= 12
                and bottom - top >= config.minimum_plot_px
                and right - lx >= config.minimum_plot_px
                and lx >= 18
                and bottom < rgb.shape[0] - 16
            ):
                choices.append(Box(left=lx, right=right, top=top, bottom=bottom))
    crosses = _cross_frames(gray, chroma, config.minimum_plot_px)
    if len(crosses) > 1 or (crosses and choices):
        raise QualityError("MULTIPLE_PLOT_FRAMES")
    cross = None
    if crosses:
        extent, cross = crosses[0]
        ink = np.where(chroma < 35, gray, 255)
        cross = _measure_ticks(ink, chroma, extent, cross)
        if cross.tick_radius:
            _restore_large_ticks(ink, chroma, cross)
        box = _cross_box(ink, extent, cross)
        frame_type = "cross"
    elif not choices:
        raise QualityError("UNSUPPORTED_GRAPH")
    else:
        legal = sorted(choices, key=lambda box: (box.right - box.left) * (box.bottom - box.top), reverse=True)
        box = legal[0]
        if any(
            abs(other.left - box.left)
            + abs(other.right - box.right)
            + abs(other.top - box.top)
            + abs(other.bottom - box.bottom)
            > 30
            for other in legal[1:]
        ):
            raise QualityError("MULTIPLE_PLOT_FRAMES")
        frame_type = "rectangle" if rectangles else "l_axis"
    interior = gray[box.top + 4 : box.bottom - 3, box.left + 4 : box.right - 3]
    if np.mean(interior > 220) < 0.84:
        raise QualityError("LOW_IMAGE_CLARITY")
    return box, frame_type, cross


def locate(rgb: np.ndarray[Any, Any], config: ParserConfig) -> Box:
    return _locate_frame(rgb, config)[0]


@lru_cache(maxsize=1)
def ocr_version() -> tuple[str | None, str | None]:
    if os.getenv("GRAPHVOICE_DESKTOP") == "1":
        from .embedded_ocr import version as embedded_version

        return embedded_version()
    if not shutil.which("tesseract"):
        return None, None
    try:
        version = subprocess.run(
            ["tesseract", "--version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        ).stdout.splitlines()[0]
        langs = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        ).stdout.splitlines()[0]
        directory = re.search(r'"([^"]+)"', langs)
        model = Path(directory.group(1), "eng.traineddata") if directory else None
        return version, hashlib.sha256(model.read_bytes()).hexdigest() if model and model.is_file() else None
    except (OSError, subprocess.SubprocessError, IndexError):
        return None, None


def _ocr(image: np.ndarray[Any, Any], psm: int, alphabet: str) -> list[dict[str, str]]:
    if os.getenv("GRAPHVOICE_DESKTOP") == "1":
        from .embedded_ocr import recognize

        return recognize(Image.fromarray(image), psm, alphabet)
    if not shutil.which("tesseract"):
        raise QualityError("OCR_UNAVAILABLE")
    try:
        checked = subprocess.run(
            [
                "tesseract",
                "stdin",
                "stdout",
                "-l",
                "eng",
                "--psm",
                str(psm),
                "-c",
                f"tessedit_char_whitelist={alphabet}",
                "tsv",
            ],
            input=png(Image.fromarray(image)),
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise QualityError("OCR_UNAVAILABLE") from error
    return list(csv.DictReader(io.StringIO(checked.stdout.decode(errors="replace")), delimiter="\t"))


def _tick_marks(gray: np.ndarray[Any, Any], box: Box, axis: str) -> list[float]:
    if axis == "x":
        start = max(0, box.left - 4)
        outside = gray[box.bottom + 2 : box.bottom + 8, start : box.right + 5]
        inside = gray[box.bottom - 7 : box.bottom - 1, start : box.right + 5]
        outward = (outside[0] < 156).astype(np.int32) * 2
        inward = (inside[-1] < 156).astype(np.int32) * 2
    else:
        start = max(0, box.top - 4)
        outside = gray[start : box.bottom + 5, max(0, box.left - 7) : box.left - 1]
        inside = gray[start : box.bottom + 5, box.left + 2 : box.left + 8]
        outward = (outside[:, -1] < 156).astype(np.int32) * 2
        inward = (inside[:, 0] < 156).astype(np.int32) * 2
    # Prefer a complete external tick set. Interior frame corners are not
    # additional ticks when the numbered scale stops short of those corners.
    external = [(a, b) for a, b in _runs(outward >= 2) if 1 <= b - a <= 7]
    projection = outward if len(external) >= 3 else np.maximum(outward, inward)
    return [start + (a + b - 1) / 2 for a, b in _runs(projection >= 2) if 1 <= b - a <= 7]


def _restore_tick_strokes(
    gray: np.ndarray[Any, Any], chroma: np.ndarray[Any, Any], cross: CrossAxes,
) -> None:
    # Repair the axis mask only. A tick may pass behind a colored line.
    # Require actual dark ink at both ends and color in every missing pixel.
    for aligned, colors, p, origin in (
        (gray, chroma, cross.y, cross.x), (gray.T, chroma.T, cross.x, cross.y)
    ):
        strip = aligned[p - 5 : p + 6]
        colored = colors[p - 5 : p + 6] >= 35
        ink = strip < 156
        supported = (ink[2:9] | colored[2:9]).all(axis=0)
        supported[origin - 8 : origin + 9] = False
        for end in (slice(2, None, -1), slice(8, None)):
            through_color = np.logical_and.accumulate((ink | colored)[end], axis=0)
            supported &= (through_color & ink[end]).any(axis=0)
        # Don't merge adjacent ticks or move an existing mark.
        existing = ink[2:9].all(axis=0)
        nearby = np.convolve(existing, np.ones(3, dtype=int), mode="same") > 0
        core = strip[2:9]
        core[colored[2:9] & supported & ~nearby] = 0


def _measure_ticks(
    gray: np.ndarray[Any, Any],
    chroma: np.ndarray[Any, Any],
    box: Box,
    cross: CrossAxes,
) -> CrossAxes:
    # Long textbook ticks need a wider label crop. Only switch layouts when
    # both axes have at least three long, two-sided strokes. Measure ink,
    # never infer missing tick positions or values from spacing.
    lengths = []
    for axis, aligned, colors, p, origin in (
        ("x", gray, chroma, cross.y, cross.x),
        ("y", gray.T, chroma.T, cross.x, cross.y),
    ):
        strip = aligned[p - 12 : p + 13]
        ink = strip < 156
        center = ink[6:19] | (colors[p - 6 : p + 7] >= 35)
        marks = center.all(axis=0) & ink[:7].any(axis=0) & ink[-7:].any(axis=0)
        marks[origin - 8 : origin + 9] = False
        strokes = [(a, b) for a, b in _runs(marks) if b - a <= 7]
        if len(strokes) < 3:
            return cross
        lo, hi = (box.left, box.right) if axis == "x" else (box.top, box.bottom)
        if len(strokes) < 0.7 * len(_cross_marks(gray, box, cross, axis)):
            return cross
        for a, b in strokes:
            if lo <= a < b <= hi:
                rows = np.flatnonzero(ink[:, a:b].any(axis=1))
                lengths.append(min(12 - int(rows[0]), int(rows[-1]) - 12))
    if not lengths or np.median(lengths) < 7:
        return cross
    return CrossAxes(cross.x, cross.y, round(float(np.median(lengths))))


def _restore_large_ticks(
    gray: np.ndarray[Any, Any],
    chroma: np.ndarray[Any, Any],
    cross: CrossAxes,
) -> None:
    for aligned, colors, p, origin in (
        (gray, chroma, cross.y, cross.x),
        (gray.T, chroma.T, cross.x, cross.y),
    ):
        strip = aligned[p - 8 : p + 9]
        ink = strip < 156
        colored = colors[p - 8 : p + 9] >= 35
        supported = (ink | colored)[2:-2].all(axis=0) & ink[:3].any(axis=0) & ink[-3:].any(axis=0)
        supported[origin - 8 : origin + 9] = False
        strip[colored & supported] = 0


def _cross_marks(gray: np.ndarray[Any, Any], box: Box, cross: CrossAxes, axis: str) -> list[float]:
    if cross.grid_x:
        return list(cross.grid_x if axis == "x" else cross.grid_y)
    # Detect a narrow, dark stroke crossing the axis from both sides. The
    # perpendicular spine creates a run too, but cannot count as a tick mark.
    start, end, coordinate, origin = (
        (box.left, box.right, cross.y, cross.x) if axis == "x" else (box.top, box.bottom, cross.x, cross.y)
    )
    aligned = gray if axis == "x" else gray.T
    ink = aligned[coordinate - 3 : coordinate + 4, start : end + 1] < 156
    return [
        start + (a + b - 1) / 2
        for a, b in _runs(ink.all(axis=0))
        if 1 <= b - a <= 7
        and abs(start + (a + b - 1) / 2 - origin) > 8
        # Short diagonals at the tip of an arrow are not ticks.
        and not (
            cross.tick_radius
            and min(a, end - start + 1 - b) < cross.tick_radius
            and not (aligned[coordinate - 6 : coordinate + 7, start + a : start + b] < 156).all(axis=0).any()
        )
    ]


def _cross_box(gray: np.ndarray[Any, Any], extent: Box, cross: CrossAxes) -> Box:
    bounds = []
    for axis, lo, hi in (("x", extent.left, extent.right), ("y", extent.top, extent.bottom)):
        marks = _cross_marks(gray, extent, cross, axis)
        if len(marks) < 3 or len(marks) > 64:
            raise QualityError("UNSUPPORTED_GRAPH")
        # An axis endpoint can end on or between ticks. A distant endpoint
        # leaves the scale and extent of the data region ambiguous.
        pitch = float(np.median(np.diff(marks)))
        if pitch < 16 or max(marks[0] - lo, hi - marks[-1]) > pitch + 4:
            raise QualityError("UNSUPPORTED_GRAPH")
        bounds.append((round(marks[0]) if marks[0] - lo <= 4 else lo,
                       round(marks[-1]) if hi - marks[-1] <= 4 else hi))
    (left, right), (top, bottom) = bounds
    return Box(left=left, top=top, right=right, bottom=bottom)


def _parse_number(raw: str) -> float | None:
    text = raw.strip().replace("−", "-").replace("–", "-")
    if not re.fullmatch(r"-?(?:\d{1,9}(?:\.\d{1,7})?|\.\d{1,7})", text):
        return None
    value = float(text)
    return value if abs(value) <= 1e9 else None


def _minus_end(label: np.ndarray[Any, Any]) -> int:
    # At small sizes the minus and a digit's crossbar can touch. Find a
    # short horizontal prefix before the first tall stroke, including faint
    # antialiased edges. A decimal point is too low to be a minus.
    height, width = label.shape
    ink = label < 174
    if height >= 24:
        groups = _runs(ink.any(axis=0))
        if len(groups) >= 2:
            stop = groups[0][1]
            rows = np.flatnonzero(ink[:, :stop].any(axis=1))
            if stop >= max(6, 2 * len(rows)) and len(rows) <= height * 0.26 and 0.12 < rows.mean() / height < 0.7:
                return groups[1][0]
    end = 0
    for stop in range(1, min(width - 2, height + 1)):
        rows = np.flatnonzero(ink[:, :stop].any(axis=1))
        if rows[-1] - rows[0] + 1 > max(3, height * 0.20):
            break
        if not ink[:, stop - 1].any():
            break
        end = stop
    if end < 3 or np.count_nonzero((label[:, :end] < 145).any(axis=0)) < 3:
        return 0
    rows = np.flatnonzero(ink[:, :end].any(axis=1))
    if end <= len(rows) or not 0.24 < float(rows.mean()) / height < 0.78:
        return 0
    return int(np.flatnonzero(ink[:, end:].any(axis=0))[0]) + end


def _read_digits(label: np.ndarray[Any, Any]) -> tuple[str, float] | None:
    height, width = label.shape
    narrow = width < height * 0.45

    def read(scale: int, psm: int) -> tuple[str, float] | None:
        enlarged = cv2.resize(label, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        if narrow:
            # Give the line OCR a word-sized image. All three copies must
            # agree and still contribute only one observed tick.
            gap = round(enlarged.shape[0] * 0.4)
            enlarged = np.tile(np.pad(enlarged, ((0, 0), (0, gap)), constant_values=255), 3)
        tile = cv2.copyMakeBorder(enlarged, 12, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
        words = [item for item in _ocr(tile, psm, "0123456789.-−") if item["text"].strip()]
        if not words:
            return None
        raw = "".join(item["text"] for item in words)
        if narrow:
            if not re.fullmatch(r"(\d)\1\1", raw):
                return None
            raw = raw[0]
        return raw, min(float(item["conf"]) for item in words)

    if narrow:
        result = read(3, 7) or read(4, 7)
        if result and height <= 14 and result[1] < 85:
            check = read(4, 7)
            if not check or check[0] != result[0]:
                return None
        return result
    # A small serif can widen a thin stem. Keep the ordinary reading
    # unless the repeated word and an independent scale both agree.
    if height <= 16 and width <= height * 0.52:
        narrow = True
        repeated = read(4, 7)
        narrow = False
        if repeated and repeated[1] >= 85:
            single = read(3, 7)
            if single and single[0] == repeated[0]:
                return single
    result = read(2, 7) or read(2, 6) or read(3, 7)
    if not result and height >= 24 and width < height:
        words = [w for w in _ocr(np.pad(label, 15, constant_values=255), 13, "0123456789.-") if w["text"]]
        if len(words) == 1 and float(words[0]["conf"]) >= 30 and words[0]["text"].isdigit():
            result = words[0]["text"], float(words[0]["conf"])
    if result and height <= 14 and result[1] < 85:
        for scale in (3, 4):
            alternative = read(scale, 7)
            if alternative and _parse_number(alternative[0]) != _parse_number(result[0]):
                return None
    return result


def _local_number(
    crop: np.ndarray[Any, Any],
    left: int,
    top: int,
) -> tuple[str, float, Box, float] | None:
    if crop.size and crop.shape[0] >= 30:
        # Only pale isolated specks. A dark dot or short sign must remain.
        _, components, stats, _ = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
        pale = stats[:, 4] <= 2
        pale[components[crop < 145]] = False
        crop = np.where(pale[components], 255, crop)
    rows, cols = np.where(crop < 174)
    if not len(rows):
        return None
    x1, x2, y1, y2 = int(cols.min()), int(cols.max()) + 1, int(rows.min()), int(rows.max()) + 1
    if y2 - y1 < 7 or x2 - x1 < 3:
        return None
    trimmed = crop[y1:y2, x1:x2]
    minus = _minus_end(trimmed)
    digits = trimmed[:, minus:]
    result = _read_digits(digits)
    if (
        (not result or _parse_number(result[0]) is None)
        and digits.shape[0] >= 24 and digits.shape[1] < digits.shape[0]
    ):
        # Check a single large, blurred glyph at two ink thresholds.
        # It still has one position and supplies only one observation.
        votes = [_read_digits(np.where(digits < t, 0, 255).astype(np.uint8)) for t in (130, 173)]
        first, second = votes
        if first and second and first[0] == second[0] and min(first[1], second[1]) >= 80:
            result = first
    if not result:
        return None
    raw, confidence = result
    if minus:
        raw = "-" + raw
    value = _parse_number(raw)
    if value is None:
        return None
    return (
        raw,
        value,
        Box(left=left + x1, right=left + x2, top=top + y1, bottom=top + y2),
        confidence,
    )


def _cross_label_crop(
    gray: np.ndarray[Any, Any], cross: CrossAxes, axis: str, p: int, band: int,
) -> tuple[np.ndarray[Any, Any], int, int]:
    if axis == "x":
        band = min(band, 42)
        x, y = max(0, p - band), cross.y + 5
        crop = gray[y : y + 31, x : p + band + 1]
    else:
        x, y = max(0, cross.x - 54), max(0, p - min(band, 13))
        crop = gray[y : p + min(band, 13) + 1, x : cross.x - 5]
    if crop.size == 0:
        return crop, x, y
    _, labels, stats, centers = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
    # Select the number row belonging to this tick. At an interior axis the
    # perpendicular axis's next numeral can be inside the same initial crop.
    digits = [i for i, (_, _, w, h, area) in enumerate(stats) if i and w >= 2 and h >= 7 and area >= 12]
    if not digits:
        return crop, x, y
    if axis == "x":
        anchor = min(digits, key=lambda i: (int(stats[i][1]) // 3, abs(centers[i][0] + x - p)))
    else:
        anchor = max(digits, key=lambda i: int(stats[i][0] + stats[i][2]))
    top, height = int(stats[anchor][1]), int(stats[anchor][3])
    bottom = top + height
    keep = [anchor]
    for i, (_, t, w, h, area) in enumerate(stats):
        if i and i != anchor and area >= 3 and w >= 2 and top - 3 <= t and t + h <= bottom + 3:
            keep.append(i)
    isolated = np.where(np.isin(labels, keep), crop, 255).astype(np.uint8)
    glyphs = _runs((isolated < 174).any(axis=0))
    if axis == "x" and p < cross.x and len(glyphs) >= 2:
        # The shared origin label can enter the right edge of this crop.
        # Separate it only at a wide gap after a centered tick label, and
        # only inside the region re-read below by _verify_origin_label.
        end, following = glyphs[-2][1], glyphs[-1][0]
        near_origin = cross.x - min(35, round((cross.x - p) * 0.75))
        if (
            following - end > height / 2
            and x + following >= near_origin
            and abs(x + (glyphs[0][0] + end - 1) / 2 - p) <= 3
        ):
            isolated = isolated[:, :end]
    if axis == "y":
        start = glyphs[-1][0]
        for a, b in reversed(glyphs[:-1]):
            if start - b > 8:
                break
            start = a
        isolated, x = isolated[:, start:], x + start
    return isolated, x, y


def _join_obscured_digit(
    crop: np.ndarray[Any, Any], chroma: np.ndarray[Any, Any]
) -> np.ndarray[Any, Any]:
    # Only rejoin the stem of a tall, narrow digit split into two large
    # components by a coloured stroke. Do not bridge decimals or minus signs.
    _, _, stats, _ = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
    if len(stats) != 3 or min(stats[1:, 3]) < 8:
        return crop
    rows, cols = np.where(crop < 174)
    if np.ptp(cols) > np.ptp(rows)*0.55:
        return crop
    restored = cv2.morphologyEx(crop, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8))
    gap = (restored < 145) & (crop >= 174)
    color = cv2.dilate((chroma >= 35).astype(np.uint8), np.ones((3, 3), np.uint8))
    if gap.sum() < 3 or not color[gap].all():
        return crop
    return np.where(gap, restored, crop)


def _covered_label(crop: np.ndarray[Any, Any], color: np.ndarray[Any, Any]) -> bool:
    # Test before OCR, without consulting the mapping or the expected number.
    # A stroke cutting off the top/bottom may barely enter the remaining ink.
    rows, cols = np.where(crop < 145)
    if len(rows) < 7:
        return False
    t, b = int(rows.min()), int(rows.max()) + 1
    l, r = int(cols.min()), int(cols.max()) + 1
    core = color[t:b, l:r] >= 55
    surround = color[max(t-2, 0):b+2, max(l-2, 0):r+2] >= 55
    return bool(
        core.mean() >= 0.20
        or (b - t <= 11 and core.any() and surround.mean() >= 0.095)
        or (b - t < 7 and surround.mean() >= 0.15)
    )


def _axis_ticks(
    gray: np.ndarray[Any, Any],
    box: Box,
    axis: str,
    evidence: list[Evidence],
    cross: CrossAxes | None = None,
    chroma: np.ndarray[Any, Any] | None = None,
) -> list[Tick]:
    marks = _cross_marks(gray, box, cross, axis) if cross else _tick_marks(gray, box, axis)
    if len(marks) > 64:
        raise QualityError("UNREADABLE_TICKS")
    lo, hi = (box.left, box.right) if axis == "x" else (box.top, box.bottom)
    marks = [p for p in marks if lo - 4 <= p <= hi + 4]
    if len(marks) < 2:
        raise QualityError("INSUFFICIENT_ANCHORS")
    marks = [max(lo, min(hi, p)) for p in marks]
    pitch = min(b - a for a, b in itertools.pairwise(marks))
    if pitch < 16:
        raise QualityError("UNREADABLE_TICKS")
    depth = max(26, min(34, round((box.bottom - box.top) * 0.065)))
    band = min(58, max(16, int(pitch * 0.46)))
    ticks = []
    for idx, pixel in enumerate(marks):
        p = round(pixel)
        if cross and cross.grid_x:
            if any(item.id == "shared-label" for item in evidence) and (
                (axis == "x" and 0 < cross.x - p <= 55) or (axis == "y" and 0 < p - cross.y <= 55)
            ):
                continue
            crop, x, y = _grid_label(gray, cross, axis, p)
        elif cross and cross.tick_radius:
            # The tick length scales with the printed type size. Keep the
            # full minus/decimal group but do not cross into the next label.
            radius = cross.tick_radius
            gap = radius + 3
            if axis == "x":
                x, y = max(0, p - band), cross.y + gap
                crop = gray[y:y + 5 * radius, x:p + band + 1]
            else:
                half = min(band, 2 * radius + 4)
                x, y = max(0, cross.x - 10 * radius), max(0, p - half)
                crop = gray[y:p + half + 1, x:cross.x - gap]
        elif cross:
            crop, x, y = _cross_label_crop(gray, cross, axis, p, band)
        elif axis == "x":
            x, y = max(0, p - band), box.bottom + 3
            crop = gray[y : y + depth + 5, x : p + band + 1].copy()
            # Strip only an axis-connected short tick. Inward-tick labels can
            # begin closer to the axis than the former fixed eight-pixel gap.
            _, _, parts, _ = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
            for part, (px, py, pw, ph, _) in enumerate(parts):
                if part and py == 0 and (
                    ph <= 6 or (ph <= 9 and pw <= 7 and abs(x + px + pw / 2 - p) <= 4)
                ):
                    crop[py : py + ph, px : px + pw] = 255
            # Axis titles may sit only a few pixels below the number row.
            # Keep the closest text row, including decimal/minus glyphs.
            row_groups = _runs((crop < 174).any(axis=1))
            if row_groups:
                end = row_groups[0][1]
                for begin, stop in row_groups[1:]:
                    if begin - end > 4:
                        break
                    end = stop
                crop = crop[:end]
        else:
            x, y = max(0, box.left - 105), max(0, p - min(band, 16))
            crop = gray[y : p + min(band, 16) + 1, x : box.left - 3]
            # Inward labels sit closer to the axis. Admit that space but
            # remove an outward tick's short terminal stroke, not a numeral.
            near_axis = max(0, box.left - 12 - x)
            for a, b in _runs((crop < 174).any(axis=0)):
                if a >= near_axis and np.count_nonzero((crop[:, a:b] < 174).any(axis=1)) <= 5:
                    crop[:, a:b] = 255
            # Y-axis titles sit further left than the right-aligned numbers.
            # Keep the rightmost group of glyphs, including its minus/decimal.
            glyphs = _runs((crop < 174).any(axis=0))
            if glyphs:
                start = glyphs[-1][0]
                for a, b in reversed(glyphs[:-1]):
                    if start - b > 10:
                        break
                    start = a
                crop = crop[:, start:]
                x += start
            rows = _runs((crop < 174).any(axis=1))
            if rows:
                a, b = min(rows, key=lambda run: abs((run[0] + run[1] - 1) / 2 - (p - y)))
                crop = crop[a:b]
                y += a
        if not cross and axis == "x" and p in (lo, hi) and len(marks) >= 3:
            # A frame corner can share part of its crop with the first
            # inward tick. Only skip a duplicate when *all* ink is inside
            # the next tick's crop and the full label is centered there.
            neighbor = round(marks[1] if p == lo else marks[-2])
            columns = np.flatnonzero((crop < 174).any(axis=0)) + x
            if len(columns) and np.max(np.abs(columns - neighbor)) < band:
                window = gray[y : y + len(crop), neighbor - band : neighbor + band + 1]
                full = np.flatnonzero((window < 174).any(axis=0))
                if (
                    len(full) and 0 < full[0] and full[-1] < 2 * band
                    and abs((full[0] + full[-1]) / 2 - band) <= 2
                ):
                    continue
        if (
            cross and not cross.tick_radius and not cross.grid_x and chroma is not None and crop.size
            and _covered_label(crop, chroma[y:y+crop.shape[0], x:x+crop.shape[1]])
        ):
            evidence.append(Evidence(
                id=f"{axis}-covered-{idx + 1}", kind="quality_check", source="cv",
                bbox_px=Box(left=x, top=y, right=x+crop.shape[1], bottom=y+crop.shape[0]),
                metadata={"reason": "color_overlap", "pixel": pixel, "excluded": True},
            ))
            continue
        if cross and cross.dark_grid and crop.size:
            # A filled point may overwrite a numeral. Exclude that whole
            # window from calibration, never infer the missing number.
            if _round_ink(crop).sum() >= 220:
                continue
            if chroma is not None:
                hue_patch = chroma[y:y+crop.shape[0], x:x+crop.shape[1]]
                yy, xx = np.where(crop < 145)
                if len(xx) > 10:
                    overlap = hue_patch[int(yy.min()):int(yy.max())+1, int(xx.min()):int(xx.max())+1] >= 60
                    # A long minus can dilute a stroke through the digit.
                    glyph = crop[yy.min():yy.max()+1, xx.min():xx.max()+1]
                    offset = _minus_end(glyph)
                    if overlap[:, offset:].mean() > 0.12:
                        continue
        if cross and cross.tick_radius and not cross.grid_x and chroma is not None and crop.size:
            color = chroma[y:y+crop.shape[0], x:x+crop.shape[1]]
            if axis == "y":
                # The top edge can include the bottom serif of a previously
                # read x label. Remove only the overlap with that evidence.
                crop = crop.copy()
                for item in evidence:
                    label = item.bbox_px
                    if item.kind == "ocr_tick" and item.metadata.get("axis") == "x" and label:
                        l, r = max(label.left - x, 0), min(label.right - x, crop.shape[1])
                        if l < r and label.top < y < label.bottom <= y + 4:
                            crop[:label.bottom-y, l:r] = 255
            crop = _join_obscured_digit(crop, color)
            yy, xx = np.where(crop < 145)
            if len(xx) >= 7:
                h = int(np.ptp(yy)) + 1
                left = max(0, int(xx.min()) - h)
                area = color[yy.min():yy.max()+1, left:xx.max()+1]
                if (area >= 50).mean() > 0.12:
                    evidence.append(Evidence(
                        id=f"{axis}-covered-{idx + 1}", kind="quality_check", source="cv",
                        bbox_px=Box(left=x, top=y, right=x+crop.shape[1], bottom=y+crop.shape[0]),
                        metadata={"reason": "color_overlap", "pixel": pixel, "excluded": True},
                    ))
                    continue
        token = _local_number(crop, x, y)
        if token is None:
            # Blank tick labels are allowed, but a nontrivial unrecognized glyph
            # must not be silently discarded from the independent checks.
            if np.count_nonzero(crop < 145) >= 7:
                raise QualityError("UNREADABLE_TICKS")
            continue
        raw, value, bbox, confidence = token
        eid = f"{axis}-tick-{idx + 1}"
        evidence.append(
            Evidence(
                id=eid,
                kind="ocr_tick",
                bbox_px=bbox,
                source="ocr",
                raw_text=raw,
                numeric_candidate=value,
                metadata={
                    "axis": axis,
                    "pixel": pixel,
                    "confidence": round(confidence, 1),
                    "engine": "tesseract",
                },
            )
        )
        ticks.append(Tick(pixel=pixel, value=value, evidence_id=eid))
    return ticks


def _cross_calibration(axis: Axis, position: int, config: ParserConfig) -> None:
    ticks = [*axis.anchors, *axis.independent_checks]
    if (
        len(ticks) < 3 or axis.mapping is None or axis.main_tick is None
        or min(t.value for t in ticks) >= 0 or max(t.value for t in ticks) <= 0
        or abs(axis.mapping.value(position)) > min(axis.main_tick * config.tick_residual, abs(axis.mapping.a) * 3)
    ):
        raise QualityError("ORIGIN_MISMATCH")


def _verify_origin_label(
    gray: np.ndarray[Any, Any], box: Box, cross: CrossAxes, evidence: list[Evidence],
) -> None:
    x_marks = _cross_marks(gray, box, cross, "x")
    y_marks = _cross_marks(gray, box, cross, "y")
    x_distance = min(abs(mark - cross.x) for mark in x_marks)
    y_distance = min(abs(mark - cross.y) for mark in y_marks)
    left = cross.x - min(35, round(x_distance * 0.75))
    right = cross.x + min(28, round(x_distance * 0.55))
    top = cross.y - max(4, min(13, round(y_distance * 0.40)))
    bottom = cross.y + min(34, round(y_distance * 0.85))
    if cross.dark_grid:
        left = cross.x - min(55,round(x_distance*0.71))
        # Stay clear of the next measured horizontal tick. Its two
        # halves would otherwise look like marks on either side of zero.
        bottom = cross.y + min(52, round(y_distance) - 5)
    elif cross.grid_x:
        # The zero is often flush against both spines. Exclude their dark
        # cores, without clipping a potentially conflicting numeral.
        left = cross.x - round(x_distance*0.59)
        bottom = cross.y + round(y_distance*0.64)
    elif cross.tick_radius:
        left = cross.x - min(round(x_distance * 0.65), 6 * cross.tick_radius)
        bottom = cross.y + min(round(y_distance * 0.75), 6 * cross.tick_radius)
    crop = gray[top:bottom, left:right].copy()
    # A missing label is valid. If the chart prints a shared origin label,
    # confirm it independently of the nonzero ticks used for the calibration.
    # Remove only the width of each observed spine. A wider band would also
    # erase narrow glyphs printed directly across the spine (such as a 1).
    x_band = slice(cross.x - 4, cross.x + 5)
    y_band = slice(cross.y - 4, cross.y + 5)
    vertical = (gray[box.top:box.bottom, x_band] < 174).mean(axis=0) > 0.55
    horizontal = (gray[y_band, box.left:box.right] < 174).mean(axis=1) > 0.55
    crop[:, np.flatnonzero(vertical) + cross.x - left - 4] = 255
    crop[np.flatnonzero(horizontal) + cross.y - top - 4, :] = 255
    for item in evidence:
        if item.kind == "ocr_tick" and item.bbox_px:
            label = item.bbox_px
            l, r = max(left, label.left), min(right, label.right)
            t, b = max(top, label.top), min(bottom, label.bottom)
            if l < r and t < b:
                crop[t - top : b - top, l - left : r - left] = 255
    if cross.grid_x:
        # Thin antialias fringes of both spines survive the projection.
        crop[:, cross.x-left-3:cross.x-left+4] = 255
        crop[cross.y-top-3:cross.y-top+4] = 255
    if cross.tick_radius and not cross.grid_x:
        # The fringe of a wide horizontal spine may be one pixel high.
        # Require it to be in the spine band and nearly all light gray.
        _, parts, stats, _ = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
        for i, (x, y, w, h, _) in enumerate(stats):
            on_axis = (h <= 2 and abs(y + top - cross.y) <= 4) or (w <= 2 and abs(x + left - cross.x) <= 4)
            if i and on_axis and (w * h <= 2 or np.median(crop[parts == i]) >= 145):
                crop[parts == i] = 255
    if np.count_nonzero(crop < 145) >= 7:
        # Isolated compression specks can enlarge the box around a zero.
        # Keep every component with two or more connected ink pixels.
        _, labels, stats, _ = cv2.connectedComponentsWithStats((crop < 174).astype(np.uint8))
        specks = stats[labels, cv2.CC_STAT_AREA] == 1
        if np.count_nonzero(specks) <= 2:
            crop[specks] = 255
        number = _local_number(crop, left, top)
        if number is None and cross.grid_x:
            rows, cols = np.where(crop < 174)
            glyph = crop[rows.min():rows.max()+1, cols.min():cols.max()+1]
            tile = np.pad(cv2.resize(glyph, None, fx=3, fy=3), 15, constant_values=255)
            tokens = [w for w in _ocr(tile, 13, "0123456789.-") if w["text"].strip()]
            if len(tokens) == 1 and tokens[0]["text"] == "0" and float(tokens[0]["conf"]) >= 60:
                return
        if number is None or number[1] != 0:
            raise QualityError("ORIGIN_MISMATCH")


def _hue_difference(hues: np.ndarray[Any, Any], hue: int) -> np.ndarray[Any, Any]:
    return np.abs((hues.astype(np.int16) - hue + 90) % 180 - 90)


def _fit(
    mask: np.ndarray[Any, Any],
    crop: np.ndarray[Any, Any],
    box: Box,
    hue: int,
    cfg: ParserConfig,
    *,
    allow_steep: bool = False,
    paired_edges: bool = False,
) -> Fitted:
    rows, cols = np.where(mask)
    keys, counts = np.unique(cols, return_counts=True)
    if len(keys) < cfg.minimum_columns:
        raise QualityError("LOW_SPAN")
    span = int(keys[-1] - keys[0])
    if span < cfg.minimum_line_span * crop.shape[1]:
        if not allow_steep or span < 0.15 * crop.shape[1] or np.ptp(rows) < max(2 * span, crop.shape[0] / 2):
            raise QualityError("LOW_SPAN")
        # Independently check the long dimension, then keep the original
        # column fit, its residuals and its y uncertainty for every answer.
        swapped = Box(left=box.top, top=box.left, right=box.bottom, bottom=box.right)
        _fit(mask.T, crop.transpose(1, 0, 2), swapped, hue, cfg)
    order = np.argsort(cols, kind="stable")
    offsets = np.r_[0, np.cumsum(counts[:-1])]
    centers = np.array(
        [np.median(rows[order[start : start + count]]) for start, count in zip(offsets, counts)]
    )
    thickness = float(np.quantile(counts, 0.5))
    complete = np.ones(len(keys), dtype=bool)
    if paired_edges:
        # A numeral or another line can leave only one side of a thick
        # stroke visible. Use the midpoints of contiguous full-width scans,
        # retaining ALL pixels below for the straightness check.
        ranges = np.maximum.reduceat(rows[order], offsets) - np.minimum.reduceat(rows[order], offsets) + 1
        complete = (counts == ranges) & (np.abs(counts - thickness) <= max(2, thickness * 0.20))
        if (
            complete.sum() < cfg.minimum_columns
            or complete.mean() < 0.65
            or any(chunk.mean() < 0.25 for chunk in np.array_split(complete, 8))
        ):
            raise QualityError("DISCONTINUOUS_SERIES")
    slope, intercept = np.polyfit(keys[complete], centers[complete], 1)
    err = np.abs(centers - slope * keys - intercept)
    median_error = float(np.median(err))
    tight = complete & (err <= max(1.5, median_error * 3.5))
    if np.count_nonzero(tight) >= 0.90 * len(keys):
        slope, intercept = np.polyfit(keys[tight], centers[tight], 1)
    normal = (1 + slope**2) ** 0.5
    err = np.abs(centers - slope * keys - intercept) / normal
    residual = float(np.quantile(err[complete], 0.90))
    pixel_residuals = np.abs(rows - slope * cols - intercept) / normal
    if (
        residual > cfg.line_residual_px
        or np.quantile(err[complete], 0.99) > 3.5
        or np.max(err[complete]) > 5.0
        or np.quantile(pixel_residuals, 0.94) > 5.5
        or any(float(np.median(group)) > cfg.line_residual_px for group in np.array_split(err, 8))
    ):
        raise QualityError("NONLINEAR_SERIES")
    if thickness / normal > 10:
        raise QualityError("NONLINEAR_SERIES")

    def point(p: float) -> Point:
        return Point(x=float(p + box.left + 1), y=float(slope * p + intercept + box.top + 1))

    rgb = np.median(crop[mask], axis=0).astype(np.uint8)
    color = "#" + "".join(f"{n:02x}" for n in rgb)
    endpoints = (point(keys[0]), point(keys[-1]))
    samples = [
        [float(keys[i] + box.left + 1), float(centers[i] + box.top + 1)]
        for i in np.linspace(0, len(keys) - 1, min(24, len(keys)), dtype=int)
    ]
    pixel_error = max(1.0, (thickness - 1) * 0.23, residual * normal)
    if paired_edges:
        # Delete each eighth in turn. Propagate the larger of the observed
        # y scatter and endpoint movement (never below one image pixel).
        pixel_error = max(1.0, residual * normal)
        ends = np.array([keys[0], keys[-1]])
        for section in np.array_split(np.arange(len(keys)), 8):
            keep = complete.copy()
            keep[section] = False
            m, k = np.polyfit(keys[keep], centers[keep], 1)
            shift = np.max(np.abs((m - slope) * ends + k - intercept))
            pixel_error = max(pixel_error, float(shift))
    return Fitted(mask, hue, endpoints, residual, len(keys), color, pixel_error, samples)


def _legend_frame(rgb: np.ndarray[Any, Any], box: Box, first: Fitted, second: Fitted) -> Box | None:
    if not first.legend or not second.legend or first.legend[0].lower() == second.legend[0].lower():
        return None
    labels = [first.legend[1].metadata, second.legend[1].metadata]
    if any(label["location"] != "inside" for label in labels):
        return None
    a, b = sorted((label["stroke_box"] for label in labels), key=lambda stroke: stroke[1])
    width = max(a[2] - a[0], b[2] - b[0])
    spacing = b[1] - a[1]
    if spacing < 8 or abs(b[0] - a[0]) > max(3, width * 0.15):
        return None
    left, top = max(box.left + 1, min(a[0], b[0]) - width), max(box.top + 1, a[1] - spacing)
    right, bottom = min(box.right, max(a[2], b[2]) + 2 * width), min(box.bottom, b[3] + spacing)
    crop = rgb[top:bottom, left:right]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    # Search for a closed neutral border around the independently read swatches.
    # A white patch, colored stroke or grid line by itself cannot explain a gap.
    neutral = ((gray >= 115) & (gray <= 215) & (crop.max(axis=2) - crop.min(axis=2) <= 32)).astype(np.uint8)
    horizontal = [(p + top, start + left, end + left) for p, start, end in _spines(neutral, width)]
    vertical = [(p + left, start + top, end + top) for p, start, end in _spines(neutral.T.copy(), spacing)]
    frames = []
    for y1, h1_start, h1_end in horizontal:
        for y2, h2_start, h2_end in horizontal:
            if not y1 < a[1] < b[3] < y2 or y2 - y1 > (box.bottom - box.top) * 0.25:
                continue
            for x1, v1_start, v1_end in vertical:
                if x1 >= min(a[0], b[0]) or max(abs(x1 - h1_start), abs(x1 - h2_start)) > 5:
                    continue
                for x2, v2_start, v2_end in vertical:
                    if x2 <= max(a[2], b[2]) or x2 - x1 > (box.right - box.left) * 0.25:
                        continue
                    if max(abs(x2 - h1_end), abs(x2 - h2_end),
                           abs(y1 - v1_start), abs(y1 - v2_start),
                           abs(y2 - v1_end), abs(y2 - v2_end)) <= 5:
                        frames.append(Box(left=x1, top=y1, right=x2, bottom=y2))
    return frames[0] if len(frames) == 1 else None


def _without_grid(good: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Remove isolated pinpoints only on a repeated two-dimensional lattice."""
    count, parts, stats, _ = cv2.connectedComponentsWithStats(good.astype(np.uint8))
    if count < 101:
        return good
    small = (stats[:, 2] <= 6) & (stats[:, 3] <= 6) & (stats[:, 4] <= 18)
    small[0] = False
    dots = small[parts]
    lattice = np.zeros_like(good)
    for aligned, keep in ((dots, lattice), (dots.T, lattice.T)):
        bands = [
            (a, b) for a, b in _runs(aligned.sum(axis=0) >= max(18, aligned.shape[0] * 0.04)) if b - a <= 6
        ]
        if len(bands) < 4:
            return good
        for a, b in bands:
            keep[:, max(0, a - 2) : b + 2] = True
    if np.count_nonzero(dots & lattice) < 0.85 * dots.sum():
        return good
    return good & ~(dots & (lattice | (stats[parts, 4] == 1)))


def _endpoint_letter(mask: np.ndarray[Any, Any], box: Box, hue: int) -> tuple[str, Evidence] | None:
    """An isolated letter beside a stroke may name it. Never use the hue as a name."""
    _, parts, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    long = np.maximum(stats[:, 2], stats[:, 3]) >= 64
    long[0] = False
    stroke = long[parts]
    cols = np.flatnonzero(stroke.any(axis=0))
    if not len(cols):
        return None
    matches = []
    for i, (x, y, w, h, area) in enumerate(stats):
        if not i or not (9 <= w <= 48 and 12 <= h <= 54 and 0.12 <= area / (w * h) <= 0.7):
            continue
        edge = cols[0] if x < cols[0] else cols[-1]
        gap = max(x - edge, edge - (x + w - 1))
        if not 2 <= gap <= 2 * h or abs(y + h / 2 - np.median(np.flatnonzero(stroke[:, edge]))) > 1.5 * h:
            continue
        ink = ((parts[y : y + h, x : x + w] != i) * 255).astype(np.uint8)
        tile = np.pad(cv2.resize(ink, None, fx=3, fy=3), 15, constant_values=255)
        words = _ocr(tile, 13, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
        words = [w for w in words if w["text"].strip()]
        if len(words) != 1 or float(words[0]["conf"]) < 80 or words[0]["text"] not in ("a", "A", "b", "B"):
            continue
        left, top = int(x + box.left + 1), int(y + box.top + 1)
        name = words[0]["text"]
        label = Evidence(
            id="legend-candidate",
            kind="legend",
            source="ocr",
            raw_text=name,
            bbox_px=Box(left=left, right=left + int(w), top=top, bottom=top + int(h)),
            metadata={"location": "endpoint", "hue": hue, "confidence": float(words[0]["conf"])},
        )
        matches.append((i, name.upper(), label))
    if len(matches) != 1:
        return None
    index, name, label = matches[0]
    mask[parts == index] = False
    return name, label


def _equation_stroke(mask: np.ndarray[Any, Any]) -> np.ndarray[Any, Any] | None:
    """Separate glyphs beside a shaft, without reading an equation or coordinate."""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    glyphs = [tuple(map(int, row)) for row in stats[1:] if 16 <= row[4] and max(row[2:4]) < 64]
    if not 1 <= len(glyphs) <= 32:
        return None
    long = np.maximum(stats[:, 2], stats[:, 3]) >= 64
    long[0] = False
    shaft = long[labels]
    if not shaft.any() or shaft.sum() <= 2 * (mask & ~shaft).sum():
        return None
    cols = np.flatnonzero(shaft.any(axis=0))
    glyphs = [
        (x, y, w, h, area) for x, y, w, h, area in glyphs
        if not (h >= 15 and w >= 8 and (x > cols[-1] or x + w < cols[0]))
    ]
    if not glyphs:
        return shaft
    if max(y+h for _, y, _, h, _ in glyphs) - min(t[1] for t in glyphs) > 64:
        return None
    bars = [(x, y, w, h) for x, y, w, h, _ in glyphs if w >= 4*h and w >= 12]
    equal = any(
        abs(x-u) <= 2 and abs(w-width) <= 3 and h < abs(y-v) <= w * 0.55
        for (x, y, w, h), (u, v, width, _) in itertools.combinations(bars, 2)
    )
    first, last = min(glyphs), max(glyphs)
    brackets = (
        len(glyphs) >= 5 and min(first[3], last[3]) >= 2 * max(first[2], last[2])
        and abs(first[1] - last[1]) <= 3 and abs(first[3] - last[3]) <= 3
        and any(h <= 15 and w < h for _, _, w, h, _ in glyphs)
    )
    if not equal and not brackets:
        return None
    # Require several full-height letters. Do not treat a stack of
    # dashed short strokes, or a separate line, as an equation.
    if sum(h >= 15 for _, _, _, h, _ in glyphs) < 3:
        return None
    return shaft


def _printed_marker(crop: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    dark = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) < 135
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
    return cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, disk)


def _arrow_core(mask: np.ndarray[Any, Any], crop: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Recognize two flared arrowheads before extracting the saturated shaft."""
    rows, cols = np.where(mask)
    pts = np.column_stack((cols, rows)).astype(np.float32)
    dx, dy, cx, cy = cv2.fitLine(pts, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    along = dx * (cols - cx) + dy * (rows - cy)
    across = dy * (cols - cx) - dx * (rows - cy)
    length = float(np.ptp(along))
    cap = min(80.0, length * 0.12)
    if cap < 30:
        return mask
    for distance in (along - along.min(), along.max() - along):
        ends = across[distance < cap]
        if not (ends.min() < -8 and ends.max() > 8 and np.max(np.abs(ends)) <= 22):
            return mask
        if np.quantile(np.abs(across[distance < 8]), 0.90) > 12:
            return mask
    # Never discard a bend in the shaft or a detached same-colour annotation.
    end = np.minimum(along - along.min(), along.max() - along) < cap
    shaft = np.abs(across[~end])
    outlier = (~end) & (np.abs(across) > 9)
    if not len(shaft) or outlier.sum() > 3 or np.quantile(shaft, 0.94) > 5.5:
        return mask
    chroma = np.ptp(crop[mask], axis=1)
    strong = chroma >= 0.65 * np.quantile(chroma[~end], 0.95)
    core = mask.copy()
    core[rows, cols] = strong & ~outlier & (~end | (np.abs(across) <= 5))
    return core


def _round_ink(value: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    return cv2.morphologyEx((value < 110).astype(np.uint8), cv2.MORPH_OPEN, disk)


def _intersection_marker(
    first: Fitted,
    second: Fitted,
    box: Box,
    extra: np.ndarray[Any, Any],
) -> Box | None:
    # Solve from the two strokes before looking at the dot. The dot never
    # supplies a coordinate, slope, or calibration anchor.
    p, q = first.endpoints
    r, s = second.endpoints
    m = (q.y - p.y) / (q.x - p.x)
    n = (s.y - r.y) / (s.x - r.x)
    if abs(m - n) < 1e-6:
        return None
    x = (r.y - p.y + m * p.x - n * r.x) / (m - n)
    y = p.y + m * (x - p.x)
    u, v = round(x) - box.left - 1, round(y) - box.top - 1
    if not (0 <= v < extra.shape[0] and 0 <= u < extra.shape[1] and extra[v, u]):
        return None
    _, parts, stats, centers = cv2.connectedComponentsWithStats(extra.astype(np.uint8))
    index = parts[v, u]
    a, b, w, h, area = map(int, stats[index])
    if (
        not 5 <= min(w, h) <= max(w, h) <= 28
        or abs(w - h) > 2
        or not 0.56 <= area / (w * h) <= 0.93
        or np.hypot(*(centers[index] - [x - box.left - 1, y - box.top - 1])) > 1.5
    ):
        return None
    radius = max(w, h) + 3
    for fit in (first, second):
        nearby = fit.mask[max(0, v - radius) : v + radius + 1]
        if not nearby[:, max(0, u - radius) : u].any() or not nearby[:, u + 1 : u + radius + 1].any():
            return None
    left, top = box.left + a + 1, box.top + b + 1
    return Box(left=left, top=top, right=left + w - 1, bottom=top + h - 1)


def _check_continuity(
    fit: Fitted,
    other: Fitted,
    box: Box,
    legend_frame: Box | None,
    marker: Box | None = None,
    printed: np.ndarray[Any, Any] | None = None,
    dots: tuple[Box, ...] = (),
) -> list[tuple[int, int]]:
    columns = fit.mask.any(axis=0)
    limits = np.flatnonzero(columns)
    first, last = fit.endpoints
    offset = box.left + 1
    origin = int(limits[0])
    start = origin + offset
    spans = []

    def y_at(x: float) -> float:
        return first.y + (last.y - first.y) * (x - first.x) / (last.x - first.x)

    def other_covers(col: int) -> bool:
        center = round(y_at(col + offset) - box.top - 1)
        return bool(other.mask[max(0, center - 4) : center + 5, col].any())

    for a, b in _runs(~columns[origin : limits[-1] + 1]):
        if b - a <= 2:
            continue
        if b - a <= 28 and all(other_covers(col) for col in range(a + origin, b + origin)):
            continue
        gap_left, gap_right = a + origin + offset, b - 1 + origin + offset
        # Raster edges lose a couple of mixed pixels around an opaque dot.
        if marker and all(
            any(
                marker.left <= x + i <= marker.right and marker.top - 1 <= y_at(x + i) <= marker.bottom + 1
                for i in range(-3, 4)
            )
            for x in (gap_left, gap_right)
        ):
            continue
        if (
            printed is not None
            and b - a <= 9
            and all(
                printed[max(0, round(y_at(x)) - 5) : round(y_at(x)) + 6, x].any()
                for x in range(gap_left, gap_right + 1)
            )
        ):
            spans.append((start, gap_left - 1))
            start = gap_right + 1
            continue
        if any(
            dot.left - 2 <= gap_left <= gap_right <= dot.right + 2
            # Use the perpendicular distance. Vertical residual alone
            # magnifies a one-pixel displacement on steep lines.
            and abs(y_at((dot.left + dot.right) / 2) - (dot.top + dot.bottom) / 2)
            <= 3 * np.hypot(1, (last.y - first.y) / (last.x - first.x))
            for dot in dots
        ):
            continue
        edge_pad = 3  # The fitted center and the rasterized border need not hit the same pixel.
        if (
            legend_frame is None
            or gap_left < legend_frame.left - edge_pad
            or gap_right > legend_frame.right + edge_pad
            or any(
                not legend_frame.top - edge_pad <= y_at(x) <= legend_frame.bottom + edge_pad
                for x in (gap_left, gap_right)
            )
        ):
            raise QualityError("DISCONTINUOUS_SERIES")
        # The fit still uses only observed pixels. Leave the covered columns
        # outside every visible interval, even if both sides are collinear.
        spans.append((start, gap_left - 1))
        start = gap_right + 1
    spans.append((start, int(limits[-1]) + offset))
    return spans


def _fit_lines(
    rgb: np.ndarray[Any, Any],
    box: Box,
    cfg: ParserConfig,
    *,
    large_ticks: bool = False,
    grid: bool = False,
    tick_boxes: tuple[Box, ...] = (),
) -> list[Fitted]:
    crop = rgb[box.top + 1 : box.bottom, box.left + 1 : box.right]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    hues = hsv[:, :, 0]
    good = _colored_pixels(hsv, cfg)
    if large_ticks:
        good = _without_grid(good)
    remaining = good.copy()
    candidates = []
    minimum = max(70, int(crop.shape[1] * 0.17))
    for _ in range(5):
        hist = np.bincount(hues[remaining].astype(np.int64), minlength=180)
        bins = np.sum([np.roll(hist, shift) for shift in range(-5, 6)], axis=0)
        peak = int(np.argmax(bins))
        if bins[peak] < minimum:
            break
        local_hist = hist.copy()
        local_hist[_hue_difference(np.arange(180), peak) > 5] = 0
        hue = int(np.argmax(local_hist))
        separation = _hue_difference(hues, hue)
        take = remaining & (separation <= 11)
        remaining &= separation > 13
        columns = take.any(axis=0)
        rows = take.any(axis=1)
        # Minor JPEG or UI marks may be small in both directions. Long
        # vertical strokes are still evidence of an unsupported series.
        if columns.sum() < cfg.minimum_columns and rows.sum() < minimum:
            continue
        candidates.append((hue, take))
    if len(candidates) != 2:
        raise QualityError("SERIES_AMBIGUOUS")
    candidates.sort(key=lambda candidate: (candidate[0] + 8) % 180)
    pair_distance = int(_hue_difference(np.array([candidates[0][0]]), candidates[1][0])[0])
    if pair_distance < cfg.hue_separation:
        raise QualityError("SERIES_AMBIGUOUS")
    cleaned = []
    printed_dots = None
    for hue, mask in candidates:
        # An internal legend is removable only after independent color-stroke
        # geometry plus adjacent OCR confirms a safe short label.
        try:
            legend = _legend(rgb, box, hue, "legend-candidate", cfg)
        except QualityError:
            legend = None
        paired_edges = False
        if legend:
            stroke = legend[1].metadata["stroke_box"]
            x1, x2 = max(0, stroke[0] - box.left - 2), min(mask.shape[1], stroke[2] - box.left + 1)
            y1, y2 = max(0, stroke[1] - box.top - 2), min(mask.shape[0], stroke[3] - box.top + 1)
            if x1 < x2 and y1 < y2:
                mask = mask.copy()
                mask[y1:y2, x1:x2] = False
        elif grid:
            # JPEG halos at a dot can touch the shaft. Keep pixels with
            # strong hue support, including the full width of the shaft.
            mask = good & (_hue_difference(hues, hue) <= 8)
            _, parts, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
            dust = stats[parts, 4] <= 24
            if dust.sum() < mask.sum() * 0.01:
                mask[dust] = False
            core = _arrow_core(mask, crop)
            paired_edges = core is not mask
            mask = core
        elif large_ticks:
            if mask.sum() > 1000:
                _, parts, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
                # Compression and resampling can leave single pixels or
                # pairs. Never remove a connected stroke or a field of dots.
                dust = stats[parts, 4] <= 2
                if dust.sum() <= mask.sum() * 0.005:
                    mask[dust] = False
            stroke = _equation_stroke(mask)
            if stroke is not None:
                dots_mask = _printed_marker(crop)
                # Only cut out interior round marks. Preserve both flares.
                cols = np.flatnonzero(stroke.any(axis=0))
                _, ids, stats, _ = cv2.connectedComponentsWithStats(dots_mask)
                for i, (x, _, w, h, _) in enumerate(stats):
                    if (
                        i and abs(w - h) <= 2 and max(w, h) <= 28
                        and cols[0] + 60 < x < cols[-1] - 60
                    ):
                        dot_region = cv2.dilate((ids == i).astype(np.uint8), np.ones((3, 3), np.uint8))
                        stroke[dot_region > 0] = False
                # Revalidate the full shaft after the text is isolated.
                # A gap at the dot must still pass _intersection_marker.
                core = _arrow_core(stroke, crop)
                if core is not stroke:
                    mask = core
                    paired_edges = True
                    printed_dots = dots_mask
            legend = _endpoint_letter(mask, box, hue)
        fit = _fit(mask, crop, box, hue, cfg, allow_steep=large_ticks, paired_edges=paired_edges)
        fit.legend = legend
        cleaned.append(fit)
    first, second = cleaned
    legend_frame = _legend_frame(rgb, box, first, second)
    marker = None
    dots: list[Box] = []
    if large_ticks:
        extra = good & (_hue_difference(hues, first.hue) > 11) & (_hue_difference(hues, second.hue) > 11)
        marker = _intersection_marker(first, second, box, extra)
        if marker is None:
            # JPEG chroma halos can connect a few edge pixels to a dot.
            vivid = extra & (hsv[:, :, 1] >= 150)
            if vivid.any():
                peak_hue = int(np.argmax(np.bincount(hues[vivid].astype(np.int64))))
                isolated = vivid & (_hue_difference(hues, peak_hue) <= 7)
                marker = _intersection_marker(first, second, box, isolated)
        if marker is None and printed_dots is not None:
            marker = _intersection_marker(first, second, box, printed_dots)
        if marker is None and grid:
            black = _round_ink(hsv[:, :, 2])
            marker = _intersection_marker(first, second, box, black)
            # A printed black data point can be on just one line (e.g.
            # parallel lines). Its center must lie on that fitted stroke.
            for x, y, w, h, area in cv2.connectedComponentsWithStats(black)[2][1:]:
                if 15 <= min(w, h) <= max(w, h) <= 28 and abs(w - h) <= 2 and 0.68 <= area / (w * h) <= 0.89:
                    left, top = int(x) + box.left + 1, int(y) + box.top + 1
                    dots.append(Box(left=left, top=top, right=left + int(w) - 1, bottom=top + int(h) - 1))
        endpoints = [
            line.legend
            for line in cleaned
            if line.legend and line.legend[1].metadata["location"] == "endpoint"
        ]
        if endpoints and {name for name, _ in endpoints} != {"A", "B"}:
            raise QualityError("SERIES_AMBIGUOUS")
    printed = None
    if grid:
        printed = np.zeros(rgb.shape[:2], dtype=bool)
        for label in tick_boxes:
            region = np.s_[label.top : label.bottom, label.left : label.right]
            printed[region] = rgb[region].max(axis=2) < 120
    first.visible_spans = _check_continuity(first, second, box, legend_frame, marker, printed, tuple(dots))
    second.visible_spans = _check_continuity(second, first, box, legend_frame, marker, printed, tuple(dots))
    return [first, second]


def _colored_pixels(hsv: np.ndarray[Any, Any], cfg: ParserConfig) -> np.ndarray[Any, Any]:
    saturated = (hsv[:, :, 1] >= cfg.saturation) & (hsv[:, :, 2] >= cfg.saturated_value)
    muted = (
        (hsv[:, :, 1] >= cfg.muted_saturation)
        & (hsv[:, :, 2] >= cfg.muted_value)
        & (hsv[:, :, 2] <= cfg.muted_max_value)
    )
    return saturated | muted


def _legend(
    rgb: np.ndarray[Any, Any],
    box: Box,
    hue: int,
    evidence_id: str,
    cfg: ParserConfig = DEFAULT_CONFIG,
) -> tuple[str, Evidence] | None:
    # A label never derives from hue rank. Match a short, isolated horizontal
    # color stroke to this series, then require adjacent black text. Long main
    # lines and any stroke touching them remain in the fit and cannot be hidden.
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    selected = ((_hue_difference(hsv[:, :, 0], hue) <= 9) & _colored_pixels(hsv, cfg)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(selected)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    matches = []
    for i, (x, y, width, height, area) in enumerate(stats):
        if not i or not (10 <= width <= 100 and 1 <= height <= 12 and area >= 12):
            continue
        if area / (width * height) < 0.55:
            continue
        left, top = int(x + width + 1), max(0, int(y - 15))
        right, bottom = min(rgb.shape[1], left + 54), min(rgb.shape[0], int(y + height + 15))
        if right - left <= 4:
            continue
        patch = gray[top:bottom, left:right].copy()
        # Other series or a frame intersecting the label area make it ambiguous.
        patch[hsv[top:bottom, left:right, 1] >= 40] = 255
        # A light gray legend border is not part of its black text.
        patch[patch >= 145] = 255
        ink_y, _ = np.where(patch < 174)
        if len(ink_y) < 8:
            continue
        # Only one compact adjacent text group; exclude the next unrelated word.
        glyphs = _runs((patch < 174).any(axis=0))
        first = glyphs[0][0]
        end = glyphs[0][1]
        for start, stop in glyphs[1:]:
            if start - end > 9:
                break
            end = stop
        if first > 16 or end - first > 46:
            continue
        patch = patch[:, first:end]
        rows = np.flatnonzero((patch < 174).any(axis=1))
        if not len(rows) or not (7 <= rows[-1] - rows[0] + 1 <= 30):
            continue
        if abs(float((rows[0] + rows[-1]) / 2 + top) - (y + height / 2)) > 10:
            continue
        patch = patch[rows[0] : rows[-1] + 1]
        tile = cv2.copyMakeBorder(
            cv2.resize(patch, None, fx=3, fy=3), 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255
        )
        words = [
            r
            for r in _ocr(tile, 7, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
            if r["text"].strip()
        ]
        if len(words) != 1:
            continue
        name = words[0]["text"]
        if not re.fullmatch(r"(?:[ABfghpqFGHPQ]|[LlYy][1-9])", name):
            continue
        if float(words[0]["conf"]) < 55:
            continue
        inside = box.left < x and x + width < box.right and box.top < y and y + height < box.bottom
        matches.append(
            (
                name,
                Evidence(
                    id=evidence_id,
                    kind="legend",
                    source="ocr",
                    raw_text=name,
                    bbox_px=Box(left=int(x), right=right, top=top, bottom=bottom),
                    metadata={
                        "location": "inside" if inside else "outside",
                        "hue": hue,
                        "stroke_box": [int(x), int(y), int(x + width), int(y + height)],
                        "confidence": float(words[0]["conf"]),
                    },
                ),
            )
        )
    return matches[0] if len(matches) == 1 else None


def parse(
    image: Image.Image,
    title: str,
    session: UUID,
    config: ParserConfig = DEFAULT_CONFIG,
) -> Parsed:
    original = png(image)
    rgb = np.asarray(image)
    evidence: list[Evidence] = []
    box = None
    xaxis, yaxis = Axis(), Axis()
    residual_limits: dict[str, float] = {}
    series: list[Series] = []
    failures = []
    artifacts = {"image": original}
    cross = None
    try:
        box, frame_type, cross = _locate_frame(rgb, config)
        metadata: dict[str, Any] = {"frame_type": frame_type}
        if cross and cross.grid_x:
            metadata["grid"] = {"x": cross.grid_x, "y": cross.grid_y}
        if cross:
            metadata["crossing_px"] = [cross.x, cross.y]
        evidence.append(Evidence(id="plot", kind="plot_box", bbox_px=box, source="cv", metadata=metadata))
    except QualityError as error:
        failures.append(str(error))
    if box:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        # Colored series touching an axis are not tick protrusions. This is
        # especially important when examining the inward side of an axis.
        gray = gray.copy()
        chroma = rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16)
        gray[chroma >= 35] = 255
        if cross and cross.grid_x:
            if cross.dark_grid and max(np.median(np.diff(cross.grid_x)), np.median(np.diff(cross.grid_y))) <= 55:
                _dense_ink(gray, cross, evidence)
            else:
                gray[gray >= (123 if cross.dark_grid else 115)] = 255
            # JPEG ringing can leave tiny, dark, nearly neutral fragments
            # right on a chromatic boundary. Never remove a full glyph.
            fringe = cv2.dilate((chroma >= 35).astype(np.uint8), np.ones((5,5), np.uint8))
            _, parts, stats, _ = cv2.connectedComponentsWithStats((gray < 115).astype(np.uint8))
            gray[(stats[parts,4] <= 12) & (fringe != 0)] = 255
        elif cross and cross.tick_radius:
            fringe = cv2.dilate((chroma >= 35).astype(np.uint8), np.ones((5, 5), np.uint8))
            _, parts, stats, _ = cv2.connectedComponentsWithStats((gray < 174).astype(np.uint8))
            gray[(stats[parts, 4] <= 8) & (fringe != 0)] = 255
            _restore_large_ticks(gray, chroma, cross)
        elif cross:
            _restore_tick_strokes(gray, chroma, cross)
        try:
            candidate = calibrate(
                _axis_ticks(gray, box, "x", evidence, cross, chroma),
                (box.left, box.right), "x", config, residual_limits=residual_limits,
            )
            if cross:
                _cross_calibration(candidate, cross.x, config)
            xaxis = candidate
        except QualityError as error:
            failures.append(f"X_{error}")
        try:
            candidate = calibrate(
                _axis_ticks(gray, box, "y", evidence, cross, chroma),
                (box.top, box.bottom), "y", config, residual_limits=residual_limits,
            )
            if cross:
                _cross_calibration(candidate, cross.y, config)
            yaxis = candidate
        except QualityError as error:
            failures.append(f"Y_{error}")
        if cross and not failures:
            try:
                _verify_origin_label(gray, box, cross, evidence)
            except QualityError as error:
                failures.append(str(error))
        try:
            fitted = _fit_lines(
                rgb, box, config, large_ticks=bool(cross and cross.tick_radius), grid=bool(cross and cross.grid_x),
                tick_boxes=tuple(e.bbox_px for e in evidence if e.kind=="ocr_tick" and e.bbox_px),
            )
            if xaxis.mapping and yaxis.mapping and (not cross or not failures):
                labels = [fit.legend for fit in fitted]
                if all(labels) and labels[0] and labels[1] and labels[0][0].lower() == labels[1][0].lower():
                    labels = [None, None]
                if labels[0] and labels[1]:
                    names = [label[0].lower() for label in labels if label]
                    if set(names) in ({"a", "b"}, {"l1", "l2"}):
                        # Explicit A/B or L1/L2 legends define the public
                        # series identity; hue rank only supplies unnamed IDs.
                        order = sorted(range(2), key=lambda index: names[index])
                        fitted = [fitted[index] for index in order]
                        labels = [labels[index] for index in order]
                for i, fit in enumerate(fitted):
                    p, q = fit.endpoints
                    result = estimate_from_pixels((p.x, p.y), (q.x, q.y), xaxis.mapping, yaxis.mapping)
                    eid = f"mask-{i + 1}"
                    mask = np.zeros((image.height, image.width), dtype=np.uint8)
                    mask[box.top + 1 : box.bottom, box.left + 1 : box.right] = fit.mask * 255
                    artifacts[eid] = png(Image.fromarray(mask))
                    evidence.extend(
                        [
                            Evidence(id=eid, kind="mask", bbox_px=box, source="cv", artifact_id=eid),
                            Evidence(
                                id=f"samples-{i + 1}",
                                kind="sample_points",
                                source="cv",
                                metadata={"pixels": fit.samples},
                            ),
                            Evidence(
                                id=f"fit-{i + 1}",
                                kind="fit",
                                source="cv",
                                metadata={"p90_px": fit.residual, "columns": fit.count},
                            ),
                        ]
                    )
                    label = labels[i]
                    if label:
                        evidence.append(label[1].model_copy(update={"id": f"legend-{i + 1}"}))
                    series.append(
                        Series(
                            id=IDS[i],
                            display_name=label[0] if label else NAMES[i],
                            name_status="confirmed" if label else "temporary",
                            color_hex=fit.color,
                            estimate=result,
                            visible_x_intervals=[
                                (xaxis.mapping.value(lo), xaxis.mapping.value(hi))
                                for lo, hi in fit.visible_spans
                            ],
                            pixel_endpoints=fit.endpoints,
                            fit_residual_px=fit.residual,
                            error_px=fit.error,
                            point_count=fit.count,
                            evidence_ids=[eid, f"samples-{i + 1}", f"fit-{i + 1}"],
                        )
                    )
        except QualityError as error:
            failures.append(str(error))
    version, model_hash = ocr_version()
    quality = Quality(
        config_version="p0-v2",
        status=("ready" if not failures else "needs_review" if box else "rejected"),
        reason_codes=failures,
        axis_checks={"x": len(xaxis.independent_checks), "y": len(yaxis.independent_checks)},
        separation_checks={"series_count": len(series)},
        fit_checks={item.id: item.fit_residual_px for item in series},
        threshold_results={
            "independent_tick_check": config.verify_third,
            "tick_residual_limits": residual_limits,
            "sensitivity": config.verify_sensitivity,
        },
    )
    scene = Scene(
        parser_version="2.6.1",
        session_id=session,
        image_sha256=hashlib.sha256(original).hexdigest(),
        title=title,
        image_size=Size(width=image.width, height=image.height),
        plot_box_px=box,
        axes=Axes(x=xaxis, y=yaxis),
        series=series,
        evidence=evidence,
        quality=quality,
        supported_queries=QUERIES if quality.status == "ready" else [],
        versions=Versions(config_hash=config.fingerprint, ocr_version=version, ocr_model_sha256=model_hash),
    )
    return Parsed(scene, artifacts)


def enrich_candidates(parsed: Parsed, candidates: dict[str, Any], model_id: str) -> Parsed:
    """Record VLM candidates alongside local evidence. They cannot enable answering."""
    source = parsed.scene
    independent = {
        axis: [
            item for item in source.evidence if item.kind == "ocr_tick" and item.metadata.get("axis") == axis
        ]
        for axis in ("x", "y")
    }
    evidence = list(source.evidence)
    for axis in ("x", "y"):
        for index, suggestion in enumerate(candidates.get(f"{axis}_ticks", [])):
            value, pos = suggestion.get("value"), suggestion.get("pixel")
            if value is None or not isinstance(pos, (float, int)):
                continue
            local = next(
                (
                    item
                    for item in independent[axis]
                    if item.numeric_candidate == value and abs(item.metadata["pixel"] - pos) <= 8
                ),
                None,
            )
            evidence.append(
                Evidence(
                    id=f"vision-{axis}-{index + 1}",
                    kind="ocr_tick",
                    source="vlm_candidate",
                    raw_text=suggestion.get("raw_text"),
                    numeric_candidate=value,
                    metadata={"axis": axis, "pixel": pos, "agrees_with": local.id if local else None},
                )
            )
    if box := candidates.get("plot_box_px"):
        remote = Box.model_validate(box)
        local_box = source.plot_box_px
        agrees = bool(
            local_box
            and max(
                abs(getattr(remote, edge) - getattr(local_box, edge))
                for edge in ("left", "right", "top", "bottom")
            )
            <= 8
        )
        evidence.append(
            Evidence(
                id="vision-box",
                kind="plot_box",
                source="vlm_candidate",
                bbox_px=remote,
                metadata={"agrees_with": "plot" if agrees else None},
            )
        )
    updated = source.model_copy(
        update={
            "evidence": evidence,
            "versions": source.versions.model_copy(
                update={"model_id": model_id, "prompt_version": "candidates-v1"}
            ),
        }
    )
    return Parsed(updated, parsed.artifacts)

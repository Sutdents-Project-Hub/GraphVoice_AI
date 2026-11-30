import csv
import hashlib
import io
import itertools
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


def _bridge_cross_gaps(mask: np.ndarray[Any, Any], chromatic: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    # A colored stroke can cover a short piece of a spine. Join only gaps
    # backed by color, and only for axis detection, never for the data lines.
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 15), np.uint8))
    return mask | (closed & chromatic)


def _cross_frames(
    gray: np.ndarray[Any, Any], chroma: np.ndarray[Any, Any], minimum: int,
) -> list[tuple[Box, CrossAxes]]:
    dark = ((gray < 133) & (chroma < 35)).astype(np.uint8)
    chromatic = (chroma >= 35).astype(np.uint8)
    horizontal_ink = _bridge_cross_gaps(dark, chromatic)
    vertical_ink = _bridge_cross_gaps(dark.T.copy(), chromatic.T.copy())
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
        box = _cross_box(np.where(chroma < 35, gray, 255), extent, cross)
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


def _cross_marks(gray: np.ndarray[Any, Any], box: Box, cross: CrossAxes, axis: str) -> list[float]:
    # Detect a narrow, dark stroke crossing the axis from both sides. The
    # perpendicular spine creates a run too, but cannot count as a tick mark.
    start, end, coordinate, origin = (
        (box.left, box.right, cross.y, cross.x) if axis == "x"
        else (box.top, box.bottom, cross.x, cross.y)
    )
    aligned = gray if axis == "x" else gray.T
    ink = aligned[coordinate - 3 : coordinate + 4, start : end + 1] < 156
    return [
        start + (a + b - 1) / 2
        for a, b in _runs(ink.all(axis=0))
        if 1 <= b - a <= 7 and abs(start + (a + b - 1) / 2 - origin) > 8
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


def _local_number(
    crop: np.ndarray[Any, Any],
    left: int,
    top: int,
) -> tuple[str, float, Box, float] | None:
    rows, cols = np.where(crop < 174)
    if not len(rows):
        return None
    x1, x2, y1, y2 = int(cols.min()), int(cols.max()) + 1, int(rows.min()), int(rows.max()) + 1
    if y2 - y1 < 7 or x2 - x1 < 3:
        return None
    trimmed = crop[y1:y2, x1:x2]
    normalized = cv2.copyMakeBorder(
        cv2.resize(trimmed, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC),
        12,
        14,
        14,
        14,
        cv2.BORDER_CONSTANT,
        value=255,
    )
    words = [item for item in _ocr(normalized, 7, "0123456789.-−") if item["text"].strip()]
    if not words:
        words = [item for item in _ocr(normalized, 6, "0123456789.-−") if item["text"].strip()]
    if not words:
        enlarged = cv2.copyMakeBorder(
            cv2.resize(trimmed, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC),
            12, 14, 14, 14, cv2.BORDER_CONSTANT, value=255,
        )
        words = [item for item in _ocr(enlarged, 7, "0123456789.-−") if item["text"].strip()]
    if not words:
        return None
    # Tiny glyphs can flip 5/6 at one interpolation scale. Only replace a
    # low-confidence reading when two other render scales agree; calibration
    # still treats the resulting number as an untrusted OCR candidate.
    if trimmed.shape[0] <= 14 and min(float(item["conf"]) for item in words) < 85:
        alternatives = []
        for scale in (3, 4):
            enlarged = cv2.copyMakeBorder(
                cv2.resize(trimmed, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC),
                12, 14, 14, 14, cv2.BORDER_CONSTANT, value=255,
            )
            alternative = [item for item in _ocr(enlarged, 7, "0123456789.-−") if item["text"].strip()]
            alternatives.append(alternative)
        texts = ["".join(item["text"] for item in alternative) for alternative in alternatives]
        if texts[0] == texts[1] and _parse_number(texts[0]) is not None:
            words = alternatives[0]
    raw = "".join(item["text"] for item in words)
    value = _parse_number(raw)
    if value is None:
        return None
    # Verify a minus glyph independently from the OCR choice where it is separated from the digits.
    left_runs = _runs((trimmed < 145).any(axis=0))
    if len(left_runs) > 1:
        a, b = left_runs[0]
        glyph_rows = np.where((trimmed[:, a:b] < 145).any(axis=1))[0]
        if (
            b - a >= 3
            and len(glyph_rows) <= max(3, trimmed.shape[0] * 0.20)
            and 0.24 < float(glyph_rows.mean()) / trimmed.shape[0] < 0.78
            and not raw.startswith(("-", "−"))
        ):
            raw = "-" + raw
            value = -abs(value)
    return (
        raw,
        value,
        Box(left=left + x1, right=left + x2, top=top + y1, bottom=top + y2),
        min(float(item["conf"]) for item in words),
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
    if axis == "y":
        glyphs = _runs((isolated < 174).any(axis=0))
        start = glyphs[-1][0]
        for a, b in reversed(glyphs[:-1]):
            if start - b > 8:
                break
            start = a
        isolated, x = isolated[:, start:], x + start
    return isolated, x, y


def _axis_ticks(
    gray: np.ndarray[Any, Any],
    box: Box,
    axis: str,
    evidence: list[Evidence],
    cross: CrossAxes | None = None,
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
        if cross:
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
    if np.count_nonzero(crop < 145) >= 7:
        number = _local_number(crop, left, top)
        if number is None or number[1] != 0:
            raise QualityError("ORIGIN_MISMATCH")


def _hue_difference(hues: np.ndarray[Any, Any], hue: int) -> np.ndarray[Any, Any]:
    return np.abs((hues.astype(np.int16) - hue + 90) % 180 - 90)


def _fit(
    mask: np.ndarray[Any, Any], crop: np.ndarray[Any, Any], box: Box, hue: int, cfg: ParserConfig
) -> Fitted:
    rows, cols = np.where(mask)
    keys, counts = np.unique(cols, return_counts=True)
    if len(keys) < cfg.minimum_columns or keys[-1] - keys[0] < cfg.minimum_line_span * crop.shape[1]:
        raise QualityError("LOW_SPAN")
    order = np.argsort(cols, kind="stable")
    offsets = np.r_[0, np.cumsum(counts[:-1])]
    centers = np.array(
        [np.median(rows[order[start : start + count]]) for start, count in zip(offsets, counts)]
    )
    thickness = float(np.quantile(counts, 0.5))
    slope, intercept = np.polyfit(keys, centers, 1)
    err = np.abs(centers - slope * keys - intercept)
    median_error = float(np.median(err))
    tight = err <= max(1.5, median_error * 3.5)
    if np.count_nonzero(tight) >= 0.90 * len(keys):
        slope, intercept = np.polyfit(keys[tight], centers[tight], 1)
    normal = (1 + slope**2) ** 0.5
    err = np.abs(centers - slope * keys - intercept) / normal
    residual = float(np.quantile(err, 0.90))
    pixel_residuals = np.abs(rows - slope * cols - intercept) / normal
    if (
        residual > cfg.line_residual_px
        or np.quantile(err, 0.99) > 3.5
        or np.max(err) > 5.0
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


def _check_continuity(
    fit: Fitted, other: Fitted, box: Box, legend_frame: Box | None
) -> list[tuple[int, int]]:
    columns = fit.mask.any(axis=0)
    limits = np.flatnonzero(columns)
    first, last = fit.endpoints
    offset = box.left + 1
    origin = int(limits[0])
    start = origin + offset
    spans = []

    def y_at(x: int) -> float:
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


def _fit_lines(rgb: np.ndarray[Any, Any], box: Box, cfg: ParserConfig) -> list[Fitted]:
    crop = rgb[box.top + 1 : box.bottom, box.left + 1 : box.right]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    hues = hsv[:, :, 0]
    good = _colored_pixels(hsv, cfg)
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
    for hue, mask in candidates:
        # An internal legend is removable only after independent color-stroke
        # geometry plus adjacent OCR confirms a safe short label.
        try:
            legend = _legend(rgb, box, hue, "legend-candidate", cfg)
        except QualityError:
            legend = None
        if legend:
            stroke = legend[1].metadata["stroke_box"]
            x1, x2 = max(0, stroke[0] - box.left - 2), min(mask.shape[1], stroke[2] - box.left + 1)
            y1, y2 = max(0, stroke[1] - box.top - 2), min(mask.shape[0], stroke[3] - box.top + 1)
            if x1 < x2 and y1 < y2:
                mask = mask.copy()
                mask[y1:y2, x1:x2] = False
        fit = _fit(mask, crop, box, hue, cfg)
        fit.legend = legend
        cleaned.append(fit)
    first, second = cleaned
    legend_frame = _legend_frame(rgb, box, first, second)
    first.visible_spans = _check_continuity(first, second, box, legend_frame)
    second.visible_spans = _check_continuity(second, first, box, legend_frame)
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
    series: list[Series] = []
    failures = []
    artifacts = {"image": original}
    cross = None
    try:
        box, frame_type, cross = _locate_frame(rgb, config)
        metadata: dict[str, Any] = {"frame_type": frame_type}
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
        try:
            candidate = calibrate(_axis_ticks(gray, box, "x", evidence, cross), (box.left, box.right), "x", config)
            if cross:
                _cross_calibration(candidate, cross.x, config)
            xaxis = candidate
        except QualityError as error:
            failures.append(f"X_{error}")
        try:
            candidate = calibrate(_axis_ticks(gray, box, "y", evidence, cross), (box.top, box.bottom), "y", config)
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
            fitted = _fit_lines(rgb, box, config)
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
            "sensitivity": config.verify_sensitivity,
        },
    )
    scene = Scene(
        parser_version="2.2.0",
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

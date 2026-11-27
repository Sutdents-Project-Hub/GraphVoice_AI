import csv
import hashlib
import io
import itertools
import re
import shutil
import subprocess
from dataclasses import dataclass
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
QUERIES = ["overview", "list_series", "read_y", "intersection"]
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


def locate(rgb: np.ndarray[Any, Any], config: ParserConfig) -> Box:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    max_v = rgb.max(axis=2).astype(np.int16)
    min_v = rgb.min(axis=2).astype(np.int16)
    mask = ((gray < 157) & (max_v - min_v < 50)).astype(np.uint8)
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
                        max(abs(ta - top), abs(tb - top), abs(ba - bottom), abs(bb - bottom)) <= 8
                        and lx >= 18
                        and bottom < rgb.shape[0] - 16
                        and rx - lx >= config.minimum_plot_px
                    ):
                        choices.append(Box(left=lx, right=rx, top=top, bottom=bottom))
    if not choices:
        raise QualityError("UNSUPPORTED_GRAPH")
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
    interior = gray[box.top + 4 : box.bottom - 3, box.left + 4 : box.right - 3]
    if np.mean(interior > 220) < 0.84:
        raise QualityError("LOW_IMAGE_CLARITY")
    return box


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
        marks = gray[box.bottom + 2 : box.bottom + 8, start : box.right + 5]
        projection = (marks < 156).sum(axis=0)
    else:
        start = max(0, box.top - 4)
        marks = gray[start : box.bottom + 5, max(0, box.left - 7) : box.left - 1]
        projection = (marks < 156).sum(axis=1)
    return [start + (a + b - 1) / 2 for a, b in _runs(projection >= 2) if 1 <= b - a <= 7]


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
        return None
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
            b - a >= 4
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


def _axis_ticks(
    gray: np.ndarray[Any, Any],
    box: Box,
    axis: str,
    evidence: list[Evidence],
) -> list[Tick]:
    marks = _tick_marks(gray, box, axis)
    if len(marks) > 24:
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
        if axis == "x":
            x, y = max(0, p - band), box.bottom + 8
            crop = gray[y : y + depth, x : p + band + 1]
        else:
            x, y = max(0, box.left - 105), max(0, p - min(band, 16))
            crop = gray[y : p + min(band, 16) + 1, x : box.left - 8]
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


def _check_continuity(fit: Fitted, other: Fitted, box: Box) -> None:
    columns = fit.mask.any(axis=0)
    limits = np.flatnonzero(columns)
    mask = other.mask
    first, last = fit.endpoints
    for a, b in _runs(~columns[limits[0] : limits[-1] + 1]):
        if b - a <= 2:
            continue
        if b - a > 28:
            raise QualityError("DISCONTINUOUS_SERIES")
        for col in range(a + limits[0], b + limits[0]):
            x = col + box.left + 1
            y = first.y + (last.y - first.y) * (x - first.x) / (last.x - first.x)
            center = round(y - box.top - 1)
            if not mask[max(0, center - 4) : center + 5, col].any():
                raise QualityError("DISCONTINUOUS_SERIES")


def _fit_lines(rgb: np.ndarray[Any, Any], box: Box, cfg: ParserConfig) -> list[Fitted]:
    crop = rgb[box.top + 1 : box.bottom, box.left + 1 : box.right]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    hues = hsv[:, :, 0]
    good = (hsv[:, :, 1] >= cfg.saturation) & (hsv[:, :, 2] >= cfg.saturated_value)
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
    first, second = [_fit(mask, crop, box, hue, cfg) for hue, mask in candidates]
    _check_continuity(first, second, box)
    _check_continuity(second, first, box)
    return [first, second]


def _legend(
    rgb: np.ndarray[Any, Any],
    box: Box,
    fit: Fitted,
    evidence_id: str,
) -> tuple[str, Evidence] | None:
    # Restrict legend candidates to color strokes outside the plot, with
    # label text beside the stroke. Color identity is derived from pixels.
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    selected = ((_hue_difference(hsv[:, :, 0], fit.hue) <= 9) & (hsv[:, :, 1] > 90)).astype(np.uint8)
    selected[box.top - 2 : box.bottom + 3, max(0, box.left - 2) : box.right + 3] = 0
    _, _, stats, _ = cv2.connectedComponentsWithStats(selected)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    matches = []
    for i, (x, y, width, height, area) in enumerate(stats):
        if not i or not (10 <= width <= 100 and 1 <= height <= 12 and area >= 12):
            continue
        left, top = int(x + width + 1), max(0, int(y - 13))
        right, bottom = min(rgb.shape[1], left + 36), min(rgb.shape[0], int(y + height + 13))
        if right - left <= 4:
            continue
        patch = gray[top:bottom, left:right].copy()
        patch[selected[top:bottom, left:right] > 0] = 255
        if np.count_nonzero(patch < 174) < 8:
            continue
        tile = cv2.copyMakeBorder(
            cv2.resize(patch, None, fx=2, fy=2), 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255
        )
        rows = [r for r in _ocr(tile, 10, "fghpqFGHPQ") if re.fullmatch("[fghpqFGHPQ]", r["text"])]
        if len(rows) == 1 and float(rows[0]["conf"]) >= 55:
            name = rows[0]["text"]
            matches.append(
                (
                    name,
                    Evidence(
                        id=evidence_id,
                        kind="legend",
                        source="ocr",
                        raw_text=name,
                        bbox_px=Box(left=int(x), right=right, top=top, bottom=bottom),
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
    try:
        box = locate(rgb, config)
        evidence.append(Evidence(id="plot", kind="plot_box", bbox_px=box, source="cv"))
    except QualityError as error:
        failures.append(str(error))
    if box:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        try:
            xaxis = calibrate(_axis_ticks(gray, box, "x", evidence), (box.left, box.right), "x", config)
        except QualityError as error:
            failures.append(f"X_{error}")
        try:
            yaxis = calibrate(_axis_ticks(gray, box, "y", evidence), (box.top, box.bottom), "y", config)
        except QualityError as error:
            failures.append(f"Y_{error}")
        try:
            fitted = _fit_lines(rgb, box, config)
            if xaxis.mapping and yaxis.mapping:
                try:
                    labels = [_legend(rgb, box, fit, f"legend-{i + 1}") for i, fit in enumerate(fitted)]
                except QualityError:
                    labels = [None, None]
                if all(labels) and labels[0] and labels[1] and labels[0][0].lower() == labels[1][0].lower():
                    labels = [None, None]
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
                        evidence.append(label[1])
                    series.append(
                        Series(
                            id=IDS[i],
                            display_name=label[0] if label else NAMES[i],
                            name_status="confirmed" if label else "temporary",
                            color_hex=fit.color,
                            estimate=result,
                            visible_x_intervals=[(xaxis.mapping.value(p.x), xaxis.mapping.value(q.x))],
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

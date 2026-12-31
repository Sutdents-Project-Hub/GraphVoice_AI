"""Check a vision model's reading against the pixels before anything is computed from it.

The model only says where things are. Every number used later is measured again here:
tick positions from printed marks, tick values by a separate OCR, lines from their own ink.
Redrawing alone cannot notice a whole axis misread by one factor, hence the OCR step.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import product
from typing import Any, Literal, NamedTuple
from uuid import UUID

import cv2
import numpy as np
from PIL import Image
from pydantic import Field

from .config import DEFAULT_CONFIG
from .math_engine import QualityError, calibrate, estimate_from_pixels
from .schemas import Axes, Axis, Box, Evidence, Model, Point, Quality, Scene, Series, Size, Tick, Versions
from .vision import IDS, NAMES, QUERIES, _colored_pixels, _hue_difference, _parse_number, _read_digits, png

Array = np.ndarray[Any, Any]


class RawTick(Model):
    value: float = Field(ge=-1e9, le=1e9)
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)


class RawPoint(Model):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)


class RawLine(Model):
    color_hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    straight: bool
    p: RawPoint
    q: RawPoint


class RawBox(Model):
    left: float = Field(ge=0, le=1000)
    top: float = Field(ge=0, le=1000)
    right: float = Field(ge=0, le=1000)
    bottom: float = Field(ge=0, le=1000)


class Reading(Model):
    plot_box: RawBox
    x_linear: bool
    y_linear: bool
    x_ticks: list[RawTick] = Field(max_length=40)
    y_ticks: list[RawTick] = Field(max_length=40)
    lines: list[RawLine] = Field(max_length=8)


MESSAGES = {
    "NOT_TWO_LINES": "圖上不是剛好兩條直線。",
    "AXIS_NOT_LINEAR": "座標軸不是等距刻度。",
    "TICKS_NOT_FOUND": "圖上找不到和讀數相符的刻度位置。",
    "TICKS_UNEVEN": "刻度數值和位置不成等差。",
    "TICK_VALUE_CONFLICT": "刻度數字有兩種讀法。",
    "TICK_VALUE_UNCONFIRMED": "刻度數字無法獨立確認。",
    "LINE_NOT_FOUND": "讀到的線和圖上的筆畫對不起來。",
    "LINE_BENT": "這條線不是直線。",
    "LINE_BROKEN": "這條線中間斷開，不能當成連續的線。",
    "SAME_COLOUR": "兩條線顏色太接近，無法分開核對。",
    "UNEXPLAINED_INK": "圖上還有沒被解釋的線條。",
}


@dataclass
class Problem:
    code: str
    box: Box | None = None

    @property
    def message(self) -> str:
        return MESSAGES.get(self.code, "這張圖需要老師核對。")


@dataclass
class Verdict:
    status: Literal["verified", "needs_teacher"]
    problems: list[Problem] = field(default_factory=list)
    scene: Scene | None = None
    checks: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Line:
    p: Array
    q: Array
    hue: int
    thickness: float
    residual: float
    coverage: float
    ink: Array
    color: str


class _Stop(Exception):
    def __init__(self, code: str, box: Box | None = None) -> None:
        super().__init__(code)
        self.problem = Problem(code, box)


def _around(points: Sequence[Any], shape: tuple[int, ...], pad: int = 6) -> Box:
    array = np.array(points, dtype=float).reshape(-1, 2)
    (x1, y1), (x2, y2) = array.min(axis=0), array.max(axis=0)
    left, top = max(0, int(x1) - pad), max(0, int(y1) - pad)
    return Box(left=left, top=top, right=max(left + 1, min(shape[1], int(x2) + pad)),
               bottom=max(top + 1, min(shape[0], int(y2) + pad)))


class _Label(NamedTuple):
    box: Box | None
    value: float | None
    confidence: float
    centre: Array
    digits: Array | None = None


def _also_reads_as(digits: Array, value: float) -> bool:
    """Can any other rendering of these pixels give the model's digits? A misprint never does, an OCR slip often does."""
    for scale in (0.8, 1.3, 2.4, 3.2):
        read = _read_digits(cv2.resize(digits, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        if read and _parse_number(read[0]) == abs(value):
            return True
    return False


def _label_values(gray: Array, centre: Array, reach: tuple[float, float]) -> _Label:
    """OCR one printed label without telling the reader what the model claimed.

    The value carries the printed sign. Confidence is 0 if a second rendering disagrees.
    """
    rx, ry = (int(np.clip(value, 9, 70)) for value in reach)
    x, y = int(centre[0]), int(centre[1])
    top, left = max(0, y - ry), max(0, x - rx)
    crop = gray[top : y + ry, left : x + rx]
    if min(crop.shape, default=0) < 8:
        return _Label(None, None, 0.0, centre)
    where: Box | None = None
    for limit in (110, 165):
        ink = (crop < limit).astype(np.uint8)
        _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
        # Rules and axes run through the crop; characters are compact.
        glyphs = [s for s in stats[1:] if s[4] >= 2 and s[2] < 1.3 * rx and s[3] < 1.7 * ry
                  and not (s[2] <= 3 and s[3] > ry) and not (s[0] == 0 or s[0] + s[2] == crop.shape[1])]
        tall = [s for s in glyphs if s[3] >= 7 and s[1] > 0 and s[1] + s[3] < crop.shape[0]]
        if not tall:
            continue
        middle = min(tall, key=lambda s: abs(s[0] + s[2] / 2 + left - x) + abs(s[1] + s[3] / 2 + top - y))
        height = middle[3]
        row = [s for s in glyphs if s[1] + s[3] > middle[1] and s[1] < middle[1] + height and s[3] < 1.5 * height]
        row.sort(key=lambda s: s[0])
        at = next(i for i, s in enumerate(row) if s is middle)
        first = last = at
        while first and row[first][0] - (row[first - 1][0] + row[first - 1][2]) < 0.85 * height:
            first -= 1
        while last + 1 < len(row) and row[last + 1][0] - (row[last][0] + row[last][2]) < 0.85 * height:
            last += 1
        word = row[first : last + 1]
        x1, y1 = min(s[0] for s in word), min(s[1] for s in word)
        x2, y2 = max(s[0] + s[2] for s in word), max(s[1] + s[3] for s in word)
        where = Box(left=int(left + x1), top=int(top + y1), right=int(left + x2), bottom=int(top + y2))
        middle_px = np.array([left + (x1 + x2) / 2, top + (y1 + y2) / 2])
        dashes = [s for s in word if s[3] <= 0.3 * height and s[2] > 1.4 * s[3] and s[0] < middle[0]]
        digits = [s for s in word if not any(s is dash for dash in dashes)]
        start = min(s[0] for s in digits)
        patch = crop[y1:y2, start:x2].copy()
        patch[patch > 200] = 255
        read = _read_digits(patch)
        value = _parse_number(read[0]) if read else None
        if read and value is not None and read[1] >= 60:
            # A second rendering must agree before a label can contradict the model.
            again = _read_digits(cv2.resize(patch, None, fx=1.7, fy=1.7, interpolation=cv2.INTER_CUBIC))
            firm = bool(again and _parse_number(again[0]) == value)
            value = -abs(value) if dashes and value else abs(value)
            return _Label(where, value, read[1] if firm else 0.0, middle_px, patch)
    return _Label(where, None, 0.0, centre)


def _strokes(line: Array, start: int, stop: int, faint: float) -> list[float]:
    """Centres of the separate strokes that cross one row of pixels."""
    found: list[float] = []
    for x in range(start, stop):
        near = line[max(0, x - 3) : x + 4]
        if line[x] >= faint and line[x] == near.max() and (not found or x - found[-1] > 3):
            weight = np.clip(near - 0.5 * near.max(), 0, None)
            found.append(max(0, x - 3) + float((weight * np.arange(len(near))).sum() / weight.sum()))
    return found


def _axis(gray: Array, raw: list[tuple[float, Array]], box: Box, axis: Literal["x", "y"]) -> tuple[Axis, list[Evidence]]:
    k = 0 if axis == "x" else 1
    given = raw
    raw = sorted({value: at for value, at in given}.items())
    for value, at in raw:
        # One number printed at two places on an axis: at least one of them is a misprint.
        twins = [other for same, other in given if same == value]
        if max(abs(float(other[k] - at[k])) for other in twins) > 8:
            raise _Stop("TICK_VALUE_CONFLICT", _around(twins, gray.shape, 24))
    # Printers move the 0 label off the crossing of the axes, so its position says nothing about the scale.
    steady = np.array([value != 0 for value, _ in raw], dtype=bool)
    if steady.sum() < 3:
        raise _Stop("TICKS_NOT_FOUND")
    where = _around([at for _, at in raw], gray.shape, 14)
    values = np.array([value for value, _ in raw])
    rough = np.array([at[k] for _, at in raw])
    slope, start = np.polyfit(values[steady], rough[steady], 1)
    if (slope <= 0) if axis == "x" else (slope >= 0):
        raise _Stop("TICKS_UNEVEN", where)
    step = float(np.median(np.abs(np.diff(rough))))
    if step < 8 or np.max(np.abs(rough - slope * values - start)[steady]) > 0.30 * step:
        raise _Stop("TICKS_UNEVEN", where)

    reach = (0.48 * step, 26.0 * max(1.0, gray.shape[1] / 1100)) if axis == "x" else (60.0, 0.48 * step)
    labels = [_label_values(gray, at, reach) for _, at in raw]
    # Digits have strokes too; blank each label, with its minus sign, so it cannot pass for tick marks.
    page = gray.copy()
    for (value, _), (word, *_) in zip(raw, labels, strict=True):
        if word:
            sign = word.bottom - word.top if value < 0 else 0
            page[max(0, word.top - 2) : word.bottom + 2, max(0, word.left - 2 - sign) : word.right + 2] = 255
    # Printed rules or tick marks: thin strokes across this axis, darker than both neighbours.
    page = (page if axis == "x" else page.T).astype(np.float32)
    side = np.minimum(np.roll(page, 4, axis=1), np.roll(page, -4, axis=1))
    strokes = np.clip(side - page, 0, 90)
    bands = cv2.boxFilter(strokes, -1, (1, 9))
    low, high = (box.top, box.bottom) if axis == "x" else (box.left, box.right)
    bands = bands[max(0, low - 14) : min(page.shape[0], high + 14)]
    window = int(max(4, 0.22 * step))
    guess = slope * values + start
    spans = [(max(0, int(g) - window), min(page.shape[1], int(g) + window + 1)) for g in guess]
    if any(b - a < 3 for a, b in spans):
        raise _Stop("TICKS_NOT_FOUND", where)
    peaks = np.stack([bands[:, a:b].max(axis=1) for a, b in spans], axis=1)
    quality = np.quantile(peaks, 0.25, axis=1) - np.median(bands, axis=1)
    best: tuple[float, Array, Array] | None = None
    tried: list[int] = []
    for row in np.argsort(quality)[::-1]:
        if quality[row] < 6 or len(tried) == 24:
            break
        # Neighbouring rows show the same strokes; spend the budget on different places.
        if any(abs(int(row) - other) < 5 for other in tried):
            continue
        tried.append(int(row))
        line = bands[row]
        faint = max(4.0, 0.4 * float(np.median(peaks[row])))
        marks = [_strokes(line, *span, faint) for span in spans]
        # Two real marks fix the whole comb, so one stray stroke cannot pull a tick away.
        # Label centres alone are too loose for that: a minus sign pushes them sideways.
        for i, j in ((0, -1), (0, -2), (1, -1), (1, -2)):
            if values[i] == values[j]:
                continue
            for start_px, end_px in product(marks[i], marks[j]):
                pitch = (end_px - start_px) / (values[j] - values[i])
                if abs(pitch / slope - 1) > 0.08:
                    continue
                ideal = start_px + pitch * (values - values[i])
                at = np.array([min(found, key=lambda mark: abs(mark - want), default=np.inf) for found, want in zip(marks, ideal, strict=True)])
                good = np.abs(at - ideal) <= max(1.5, 0.015 * step)
                if good.sum() < max(3, 0.7 * len(at)):
                    continue
                strength = float(np.mean([line[round(mark)] for mark in at[good]]))
                score = good.sum() * 10 + min(strength, 60) / 6 - 0.2 * float(np.median(np.abs(at - guess)[good]))
                if best is None or score > best[0]:
                    best = float(score), np.where(good, at, ideal), good
    if best is None:
        raise _Stop("TICKS_NOT_FOUND", where)
    _, at, good = best

    confirmed: set[float] = set()
    expected = [float(np.polyval(np.polyfit(at[good], values[good], 1), v)) for v in at]
    spacing = float(np.median(np.abs(np.diff(values[good]))))
    evidence = []
    offsets = []
    conflicts: list[Array] = []
    for i, (value, centre) in enumerate(raw):
        word, seen, confidence, middle, digits = labels[i]
        if not good[i]:
            if value == 0 and seen in {0, None}:
                continue
            # An outlier is tolerable only if the print agrees with the scale, i.e. the model misread it.
            if seen is None or abs(seen - expected[i]) > 0.05 * spacing:
                raise _Stop("TICKS_UNEVEN", _around([centre], gray.shape, 24))
        elif seen is not None and seen == value:
            confirmed.add(seen)
            if axis == "y" or value >= 0:  # a minus sign pushes the centre of a label under its mark sideways
                offsets.append(float(middle[k] - at[i]))
            evidence.append(Evidence(
                id=f"reader-{axis}-{i + 1}", kind="ocr_tick", source="ocr", raw_text=f"{seen:g}", numeric_candidate=value,
                bbox_px=word, metadata={"axis": axis, "pixel": float(at[i]), "confidence": confidence},
            ))
        elif seen is not None and confidence >= 80 and digits is not None and abs(seen) != abs(value):
            # The 0 is often shared or shifted, so the nearest print may belong to the other axis.
            strayed = value == 0 and float(np.hypot(*(middle - centre))) > digits.shape[0]
            if not strayed and not _also_reads_as(digits, value):
                conflicts.append(centre)
        elif seen is not None and seen > 0 > value and confidence >= 80 and axis == "x":
            conflicts.append(centre)
    if conflicts:
        raise _Stop("TICK_VALUE_CONFLICT", _around(conflicts, gray.shape, 24))
    # Two agreeing labels fix a scale; the third is what can prove it wrong.
    if len(confirmed) < 3:
        raise _Stop("TICK_VALUE_UNCONFIRMED", where)
    # Labels sit beside their own mark. A steady offset means the comb locked on to a neighbouring rule.
    if offsets and abs(float(np.median(offsets))) > max(6.0, 0.16 * step):
        raise _Stop("TICKS_NOT_FOUND", where)
    ticks = [Tick(pixel=float(at[i]), value=float(values[i]), evidence_id=f"reader-{axis}-{i + 1}") for i in np.flatnonzero(good)]
    bounds = (box.left, box.right) if axis == "x" else (box.top, box.bottom)
    try:
        return calibrate(ticks, bounds, axis), evidence
    except QualityError:
        raise _Stop("TICKS_UNEVEN", where) from None


def _trace(rgb: Array, hues: Array, colored: Array, line: RawLine, p: Array, q: Array) -> _Line:
    where = _around([p, q], rgb.shape)
    length = float(np.hypot(*(q - p)))
    if length < 60:
        raise _Stop("LINE_NOT_FOUND", where)
    rows, cols = np.nonzero(colored)
    points = np.stack([cols, rows], axis=1).astype(float)
    shade = hues[rows, cols]
    wanted = int(cv2.cvtColor(np.array([[[int(line.color_hex[i : i + 2], 16) for i in (1, 3, 5)]]], np.uint8), cv2.COLOR_RGB2HSV)[0, 0, 0])

    def place(origin: Array, along: Array) -> tuple[Array, Array]:
        delta = points - origin
        return delta @ along, delta @ np.array([-along[1], along[0]])

    along = (q - p) / length
    t, d = place(p, along)
    band = (np.abs(d) <= max(12, 0.035 * length)) & (t > -20) & (t < length + 20)
    # The other line crosses this band, so pick the hue present along most of its length.
    hue, share = -1, 0.0
    for peak in np.argsort(np.bincount(shade[band], minlength=180))[::-1][:12]:
        same = band & (_hue_difference(shade, int(peak)) <= 8)
        cover = len(np.unique((t[same] // 4).astype(int))) * 4 / length - 0.004 * int(_hue_difference(np.array([peak]), wanted)[0])
        if cover > share + 0.05:
            hue, share = int(peak), cover
    if share < 0.45:
        raise _Stop("LINE_NOT_FOUND", where)
    mine = _hue_difference(shade, hue) <= 9
    origin = p
    for width in (max(12, 0.035 * length), 8, 5):
        use = mine & (np.abs(d) <= width) & (t > -20) & (t < length + 20)
        if use.sum() < 60:
            raise _Stop("LINE_NOT_FOUND", where)
        vx, vy, x0, y0 = cv2.fitLine(points[use].astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        fresh = np.array([vx, vy], float)
        along = fresh if fresh @ along > 0 else -fresh
        origin = np.array([x0, y0], float)
        t, d = place(origin, along)
        first = float((p - origin) @ along)
        t, origin = t - first, origin + first * along
    near = mine & (np.abs(d) <= 14)
    bins = np.floor(t / 2).astype(int)
    thickness = float(np.clip(np.median(np.unique(bins[near], return_counts=True)[1]) / 2, 1, 14))
    core = mine & (np.abs(d) <= thickness / 2 + 2)
    filled = np.unique(bins[core])
    if len(filled) < 20:
        raise _Stop("LINE_NOT_FOUND", where)
    # Keep the longest stretch; dashes, dots and the crossing leave short gaps.
    pieces = np.split(filled, np.flatnonzero(np.diff(filled) > 20) + 1)
    piece = max(pieces, key=lambda part: part[-1] - part[0])
    span = piece[-1] - piece[0] + 1
    inside = core & (bins >= piece[0]) & (bins <= piece[-1])
    order = np.argsort(bins[inside], kind="stable")
    groups = np.split(d[inside][order], np.unique(bins[inside][order], return_index=True)[1][1:])
    wobble = np.array([float(np.median(group)) for group in groups])
    residual = float(np.quantile(np.abs(wobble), 0.9))
    if residual > DEFAULT_CONFIG.line_residual_px or any(abs(np.median(part)) > 1.6 for part in np.array_split(wobble, 8)):
        raise _Stop("LINE_BENT", where)
    ends = [origin + along * (edge * 2) for edge in (piece[0], piece[-1] + 1)]
    if ends[0][0] > ends[1][0]:
        ends.reverse()
    ink = np.zeros(colored.shape, bool)
    ink[rows[mine], cols[mine]] = True
    r, g, b = np.median(rgb[rows[inside], cols[inside]], axis=0).astype(int)
    return _Line(ends[0], ends[1], hue, thickness, residual, len(piece) / span, ink, f"#{r:02x}{g:02x}{b:02x}")


def _stroke(shape: tuple[int, ...], line: _Line, extra: float) -> Array:
    canvas = np.zeros(shape[:2], np.uint8)
    p, q = (tuple(int(v) for v in np.round(end)) for end in (line.p, line.q))
    cv2.line(canvas, p, q, 1, max(1, round(line.thickness + 2 * extra)))
    return canvas > 0


def _broken(rgb: Array, line: _Line) -> Box | None:
    """Bare paper along a drawn line that its own dash pattern does not explain."""
    length = float(np.hypot(*(line.q - line.p)))
    steps = np.arange(0, length)
    along = (line.q - line.p) / length
    cols, rows = (np.clip(np.round(line.p[k] + along[k] * steps).astype(int), 0, rgb.shape[1 - k] - 1) for k in (0, 1))
    darkest = cv2.erode(rgb.min(axis=2), np.ones((3, 3), np.uint8))[rows, cols]
    paper = darkest > 0.8 * np.percentile(rgb.min(axis=2), 80)
    edges = np.flatnonzero(np.diff(np.r_[False, paper, False]))
    runs = [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True) if a > 0 and b < len(steps)]
    sizes = [b - a for a, b in runs]
    dashed = len([size for size in sizes if size >= 3]) >= 5
    allowed = 1.6 * float(np.median([size for size in sizes if size >= 3])) + 2 if dashed else max(4.0, 1.5 * line.thickness)
    for (a, b), size in zip(runs, sizes, strict=True):
        if size > allowed:
            return _around([line.p + along * a, line.p + along * b], rgb.shape)
    return None


def _long_stroke(mask: Array, shortest: float, oblique: bool) -> Box | None:
    """A straight stroke, solid or dashed, that is left over once both lines are drawn."""
    found = cv2.HoughLinesP(mask.astype(np.uint8), 1, np.pi / 180, 40, minLineLength=shortest, maxLineGap=0.12 * shortest)
    for x1, y1, x2, y2 in [] if found is None else found.reshape(-1, 4):
        angle = abs(float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))) % 180
        if oblique and min(angle % 90, 90 - angle % 90) < 6:
            continue
        steps = np.linspace(0, 1, int(np.hypot(x2 - x1, y2 - y1)))
        support = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8))
        if support[np.round(y1 + (y2 - y1) * steps).astype(int), np.round(x1 + (x2 - x1) * steps).astype(int)].mean() > 0.55:
            return _around([(x1, y1), (x2, y2)], mask.shape)
    return None


def _compare(rgb: Array, colored: Array, box: Box, lines: list[_Line]) -> dict[str, Any]:
    """Redraw both lines and look for ink that the drawing does not explain, and the reverse."""
    diagonal = float(np.hypot(box.right - box.left, box.bottom - box.top))
    drawn = np.zeros(colored.shape, bool)
    for line in lines:
        drawn |= _stroke(rgb.shape, line, 7)
        for end in (line.p, line.q):  # arrow heads
            tip = np.zeros(colored.shape, np.uint8)
            cv2.circle(tip, (round(end[0]), round(end[1])), round(max(16, 5 * line.thickness)), 1, -1)
            drawn |= tip > 0
    left = colored & ~drawn
    keep = np.zeros_like(left)
    keep[box.top : box.bottom, box.left : box.right] = True
    _, _, stats, _ = cv2.connectedComponentsWithStats((left & keep).astype(np.uint8), connectivity=8)
    for x, y, w, h, area in stats[1:]:
        # Printed equations and dots are compact. A missed line or a curve is long and thin.
        if np.hypot(w, h) > 0.16 * diagonal and area < 0.5 * w * h:
            raise _Stop("UNEXPLAINED_INK", _around([(x, y), (x + w, y + h)], rgb.shape))
    # Axes and grid are level or upright, so only a slanted dark stroke can be a third line.
    dark = (rgb.max(axis=2) < 130) & ~colored & ~drawn
    extra = _long_stroke(left & keep, 0.22 * diagonal, False) or _long_stroke(dark & keep, 0.3 * diagonal, True)
    if extra:
        raise _Stop("UNEXPLAINED_INK", extra)
    checks = {}
    for i, line in enumerate(lines):
        # Where the lines cross, the top one hides the other; that is not missing ink.
        mine = _stroke(rgb.shape, line, 0)
        hidden = _stroke(rgb.shape, lines[1 - i], 5)
        reach = cv2.dilate(line.ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        visible = mine & ~hidden
        cover = float(reach[visible].mean()) if visible.any() else 0.0
        gap = _broken(rgb, line)
        if gap:
            raise _Stop("LINE_BROKEN", gap)
        checks[f"line_{i + 1}"] = {"coverage": round(cover, 3), "residual_px": round(line.residual, 2)}
        if cover < 0.55:
            raise _Stop("LINE_NOT_FOUND", _around([line.p, line.q], rgb.shape))
    return checks


def verify(image: Image.Image, reading: Reading, session: UUID, title: str = "座標圖", model_id: str | None = None) -> Verdict:
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    scale = np.array([width / 1000, height / 1000])

    def px(point: Any) -> Array:
        return np.array([point.x, point.y]) * scale

    try:
        if len(reading.lines) != 2 or not all(line.straight for line in reading.lines):
            raise _Stop("NOT_TWO_LINES")
        if not (reading.x_linear and reading.y_linear):
            raise _Stop("AXIS_NOT_LINEAR")
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        colored = _colored_pixels(hsv, DEFAULT_CONFIG)
        lines = [_trace(rgb, hsv[:, :, 0], colored, line, px(line.p), px(line.q)) for line in reading.lines]
        first, second = lines
        if int(_hue_difference(np.array([first.hue]), second.hue)[0]) < DEFAULT_CONFIG.hue_separation:
            raise _Stop("SAME_COLOUR", _around([first.p, first.q, second.p, second.q], rgb.shape))
        raw = reading.plot_box
        corners = [np.array([raw.left, raw.top]) * scale, np.array([raw.right, raw.bottom]) * scale]
        box = _around([*corners, first.p, first.q, second.p, second.q], rgb.shape, 0)
        checks = _compare(rgb, colored, box, lines)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).copy()
        gray[rgb.max(axis=2).astype(int) - rgb.min(axis=2) >= 45] = 255
        xaxis, xseen = _axis(gray, [(tick.value, px(tick)) for tick in reading.x_ticks], box, "x")
        yaxis, yseen = _axis(gray, [(tick.value, px(tick)) for tick in reading.y_ticks], box, "y")
    except _Stop as stop:
        return Verdict("needs_teacher", [stop.problem])

    assert xaxis.mapping and yaxis.mapping
    evidence = [Evidence(id="plot", kind="plot_box", bbox_px=box, source="vlm_candidate"), *xseen, *yseen]
    series = []
    for i, line in enumerate(sorted(lines, key=lambda item: item.hue)):
        slope = (line.q[1] - line.p[1]) / max(1e-6, line.q[0] - line.p[0])
        if line.q[0] - line.p[0] < 20:
            return Verdict("needs_teacher", [Problem("LINE_BENT", _around([line.p, line.q], rgb.shape))])
        p, q = ((float(end[0]), float(end[1])) for end in (line.p, line.q))
        evidence.append(Evidence(id=f"fit-{i + 1}", kind="fit", source="cv", metadata={"p90_px": line.residual}))
        series.append(Series(
            id=IDS[i], display_name=NAMES[i], color_hex=line.color,
            estimate=estimate_from_pixels(p, q, xaxis.mapping, yaxis.mapping),
            visible_x_intervals=[(xaxis.mapping.value(p[0]), xaxis.mapping.value(q[0]))],
            pixel_endpoints=(Point(x=p[0], y=p[1]), Point(x=q[0], y=q[1])), fit_residual_px=line.residual,
            error_px=max(1.0, line.residual * float(np.hypot(1, slope))), point_count=int(line.ink.sum()), evidence_ids=[f"fit-{i + 1}"],
        ))
    scene = Scene(
        parser_version="reader-1", session_id=session, image_sha256=hashlib.sha256(png(image)).hexdigest(), title=title,
        image_size=Size(width=width, height=height), plot_box_px=box, axes=Axes(x=xaxis, y=yaxis), series=series, evidence=evidence,
        quality=Quality(status="ready", config_version="reader-1", fit_checks=checks,
                        axis_checks={"x": len(xaxis.independent_checks), "y": len(yaxis.independent_checks)}),
        supported_queries=QUERIES,
        versions=Versions(config_hash=DEFAULT_CONFIG.fingerprint, model_id=model_id, prompt_version="reader-1"),
    )
    return Verdict("verified", scene=scene, checks=checks)

"""Turn a verified scene into a lesson and a printable raised-line sheet (A4 landscape, millimetres)."""

from html import escape
from itertools import pairwise
from math import ceil, floor, hypot, log10
from typing import Any, Literal, NamedTuple

import cv2
import numpy as np
from pydantic import Field, FiniteFloat

from .math_engine import QualityError, answer
from .schemas import Axis, Intent, Model, Scene

# Same numbers as SHEET in web/lib/lesson.ts; test_tactile.py compares the two files.
PAGE = (297.0, 210.0)
PLOT = (42.0, 28.0, 210.0, 140.0)  # left, top, width, height
MARKER = 16.0
MARKERS = [(14.0, 14.0), (148.5, 14.0), (283.0, 14.0), (283.0, 105.0),
           (283.0, 196.0), (148.5, 196.0), (14.0, 196.0), (14.0, 105.0)]
# Carbon-black ink swells when heated; coloured ink stays flat, so print-only marks are blue.
RAISED, FLAT = "#000000", "#14246e"
START = (28.0, 184.0)
# Taiwan teaches mathematics in Nemeth code; a braille reader still has to proof the sheet.
# Nemeth digits sit in the lower part of the cell. Dots 1-3 go down the left side, 4-6 down the right.
DIGITS = {"1": "2", "2": "23", "3": "25", "4": "256", "5": "26", "6": "235", "7": "2356", "8": "236", "9": "35", "0": "356"}
NUMBER, MINUS, POINT = "3456", "36", "46"
DOT_GAP, CELL_GAP, DOT_RADIUS = 2.5, 6.0, 0.75


class AxisRange(Model):
    min: FiniteFloat
    max: FiniteFloat
    tick: FiniteFloat


class LessonLine(Model):
    id: Literal["a", "b"]
    name: str
    m: FiniteFloat
    b: FiniteFloat
    start: FiniteFloat = Field(alias="from")
    end: FiniteFloat = Field(alias="to")


class Goal(Model):
    kind: Literal["intersection"] = "intersection"
    x: FiniteFloat
    y: FiniteFloat


class Lesson(Model):
    id: str
    title: str
    x: AxisRange
    y: AxisRange
    lines: tuple[LessonLine, LessonLine]
    goal: Goal


class Mark(NamedTuple):
    kind: Literal["line", "dot", "ring", "text", "box"]
    points: tuple[float, ...]
    size: float = 0
    color: str = RAISED
    dash: bool = False
    text: str = ""


def _range(axis: Axis) -> AxisRange:
    if not axis.domain or not axis.main_tick:
        raise QualityError("NEEDS_REVIEW")
    low, high = axis.domain
    # OCR mappings carry float noise; the printed step must be a clean 1, 2, 2.5 or 5 multiple.
    power = 10 ** floor(log10(axis.main_tick))
    tick = min((k * power for k in (1, 2, 2.5, 5, 10)), key=lambda k: abs(k - axis.main_tick))
    while (high - low) / tick > 8:
        tick *= 2
    while (high - low) / tick < 4:
        tick /= 2
    slack = tick * 0.02
    return AxisRange(min=round(floor((low + slack) / tick) * tick, 9), max=round(ceil((high - slack) / tick) * tick, 9), tick=tick)


def lesson_from_scene(scene: Scene) -> Lesson:
    if scene.quality.status != "ready" or len(scene.series) != 2:
        raise QualityError("NEEDS_REVIEW")
    result = answer(scene, Intent(intent="intersection", series_ids=["series_a", "series_b"]))
    if result.status != "answered" or result.values.x is None or result.values.y is None:
        raise QualityError((result.reason_codes or ["UNSTABLE_INTERSECTION"])[0])
    x, y = _range(scene.axes.x), _range(scene.axes.y)
    lines = []
    for item, key in zip(sorted(scene.series, key=lambda line: line.id), ("a", "b"), strict=True):
        edges = [value for interval in item.visible_x_intervals for value in interval]
        lines.append(LessonLine.model_validate({
            "id": key, "name": item.display_name, "m": item.estimate.m, "b": item.estimate.b,
            "from": max(x.min, min(edges)), "to": min(x.max, max(edges)),
        }))
    # The upload's file name may contain the answer, so it never becomes the title.
    return Lesson(id=str(scene.scene_id), title="兩條線的練習", x=x, y=y, lines=(lines[0], lines[1]),
                  goal=Goal(x=result.values.x, y=result.values.y))


def to_sheet(lesson: Lesson, x: float, y: float) -> tuple[float, float]:
    left, top, width, height = PLOT
    return (left + (x - lesson.x.min) / (lesson.x.max - lesson.x.min) * width,
            top + (lesson.y.max - y) / (lesson.y.max - lesson.y.min) * height)


def _label(value: float) -> str:
    # Never scientific notation: braille cells exist only for digits, a point and a minus.
    return f"{round(value, 6) or 0:.6f}".rstrip("0").rstrip(".")


def _braille(text: str) -> list[str]:
    cells = [MINUS] if text.startswith("-") else []
    return [*cells, NUMBER, *(POINT if char == "." else DIGITS[char] for char in text.lstrip("-"))]


def _braille_width(text: str) -> float:
    return (len(_braille(text)) - 1) * CELL_GAP + DOT_GAP


def _braille_marks(text: str, left: float, middle: float) -> list[Mark]:
    return [
        Mark("dot", (left + i * CELL_GAP + (DOT_GAP if dot > "3" else 0), middle + ((int(dot) - 1) % 3 - 1) * DOT_GAP), DOT_RADIUS)
        for i, cell in enumerate(_braille(text)) for dot in cell
    ]


def _ticks(axis: AxisRange) -> list[float]:
    return [axis.min + i * axis.tick for i in range(round((axis.max - axis.min) / axis.tick) + 1)]


def _marks(lesson: Lesson, answer_key: bool, blank: bool = False) -> list[Mark]:
    left, top, width, height = PLOT
    bottom = top + height
    marks = [Mark("line", (left, top, left, bottom), 1.2), Mark("line", (left, bottom, left + width, bottom), 1.2)]
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for i, (cx, cy) in enumerate(MARKERS):
        bits = cv2.aruco.generateImageMarker(dictionary, i, 6)
        cell = MARKER / 6
        for row, col in zip(*np.nonzero(bits == 0), strict=True):
            x, y = cx - MARKER / 2 + col * cell, cy - MARKER / 2 + row * cell
            marks.append(Mark("box", (float(x), float(y), cell, cell), color=FLAT))
    widths = [_braille_width(_label(value)) for value in _ticks(lesson.x)]
    room = width / (len(widths) - 1)
    if any((a + b) / 2 + CELL_GAP > room for a, b in pairwise(widths)):
        raise QualityError("SHEET_LABEL_TOO_LONG")
    for value in _ticks(lesson.x):
        x, _ = to_sheet(lesson, value, lesson.y.min)
        text = _label(value)
        marks += [Mark("line", (x, bottom, x, bottom + 2.5), 1.0), Mark("text", (x, 185), 5, FLAT, text=text)]
        marks += _braille_marks(text, x - _braille_width(text) / 2, 175)
    for value in _ticks(lesson.y):
        _, y = to_sheet(lesson, lesson.x.min, value)
        text = _label(value)
        start = 38 - _braille_width(text)
        if start < 14 + MARKER / 2 + 1 and abs(y - 105) < MARKER / 2 + 5:
            raise QualityError("SHEET_LABEL_TOO_LONG")
        marks += [Mark("line", (left - 2.5, y, left, y), 1.0), Mark("text", (32, y + (8 if value > lesson.y.min else -5)), 5, FLAT, text=text)]
        marks += _braille_marks(text, start, y)
    for line in () if blank else lesson.lines:
        p = to_sheet(lesson, line.start, line.m * line.start + line.b)
        q = to_sheet(lesson, line.end, line.m * line.end + line.b)
        marks.append(Mark("line", (*p, *q), 2.0, dash=line.id == "b"))
    marks.append(Mark("ring", START, 3.5))
    if answer_key:
        gx, gy = to_sheet(lesson, lesson.goal.x, lesson.goal.y)
        marks += [Mark("ring", (gx, gy), 5, "#c02020"), Mark("text", (215, 20), 5, "#c02020", text="老師核對用，請勿給學生")]
    return marks


def _dashes(points: tuple[float, ...], on: float = 7, gap: float = 3.5) -> list[tuple[float, float, float, float]]:
    x1, y1, x2, y2 = points
    length = hypot(x2 - x1, y2 - y1)
    parts, at = [], 0.0
    while at < length:
        end = min(at + on, length)
        parts.append((x1 + (x2 - x1) * at / length, y1 + (y2 - y1) * at / length,
                      x1 + (x2 - x1) * end / length, y1 + (y2 - y1) * end / length))
        at = end + gap
    return parts


def sheet_svg(lesson: Lesson, *, answer_key: bool = False, blank: bool = False) -> str:
    """`blank` keeps the axes and markers only, for laying two ropes on top (see board.py)."""
    rows = []
    for mark in _marks(lesson, answer_key and not blank, blank):
        p = [f"{value:.3f}" for value in mark.points]
        if mark.kind == "line":
            for part in _dashes(mark.points) if mark.dash else [mark.points]:
                a, b, c, d = (f"{value:.3f}" for value in part)
                rows.append(f'<path d="M{a} {b}L{c} {d}" stroke="{mark.color}" stroke-width="{mark.size}"/>')
        elif mark.kind == "dot":
            rows.append(f'<circle cx="{p[0]}" cy="{p[1]}" r="{mark.size}" fill="{mark.color}"/>')
        elif mark.kind == "ring":
            rows.append(f'<circle cx="{p[0]}" cy="{p[1]}" r="{mark.size}" fill="none" stroke="{mark.color}" stroke-width="1.5"/>')
        elif mark.kind == "box":
            rows.append(f'<rect x="{p[0]}" y="{p[1]}" width="{p[2]}" height="{p[3]}" fill="{mark.color}" shape-rendering="crispEdges"/>')
        else:
            rows.append(f'<text x="{p[0]}" y="{p[1]}" font-size="{mark.size}" fill="{mark.color}">{escape(mark.text)}</text>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210" '
            'text-anchor="middle" font-family="Arial, sans-serif" font-weight="700" shape-rendering="geometricPrecision">'
            # Printed straight from the browser, the sheet must come out whole and at true size.
            '<style>@page{size:297mm 210mm;margin:0}</style>'
            f'<title>{"繩子圖板" if blank else escape(lesson.title)}</title><rect width="297" height="210" fill="#ffffff"/>{"".join(rows)}</svg>')


def sheet_png(lesson: Lesson, dpi: int = 150) -> bytes:
    """Raster copy for image tests and synthetic photos. Text is omitted; print from the SVG."""
    scale, shift = dpi / 25.4, 6
    page = np.full((round(PAGE[1] * scale), round(PAGE[0] * scale), 3), 255, np.uint8)

    def at(value: float) -> int:  # pixel centres are half a pixel in from the edge
        return round((value * scale - 0.5) * 2**shift)

    for mark in _marks(lesson, False):
        color: Any = tuple(int(mark.color[i : i + 2], 16) for i in (5, 3, 1))
        p = mark.points
        if mark.kind == "line":
            for a, b, c, d in _dashes(p) if mark.dash else [p]:
                half = mark.size / 2 / hypot(c - a, d - b)
                nx, ny = -(d - b) * half, (c - a) * half
                corners = [(a + nx, b + ny), (c + nx, d + ny), (c - nx, d - ny), (a - nx, b - ny)]
                cv2.fillConvexPoly(page, np.array([[at(x), at(y)] for x, y in corners], np.int32), color, cv2.LINE_AA, shift)
        elif mark.kind in {"dot", "ring"}:
            cv2.circle(page, (at(p[0]), at(p[1])), round(mark.size * scale * 2**shift), color,
                       -1 if mark.kind == "dot" else round(1.5 * scale), cv2.LINE_AA, shift)
        elif mark.kind == "box":
            x, y = round(p[0] * scale), round(p[1] * scale)
            page[y : round((p[1] + p[3]) * scale), x : round((p[0] + p[2]) * scale)] = color
    return cv2.imencode(".png", page)[1].tobytes()

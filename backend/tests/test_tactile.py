import re
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
import pytest

from app import tactile
from app.examples import example_png
from app.math_engine import QualityError
from app.vision import normalize, parse

CONTRACT = Path(__file__).resolve().parents[2] / "web" / "lib" / "lesson.ts"


def lesson_of(name: str) -> tactile.Lesson:
    return tactile.lesson_from_scene(parse(normalize(example_png(name)), "交點 3,2.png", uuid4()).scene)


def test_layout_matches_the_web_contract():
    source = CONTRACT.read_text().partition("as const")[0]
    numbers = [float(n) for n in re.findall(r"(?<![\w])\d+(?:\.\d+)?", source.partition("export const SHEET")[2].replace("DICT_4X4_50", ""))]
    comment = [0.0]  # "id 0 is top-left" in the comment
    assert numbers == [*tactile.PAGE, *tactile.PLOT, *comment, tactile.MARKER, *(v for at in tactile.MARKERS for v in at)]


@pytest.mark.parametrize("name", ["crossing", "offset", "ascending", "fractional"])
def test_sheet_can_be_located_and_measured(name):
    lesson = lesson_of(name)
    dpi = 200
    page = cv2.imdecode(np.frombuffer(tactile.sheet_png(lesson, dpi), np.uint8), cv2.IMREAD_COLOR)
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
    corners, ids, _ = detector.detectMarkers(page)
    found = {int(i): c[0].mean(axis=0) * 25.4 / dpi for i, c in zip(ids.ravel(), corners, strict=True)}
    assert sorted(found) == list(range(8))
    assert max(np.hypot(*(found[i] - np.array(tactile.MARKERS[i]))) for i in found) < 0.3
    solid = lesson.lines[0]
    dark = page.max(axis=2) < 90
    for x in np.linspace(solid.start, solid.end, 11)[1:-1]:
        sx, sy = tactile.to_sheet(lesson, x, solid.m * x + solid.b)
        column = dark[:, round(sx / 25.4 * dpi - 0.5)]
        rows = np.flatnonzero(column[round((sy - 3) / 25.4 * dpi) : round((sy + 3) / 25.4 * dpi)])
        if len(rows) < 25:  # skip places where the dashed line overlaps
            assert abs((rows.mean() + round((sy - 3) / 25.4 * dpi) + 0.5) * 25.4 / dpi - sy) < 0.3


def test_student_sheet_never_contains_the_answer():
    lesson = lesson_of("crossing")
    svg = tactile.sheet_svg(lesson)
    assert "老師核對用" not in svg and "交點" not in svg and "#c02020" not in svg
    texts = re.findall(r"<text[^>]*>([^<]*)", svg)
    ticks = [tactile._label(v) for axis in (lesson.x, lesson.y) for v in tactile._ticks(axis)]
    assert texts == ticks
    assert "老師核對用" in tactile.sheet_svg(lesson, answer_key=True)
    assert set(lesson.model_dump(by_alias=True)["lines"][0]) == {"id", "name", "m", "b", "from", "to"}


@pytest.mark.parametrize("name", ["missing-ticks", "wrong-tick"])
def test_unverified_graphs_are_refused(name):
    with pytest.raises(QualityError):
        lesson_of(name)


def test_the_blank_board_has_axes_and_markers_but_no_lines():
    lesson = tactile.Lesson.model_validate({
        "id": "board", "title": "一條往上，一條往下",
        "x": {"min": 0, "max": 6, "tick": 1}, "y": {"min": 0, "max": 4, "tick": 1},
        "lines": [{"id": "a", "name": "線 A", "m": 0.5, "b": 0.5, "from": 0, "to": 6},
                  {"id": "b", "name": "線 B", "m": -0.5, "b": 3.5, "from": 0, "to": 6}],
        "goal": {"x": 3, "y": 2},
    })
    board = tactile.sheet_svg(lesson, blank=True)
    assert 'stroke-width="2.0"' in tactile.sheet_svg(lesson)
    assert 'stroke-width="2.0"' not in board
    assert "一條往上" not in board
    # The page links to this file, so it must match what the board reader expects.
    printed = Path(__file__).resolve().parents[2] / "web/public/sheets/board.svg"
    assert not printed.exists() or printed.read_text() == board


@pytest.mark.parametrize(("top", "tick", "fits"), [(1_200_000, 600_000, True), (1_200_000, 200_000, False), (0.0006, 0.0001, False)])
def test_long_tick_numbers_are_spelled_out_or_refused(top, tick, fits):
    """Found in review: 1.2e+06 has no braille cell and crashed the upload."""
    lesson = lesson_of("crossing").model_copy(update={"x": tactile.AxisRange(min=0, max=top, tick=tick)})
    if fits:
        assert ">1200000<" in tactile.sheet_svg(lesson)
    else:
        with pytest.raises(QualityError, match="SHEET_LABEL_TOO_LONG"):
            tactile.sheet_svg(lesson)


def test_every_shipped_sheet_prints_on_one_landscape_page():
    sheets = sorted((CONTRACT.parents[1] / "public/sheets").glob("*.svg"))
    if not sheets:
        pytest.skip("No shipped sheets in this checkout.")
    assert all("@page{size:297mm 210mm;margin:0}" in sheet.read_text() for sheet in sheets)

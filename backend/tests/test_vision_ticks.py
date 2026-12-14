"""Independent pixel-level examples for compact ticks and crossing strokes."""

from uuid import uuid4

import numpy as np
import pytest
from matplotlib.font_manager import findfont
from PIL import Image, ImageDraw, ImageFont

from app import vision
from app.math_engine import answer
from app.schemas import Intent


def small_cross(origin="0", covered="-1"):
    image = Image.new("RGB", (580, 540), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(findfont("DejaVu Sans"), 16)
    draw.line((50, 260, 530, 260), fill="black", width=2)
    draw.line((290, 60, 290, 460), fill="black", width=2)
    for tick in (-6, -4, -2, -1, 1, 2, 4, 6):
        x = 290 + 40 * tick
        draw.line((x, 255, x, 265), fill="black")
        text = covered if tick == -1 else str(tick)
        draw.text((x, 272), text, fill="black", font=font, anchor="mt")
    # At small sizes a minus can run directly into the crossbar of the 4.
    draw.line((123, 280, 129, 280), fill="black")
    for tick in (-4, -2, 2, 4):
        y = 260 - 50 * tick
        draw.line((285, y, 295, y), fill="black")
        draw.text((279, y), str(tick), fill="black", font=font, anchor="rm")
    draw.text((281, 272), origin, fill="black", font=font, anchor="rt")
    # The orange stroke covers the middle of the tick at x=-1.
    draw.line((50, 360, 530, 120), fill="#e4572e", width=3)
    draw.line((50, 150, 530, 330), fill="#1769aa", width=3)
    return image


def test_touching_minus_and_partially_covered_tick_are_observed():
    scene = vision.parse(small_cross(), "compact", uuid4()).scene
    assert scene.quality.status == "ready", scene.quality.reason_codes
    for axis in (scene.axes.x, scene.axes.y):
        assert axis.independent_checks
    ticks = {tick.pixel: tick.value for tick in [*scene.axes.x.anchors, *scene.axes.x.independent_checks]}
    assert ticks[130] == -4 and ticks[250] == -1 and ticks[330] == 1 and ticks[450] == 4
    assert len(ticks) == len([e for e in scene.evidence if e.metadata.get("axis") == "x"])
    reply = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=2))
    assert reply.status == "answered" and reply.values.y == pytest.approx(1.2, abs=0.05)


@pytest.mark.parametrize(
    "kwargs,reason",
    [({"origin": "5"}, "ORIGIN_MISMATCH"), ({"covered": "-3"}, "X_NONLINEAR_AXIS")],
)
def test_conflicting_compact_label_is_not_discarded(kwargs, reason):
    scene = vision.parse(small_cross(**kwargs), "invalid", uuid4()).scene
    assert reason in scene.quality.reason_codes and not scene.supported_queries
    reply = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=2))
    assert reply.values.x is None and reply.values.y is None


def test_only_color_supported_gaps_with_two_dark_ends_can_be_repaired():
    gray = np.full((60, 80), 255, np.uint8)
    chroma = np.zeros_like(gray)
    gray[26:35, [10, 20, 30]] = 0
    gray[29:32, [10, 20, 30]] = 255
    gray[32:35, 30] = 255
    chroma[29:32, [10, 30]] = 150
    vision._restore_tick_strokes(gray, chroma, vision.CrossAxes(55, 30))
    assert gray[30, 10] == 0
    assert gray[30, 20] == gray[30, 30] == 255


def test_disagreeing_numeric_ocr_scales_require_review(monkeypatch):
    readings = iter(["5", "6", "6"])
    monkeypatch.setattr(vision, "_ocr", lambda *_: [{"text": next(readings), "conf": "62"}])
    assert vision._read_digits(np.zeros((11, 8), np.uint8)) is None


def inward_chart(extra_ink=False):
    image = Image.new("RGB", (800, 610), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(findfont("DejaVu Sans"), 14)
    draw.rectangle((100, 70, 700, 530), outline="black", width=2)
    for i in range(-3, 4):
        x = 400 + 93 * i
        draw.line((x, 530, x, 524), fill="black")
        draw.text((x, 539), f"{1.5 * i:g}", fill="black", font=font, anchor="mt")
    if extra_ink:
        draw.text((98, 539), "8", fill="black", font=font, anchor="mt")
    for i in range(-2, 3):
        y = 300 - 115 * i
        draw.line((100, y, 106, y), fill="black")
        draw.text((92, y), str(i), fill="black", font=font, anchor="rm")
    draw.line((102, 447, 698, 149), fill="#e4572e", width=3)
    draw.line((102, 150, 698, 350), fill="#1769aa", width=3)
    return image


def test_corner_crop_only_discards_duplicate_ink_from_a_centered_label():
    good = vision.parse(inward_chart(), "inward", uuid4()).scene
    assert good.quality.status == "ready"
    assert [tick.value for tick in good.axes.x.anchors] == [-4.5, 4.5]
    assert len(good.axes.x.independent_checks) == 5
    extra = vision.parse(inward_chart(extra_ink=True), "ambiguous corner", uuid4()).scene
    assert extra.quality.status != "ready" and not extra.supported_queries

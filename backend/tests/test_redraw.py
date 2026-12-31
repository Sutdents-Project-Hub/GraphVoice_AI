from functools import cache
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.redraw import Reading, verify
from app.tactile import lesson_from_scene

LEFT, TOP, STEP = 90, 40, 80  # x: 0..6, y: 4..0
LINES = ((0.5, 0.5, "#1f5fbf"), (-0.5, 3.5, "#d9531e"))


def px(x: float, y: float) -> tuple[float, float]:
    return LEFT + x * STEP, TOP + (4 - y) * STEP


@cache
def chart() -> Image.Image:
    image = Image.new("RGB", (660, 440), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=20)
    draw.line([px(0, 4), px(0, 0), px(6, 0)], fill="black", width=2)
    for x in range(7):
        cx, cy = px(x, 0)
        draw.line([(cx, cy), (cx, cy + 7)], fill="black", width=2)
        draw.text((cx, cy + 22), str(x), fill="black", font=font, anchor="mm")
    for y in range(5):
        cx, cy = px(0, y)
        draw.line([(cx - 7, cy), (cx, cy)], fill="black", width=2)
        draw.text((cx - 24, cy), str(y), fill="black", font=font, anchor="mm")
    for m, b, colour in LINES:
        draw.line([px(0, b), px(6, 6 * m + b)], fill=colour, width=4)
    return image


def at(x: float, y: float) -> dict[str, float]:
    return {"x": x / 660 * 1000, "y": y / 440 * 1000}


def reading() -> dict:
    (left, top), (right, bottom) = px(0, 4), px(6, 0)
    return {
        "plot_box": {"left": left / 0.66, "top": top / 0.44, "right": right / 0.66, "bottom": bottom / 0.44},
        "x_linear": True, "y_linear": True,
        "x_ticks": [{"value": x, **at(px(x, 0)[0], px(x, 0)[1] + 22)} for x in range(7)],
        "y_ticks": [{"value": y, **at(px(0, y)[0] - 24, px(0, y)[1])} for y in range(5)],
        "lines": [{"color_hex": c, "straight": True, "p": at(*px(0.2, 0.2 * m + b)), "q": at(*px(5.8, 5.8 * m + b))} for m, b, c in LINES],
    }


def check(raw: dict, image: Image.Image | None = None):
    return verify(image or chart(), Reading.model_validate(raw), uuid4())


def test_a_correct_reading_gives_the_measured_answer():
    verdict = check(reading())
    assert verdict.status == "verified", verdict.problems
    goal = lesson_from_scene(verdict.scene).goal
    assert (goal.x, goal.y) == pytest.approx((3, 2), abs=0.03)


def test_a_sloppy_reading_is_measured_again():
    raw = reading()
    for tick in raw["x_ticks"] + raw["y_ticks"]:
        tick["x"] += 4
        tick["y"] -= 4
    verdict = check(raw)
    assert verdict.status == "verified", verdict.problems
    goal = lesson_from_scene(verdict.scene).goal
    assert (goal.x, goal.y) == pytest.approx((3, 2), abs=0.03)


@pytest.mark.parametrize(("change", "code"), [
    (lambda raw: [tick.update(value=tick["value"] * 2) for tick in raw["x_ticks"]], "TICK_VALUE_CONFLICT"),
    (lambda raw: [tick.update(value=tick["value"] + 1) for tick in raw["y_ticks"]], "TICK_VALUE_CONFLICT"),
    (lambda raw: [raw["lines"][0][end].update(y=raw["lines"][0][end]["y"] - 60) for end in "pq"], "LINE_NOT_FOUND"),
    (lambda raw: raw["lines"].pop(), "NOT_TWO_LINES"),
    (lambda raw: raw.update(x_linear=False), "AXIS_NOT_LINEAR"),
    (lambda raw: raw.update(x_ticks=raw["x_ticks"][:2]), "TICKS_NOT_FOUND"),
])
def test_a_wrong_reading_goes_to_the_teacher(change, code):
    raw = reading()
    change(raw)
    verdict = check(raw)
    assert (verdict.status, verdict.scene, verdict.problems[0].code) == ("needs_teacher", None, code)


def test_wrong_signs_are_not_confirmed_by_their_digits():
    """Found in review: -1, 2, 5 used to pass on a picture that prints 1, 3, 5."""
    raw = reading()
    raw["x_ticks"] = [{**raw["x_ticks"][i], "value": value} for i, value in ((1, -1), (3, 2), (5, 5))]
    raw["x_ticks"][1]["y"] = 955
    assert check(raw).scene is None


def test_lines_that_stop_before_they_meet_have_no_crossing():
    image = chart().copy()
    draw = ImageDraw.Draw(image)
    draw.rectangle([(318, 188), (342, 212)], fill="white")
    assert check(reading(), image).problems[0].code == "LINE_BROKEN"
    m, b, colour = LINES[1]
    draw.line([px(0, b), px(6, 6 * m + b)], fill=colour, width=4)
    assert check(reading(), image).problems[0].code == "LINE_BROKEN"


@pytest.mark.parametrize(("ends", "colour"), [
    (((0, 2.75), (6, 2.75)), "#2e7d32"), (((0, 0.3), (6, 3.1)), "#7b1fa2"), (((0, 3.9), (6, 0.2)), "black"),
])
def test_a_line_the_model_did_not_mention_is_noticed(ends, colour):
    image = chart().copy()
    ImageDraw.Draw(image).line([px(*ends[0]), px(*ends[1])], fill=colour, width=4)
    assert check(reading(), image).problems[0].code == "UNEXPLAINED_INK"


def test_a_misprint_the_model_quietly_corrected_goes_to_the_teacher():
    image = chart().copy()
    draw = ImageDraw.Draw(image)
    cx, cy = px(4, 0)
    draw.rectangle([(cx - 15, cy + 9), (cx + 15, cy + 36)], fill="white")
    draw.text((cx, cy + 22), "7", fill="black", font=ImageFont.load_default(size=20), anchor="mm")
    assert check(reading(), image).problems[0].code == "TICK_VALUE_CONFLICT"

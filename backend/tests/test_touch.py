import io
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.examples import EXAMPLES, example_png
from app.providers import ProviderUnavailable
from app.redraw import Reading
from app.touch import read_graph
from tests.test_redraw import chart, reading

client = TestClient(main.app)


def png(image: Image.Image) -> bytes:
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def post(data: bytes, **headers: str):
    return client.post("/v1/touch/read", files={"image": ("交點是(3,2).png", data, "image/png")},
                       headers={"X-GraphVoice-Session": str(uuid4()), **headers})


def test_a_readable_graph_becomes_a_lesson_and_a_sheet():
    bodies = [post(example_png(id)).json() for id in EXAMPLES]
    ready = [body for body in bodies if body["status"] == "ready"]
    assert ready
    for body in ready:
        assert body["source"] == "local" and body["problems"] == []
        assert {"from", "to"} <= body["lesson"]["lines"][0].keys()
        assert body["sheet_svg"].startswith("<svg")


def test_an_unreadable_picture_names_the_problem_and_gives_no_lesson():
    body = post(png(Image.new("RGB", (400, 300), "white"))).json()
    assert body["status"] == "needs_teacher"
    assert "lesson" not in body and "sheet_svg" not in body
    assert body["problems"] and all(problem["message"] for problem in body["problems"])


def test_the_title_never_repeats_the_file_name():
    assert "3,2" not in post(example_png(next(iter(EXAMPLES)))).text


def test_the_outside_model_is_only_asked_with_consent(monkeypatch):
    asked = []
    capabilities = main.providers.capabilities().model_copy(update={"vision_provider": True})
    monkeypatch.setattr(main.providers, "capabilities", lambda: capabilities)

    def locate(image: bytes) -> Reading:
        asked.append(image)
        raise ProviderUnavailable("offline")

    monkeypatch.setattr(main.providers, "locate", locate)
    blank = png(Image.new("RGB", (400, 300), "white"))
    assert post(blank).json()["status"] == "needs_teacher"
    assert not asked
    assert post(blank, **{"X-GraphVoice-Use-Provider": "true"}).json()["status"] == "needs_teacher"
    assert len(asked) == 1


def test_a_nominated_reading_is_used_only_after_it_is_verified(monkeypatch):
    from app import touch

    blank = touch.parse(Image.new("RGB", (400, 300), "white"), "", uuid4())
    monkeypatch.setattr(touch, "parse", lambda *_: blank)
    good = read_graph(chart(), uuid4(), lambda _: Reading.model_validate(reading()))
    assert (good.status, good.source) == ("ready", "reader")
    assert good.lesson and (good.lesson.goal.x, good.lesson.goal.y) == pytest.approx((3, 2), abs=0.03)
    raw = reading()
    for tick in raw["x_ticks"]:
        tick["value"] *= 2
    bad = read_graph(chart(), uuid4(), lambda _: Reading.model_validate(raw))
    assert (bad.status, bad.lesson, bad.problems[0].code) == ("needs_teacher", None, "TICK_VALUE_CONFLICT")
    assert bad.problems[0].box


def test_the_board_route_accepts_a_photo_sized_request():
    response = client.post("/v1/touch/board", files={"image": ("a.png", b"0" * 200_000, "image/png")},
                           data={"x_axis": '{"min":0,"max":6,"tick":1}', "y_axis": '{"min":0,"max":4,"tick":1}'})
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA"

import json
import re
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import board
from app.vision import MAX_IMAGE_BYTES

X = {"min": -2, "max": 8, "tick": 2}
Y = {"min": -1, "max": 6, "tick": 1}
A = ((10, 110), (200, 34))
B = ((10, 34), (200, 110))


def photo(
    a=A, b=B, *, hidden=(), blur=0.0, darkness=1.0, curve=False,
    move_marker=False, perspective=False, occlude=False, finger=None, glare=False, mirror=False,
):
    """Independent fixture, laid out from literal dimensions and measured endpoints."""
    p = 3
    rgb = np.full((210 * p, 297 * p, 3), 238, dtype=np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for label, (x, y) in enumerate(
        [(14, 14), (148.5, 14), (283, 14), (283, 105), (283, 196), (148.5, 196), (14, 196), (14, 105)]
    ):
        if label in hidden:
            continue
        x = round((x - 8) * p)
        y = round((y - 8 + (22 if move_marker and label == 1 else 0)) * p)
        rgb[y:y + 48, x:x + 48] = cv2.aruco.generateImageMarker(dictionary, label, 48)[:, :, None]
    for number, (ends, color) in enumerate(((a, (205, 38, 48)), (b, (37, 74, 210)))):
        if ends is not None:
            t = np.linspace(0, 1, 160)
            points = np.asarray(ends[0]) + t[:, None] * (np.asarray(ends[1]) - ends[0])
            if curve and number == 0:
                points[:, 1] += 13 * np.sin(2 * np.pi * t)
            vertices = np.rint((points + [42, 28]) * p).astype(np.int32)
            cv2.polylines(rgb, [vertices], False, color, 9, cv2.LINE_AA)
            if occlude:
                cv2.circle(rgb, tuple(vertices[46]), 16, (175, 135, 111), -1, cv2.LINE_AA)
    if finger is not None:
        # A finger pinning the red rope, pointing along it.
        (start, end), (skin, reach, thick, aside) = np.asarray(a, dtype=float), finger
        way = (end - start) / np.linalg.norm(end - start)
        shift = aside * np.array([-way[1], way[0]]) + [42, 28]
        tip, knuckle = ((q + shift) * p for q in (end - 2 * way, end + reach * way))
        for color, width in ((skin, thick), ((230, 200, 190), 1))[:1 + glare]:
            cv2.line(rgb, tuple(np.rint(tip).astype(int)), tuple(np.rint(knuckle).astype(int)), color, width * p, cv2.LINE_AA)
    if mirror:
        rgb = rgb[:, ::-1].copy()
    if perspective:
        geometry = cv2.getPerspectiveTransform(
            np.float32([[0, 0], [890, 0], [890, 629], [0, 629]]),
            np.float32([[173, 97], [965, 10], [987, 655], [62, 610]]),
        )
        rgb = cv2.warpPerspective(rgb, geometry, (1040, 700), borderValue=(112, 123, 133))
        rgb = np.rot90(rgb).copy()
    if blur:
        rgb = cv2.GaussianBlur(rgb, (0, 0), blur)
    rgb = (rgb * darkness).astype(np.uint8)
    ok, png = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    assert ok
    return png.tobytes()


def test_sheet_matches_typescript():
    path = Path(__file__).resolve().parents[2] / "web/lib/lesson.ts"
    if not path.exists():
        pytest.skip("No TypeScript sheet contract in this checkout.")
    sheet = path.read_text(encoding="utf-8").split("export const SHEET =", 1)[1].split("as const", 1)[0]
    sheet = re.sub(r"//[^\n]*", "", sheet)
    sheet = re.sub(r"(\w+)\s*:", r'"\1":', sheet)
    sheet = re.sub(r",\s*([}\]])", r"\1", sheet)
    values = json.loads(sheet)
    assert values == {
        "width": board.SHEET_WIDTH_MM, "height": board.SHEET_HEIGHT_MM,
        "plot": {"left": board.PLOT_LEFT_MM, "top": board.PLOT_TOP_MM,
                 "width": board.PLOT_WIDTH_MM, "height": board.PLOT_HEIGHT_MM},
        "marker": {"size": board.MARKER_SIZE_MM, "at": [list(at) for at in board.MARKER_CENTERS_MM]},
    }
    assert board.MARKER_DICTIONARY == cv2.aruco.DICT_4X4_50


def test_photo_to_lesson_with_projective_warp_and_four_markers():
    result = board.read_board(photo(hidden=(1, 3, 4, 7), perspective=True, occlude=True), X, Y)
    assert result.lesson is not None, result
    lesson = result.lesson
    assert lesson.goal.x == pytest.approx(3.0, abs=0.1)
    assert lesson.goal.y == pytest.approx(2.4, abs=0.08)
    assert result.residuals_mm is not None and max(result.residuals_mm) < 1
    assert 0 < result.intersection_shift_mm < board.MAX_INTERSECTION_SHIFT_MM
    for line, m, b in zip(lesson.lines, (0.42, -0.42), (1.14, 3.66), strict=True):
        assert line.m == pytest.approx(m, abs=0.02)
        assert line.b == pytest.approx(b, abs=0.08)
        assert line.from_ == pytest.approx(-2 + 10 / 21, abs=0.13)
        assert line.to == pytest.approx(-2 + 200 / 21, abs=0.13)
    summary = board.spoken_summary(result)
    assert summary == "從左往右，紅繩向上、藍繩向下，在兩繩都看得見的最左側藍繩比紅繩高。"
    assert not re.search(r"[0-9]|交點", summary)


@pytest.mark.parametrize(("options", "reason"), [
    ({"hidden": (0, 1, 2, 3, 4)}, "MARKERS_INSUFFICIENT"),
    ({"hidden": (2, 3, 4, 5), "move_marker": True}, "MARKER_GEOMETRY"),
    ({"b": None}, "LINE_MISSING"),
    ({"a": ((20, 65), (46, 45))}, "LINE_SHORT"),
    ({"a": ((100, 15), (104, 125))}, "LINE_VERTICAL"),
    ({"curve": True}, "LINE_CURVED"),
    ({"a": ((10, 55), (200, 75)), "b": ((10, 59), (200, 79))}, "INTERSECTION_UNSTABLE"),
    ({"a": ((0, 84), (190, 19)), "b": ((0, 82), (190, 125))}, "INTERSECTION_EDGE"),
    ({"a": ((10, 100), (200, 110)), "b": ((10, 20), (200, 80))}, "INTERSECTION_OUTSIDE"),
    ({"a": ((10, 110), (85, 80))}, "INTERSECTION_OUTSIDE"),
    # The red rope stops short of the crossing; the finger holding it must not extend it.
    *(({"a": ((10, 110), (95, 76)), "finger": (skin, reach, thick, aside)}, "INTERSECTION_OUTSIDE")
      for skin in ((190, 140, 110), (205, 150, 120), (150, 95, 70)) for reach in (30, 60)
      for thick in (9, 14) for aside in (-5, 0, 5)),
    *(({"a": ((10, 110), (95, 76)), "finger": ((190, 140, 110), 30, thick, 0), "glare": True}, "INTERSECTION_OUTSIDE")
      for thick in (9, 14)),
    ({"mirror": True}, "IMAGE_MIRRORED"),
    ({"darkness": 0.17}, "IMAGE_DARK"),
    ({"blur": 2.8}, "IMAGE_BLURRY"),
])
def test_rejection_photo(options, reason):
    result = board.read_board(photo(**options), X, Y)
    assert result.lesson is None
    assert result.reason == reason
    assert result.message == board.MESSAGES[reason]


def test_endpoint_sensitivity_refuses_an_interior_crossing():
    # Both segments cross at (105, 70) and the angle clears the nominal angle floor.
    a = ((10, 64), (200, 76))
    b = ((10, 76), (200, 64))
    result = board.read_board(photo(a=a, b=b), X, Y)
    assert result.reason == "INTERSECTION_UNSTABLE"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(board.router)
    with TestClient(app) as test_client:
        yield test_client


def _upload(client, data, x=X, y=Y):
    return client.post("/v1/touch/board", files={"image": ("board.png", data, "image/png")},
                       data={"x_axis": json.dumps(x), "y_axis": json.dumps(y)})


def test_multipart_entrypoint(client):
    response = _upload(client, photo())
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert set(result) == {"lesson", "residuals_mm", "intersection_shift_mm", "spoken_summary"}
    lesson = result["lesson"]
    assert set(lesson) == {"id", "title", "x", "y", "lines", "goal"}
    assert set(lesson["lines"][0]) == {"id", "name", "m", "b", "from", "to"}
    assert lesson["goal"] == {"kind": "intersection", "x": pytest.approx(3, abs=0.1),
                              "y": pytest.approx(2.4, abs=0.08)}


def test_multipart_refusal_and_validation(client):
    response = _upload(client, photo(b=None))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error == {"code": "LINE_MISSING", "message": board.MESSAGES["LINE_MISSING"],
                     "request_id": error["request_id"], "retryable": False}
    assert _upload(client, b"not a PNG").json()["error"]["code"] == "UNSUPPORTED_MEDIA"
    assert _upload(client, b"", y={"min": 1, "max": 1, "tick": 1}).json()["error"]["code"] == "INVALID_INPUT"
    response = client.post("/v1/touch/board", headers={"content-type": "multipart/form-data; boundary=a"},
                           content=b'--a\r\nContent-Disposition: form-data; name="image"\r\n')
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_multipart_bounds_and_in_memory_files(client, monkeypatch):
    import starlette.formparsers

    create = starlette.formparsers.SpooledTemporaryFile

    class NoDiskFile(create):
        def rollover(self):
            pytest.fail("Board uploads must stay in memory")

    monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", NoDiskFile)
    # A valid PNG with a trailer crosses Starlette's default rollover threshold.
    assert _upload(client, photo() + bytes(1024 * 1024)).status_code == 200
    too_large = _upload(client, bytes(MAX_IMAGE_BYTES + 1))
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "IMAGE_TOO_LARGE"
    response = _upload(client, bytes(MAX_IMAGE_BYTES + 65_536))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    response = client.post(
        "/v1/touch/board", headers={"content-type": "multipart/form-data; boundary=a"},
        content=iter([b'--a\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\n\r\n',
                      bytes(MAX_IMAGE_BYTES + 65_536)]),
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"

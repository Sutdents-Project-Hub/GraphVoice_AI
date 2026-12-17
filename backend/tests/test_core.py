from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import ImageDraw
from pydantic import ValidationError

from app.config import DEFAULT_CONFIG
from app.examples import example_png
from app.exploration import trace_points
from app.intent import understand
from app.main import app
from app.math_engine import QualityError, answer, calibrate, estimate_from_pixels
from app.schemas import Axes, Box, Estimate, Intent, Point, Quality, Scene, Series, Size, Tick, Versions
from app.vision import normalize, parse


def ticks(values: list[tuple[float, float]]) -> list[Tick]:
    return [Tick(pixel=pixel, value=value, evidence_id=str(i)) for i, (pixel, value) in enumerate(values)]


def test_reported_tick_limits_follow_calibration_config():
    config = replace(DEFAULT_CONFIG, tick_residual=0.07)
    scene = parse(normalize(example_png("crossing")), "test", uuid4(), config).scene
    limits = scene.quality.threshold_results["tick_residual_limits"]
    for axis in (scene.axes.x, scene.axes.y):
        assert limits[axis.label] == pytest.approx(axis.main_tick * config.tick_residual)
    rejected = {}
    with pytest.raises(QualityError, match="TICK_RESIDUAL"):
        calibrate(ticks([(0, 0), (50, 5.4), (100, 10)]), (0, 100), "x", config, residual_limits=rejected)
    assert rejected["x"] == pytest.approx(0.35)


def test_parse_and_calibration_requires_independent_evidence():
    x = calibrate(ticks([(80, 10), (280, 15), (480, 20)]), (80, 480), "x")
    y = calibrate(ticks([(40, 10), (240, 5), (440, 0)]), (40, 440), "y")
    assert x.mapping and y.mapping
    assert x.mapping.value(320) == 16
    assert y.mapping.value(240) == 5
    assert x.independent_checks[0].residual == 0
    with pytest.raises(QualityError, match="TICK_RESIDUAL"):
        calibrate(ticks([(80, 10), (280, 18), (480, 20)]), (80, 480), "x")
    with pytest.raises(QualityError, match="INSUFFICIENT_ANCHORS"):
        calibrate(ticks([(80, 10), (480, 20)]), (80, 480), "x")
    with pytest.raises(ValidationError):
        Intent(intent="read_y", series_ids=["series_a"], x=float("nan"))


def known_scene(first: Estimate, second: Estimate) -> Scene:
    x = calibrate(ticks([(80, 0), (280, 5), (480, 10)]), (80, 480), "x")
    y = calibrate(ticks([(40, 10), (240, 5), (440, 0)]), (40, 440), "y")
    lines = [
        Series(
            id=id,
            display_name=label,
            color_hex=color,
            estimate=estimate,
            visible_x_intervals=[(0, 10)],
            pixel_endpoints=(
                Point(x=80, y=440 - 40 * estimate.at(0)),
                Point(x=480, y=440 - 40 * estimate.at(10)),
            ),
            fit_residual_px=0,
            error_px=1,
            point_count=401,
            evidence_ids=[],
        )
        for id, label, color, estimate in [
            ("series_a", "線 A", "#e4572e", first),
            ("series_b", "線 B", "#1769aa", second),
        ]
    ]
    return Scene(
        session_id=uuid4(),
        title="手算檢核",
        image_sha256="0" * 64,
        plot_box_px=Box(left=80, right=480, top=40, bottom=440),
        image_size=Size(width=520, height=480),
        axes=Axes(x=x, y=y),
        series=lines,
        quality=Quality(status="ready"),
        versions=Versions(config_hash=DEFAULT_CONFIG.fingerprint),
    )


def test_trace_stays_on_one_segment_and_uses_the_question_engine():
    scene = known_scene(Estimate(m=0.5, b=2), Estimate(m=-0.5, b=7))
    points = trace_points(scene)
    assert len(points) == 11
    assert points[5].x == 5 and points[5].status == "uncertain"
    assert points[5].comparison and points[5].comparison.higher is None
    for point in points:
        question = understand(f"x = {point.x} 時，哪條線比較高？", scene, None)
        assert point.comparison == answer(scene, question).comparison
    split = scene.series[0].model_copy(update={"visible_x_intervals": [(0, 2), (4, 10)]})
    assert [p.x for p in trace_points(scene.model_copy(update={"series": [split, scene.series[1]]}))] == [
        4.5 + i / 2 for i in range(11)
    ]
    assert trace_points(scene.model_copy(update={"quality": Quality(status="needs_review")})) == []


def test_trace_route_is_read_only_and_session_bound():
    from app.main import store

    headers = {"X-GraphVoice-Session": str(uuid4())}
    with TestClient(app, headers=headers) as client:
        response = client.post("/v1/scenes", files={"image": ("graph.png", example_png("crossing"))})
        scene = Scene.model_validate(response.json()["scene"])
        path = f"/v1/scenes/{scene.scene_id}"
        entry = store.get(scene.scene_id, scene.session_id)
        assert entry
        result = client.post(path + "/questions", json={"text": "線 A 在 x = 1 時的 y？"}).json()
        trace = client.get(path + "/trace")
        assert trace.status_code == 200 and len(trace.json()) == 11
        assert trace.headers["cache-control"] == "no-store"
        assert len(entry.results) == 1
        follow = client.post(path + "/questions", json={
            "text": "另一條呢？", "previous_result_id": result["result_id"]
        }).json()
        assert follow["status"] == "answered" and follow["values"]["series_id"] == "series_b"
        assert client.get(path + "/trace", headers={"X-GraphVoice-Session": str(uuid4())}).status_code == 404
        assert client.delete(path).status_code == 204
        assert client.get(path + "/trace").status_code == 404


def test_exact_intersection_read_y_and_context():
    scene = known_scene(Estimate(m=0.5, b=2), Estimate(m=-0.5, b=8))
    a = answer(scene, understand("這兩條線在哪裡相交？", scene, None))
    assert a.status == "answered"
    assert (a.values.x, a.values.y) == (6, 5)
    assert a.sensitivity and a.sensitivity.x_range[0] < 6 < a.sensitivity.x_range[1]
    assert answer(scene, understand("那個點的 y 呢？", scene, a), a).values.y == 5
    first = answer(scene, understand("A 線在 x 等於二點五，y 是多少？", scene, None))
    assert first.values.y == 3.25
    assert answer(scene, understand("另一條呢？", scene, first), first).values.y == 6.75
    assert answer(scene, understand("線 A 在負二點五時？", scene, first)).status == "out_of_domain"
    assert understand("第二個交點？", scene, a).intent == "unsupported"
    assert understand("上面那條線？", scene, a).intent == "clarify"
    assert understand("另一條呢？", scene, None).intent == "clarify"


def test_crossing_scope_and_sensitivity_are_distinct():
    near = known_scene(Estimate(m=0.5, b=2), Estimate(m=0.49, b=2.06))
    query = understand("交點在哪？", near, None)
    result = answer(near, query)
    assert result.status == "uncertain" and result.values.x is None and result.values.y is None
    ungated = answer(near, query, config=replace(DEFAULT_CONFIG, verify_sensitivity=False))
    assert ungated.values.x == pytest.approx(6)
    outside = known_scene(Estimate(m=0.5, b=1), Estimate(m=0.15, b=6))
    assert answer(outside, understand("交點在哪？", outside, None)).status == "no_visible_intersection"
    shifted = Estimate(m=0.49, b=2.085)
    assert (shifted.b - 2) / (0.5 - shifted.m) == pytest.approx(8.5)
    mx, my = near.axes.x.mapping, near.axes.y.mapping
    assert mx and my
    assert estimate_from_pixels((80, 360), (480, 160), mx, my).m == pytest.approx(0.5)


def test_disjoint_visible_intervals_protect_hidden_crossing_and_boundary_reads():
    scene = known_scene(Estimate(m=0.5, b=2), Estimate(m=-0.5, b=8))
    first, second = scene.series
    first = first.model_copy(update={"visible_x_intervals": [(0, 5), (7, 10)]})
    scene = scene.model_copy(update={"series": [first, second]})
    crossing = answer(scene, understand("交點在哪？", scene, None))
    assert crossing.status == "uncertain"
    assert crossing.values.x is None and crossing.values.y is None and crossing.sensitivity is None
    boundary = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=5))
    assert boundary.status == "uncertain" and boundary.values.y is None
    inside = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=4))
    assert inside.status == "answered" and inside.values.y == 4


def test_api_upload_query_evidence_correction_delete_and_isolation():
    with TestClient(app) as client:
        session = {"X-GraphVoice-Session": str(uuid4())}
        another = {"X-GraphVoice-Session": str(uuid4())}
        draw = client.get("/v1/examples/crossing")
        assert draw.headers["Content-Type"] == "image/png"
        uploaded = client.post(
            "/v1/scenes", headers=session, files={"image": ("input.png", draw.content, "image/png")}
        )
        assert uploaded.status_code == 200, uploaded.text
        parent = uploaded.json()["scene"]
        assert parent["quality"]["status"] == "ready"
        assert len(parent["axes"]["x"]["independent_checks"]) >= 1
        route = f"/v1/scenes/{parent['scene_id']}"
        assert client.get(route, headers=another).status_code == 404
        assert client.get(route + "/evidence/mask-1", headers=session).content.startswith(b"\x89PNG")
        assert client.get(route + "/evidence/image", headers=another).status_code == 404
        q = client.post(route + "/questions", headers=session, json={"text": "兩線交點是？"})
        assert q.json()["status"] == "answered"
        assert q.json()["values"]["x"] == pytest.approx(0.36, abs=0.1)
        assert q.json()["source_mode"] == "image_only"
        x, y = parent["axes"]["x"], parent["axes"]["y"]
        manual = {
            "plot_box_px": parent["plot_box_px"],
            "x_ticks": [{k: t[k] for k in ("pixel", "value")} for t in x["anchors"]],
            "y_ticks": [{k: t[k] for k in ("pixel", "value")} for t in y["anchors"]],
            "series": [
                {"display_name": f"教師 {i}", "points": s["pixel_endpoints"], "color_hex": s["color_hex"]}
                for i, s in enumerate(parent["series"])
            ],
            "reason": "依照原圖核對兩個刻度與兩條線",
            "confirmed": True,
        }
        prepared = client.post(route + "/corrections", json=manual, headers=session)
        assert prepared.status_code == 200, prepared.text
        child = prepared.json()["scene"]
        assert child["input_mode"] == "teacher_prepared" and child["parent_scene_id"] == parent["scene_id"]
        assert "TEACHER_TWO_ANCHORS" in child["quality"]["reason_codes"] and child["corrections"]
        child_route = f"/v1/scenes/{child['scene_id']}"
        assert (
            client.post(
                child_route + "/questions",
                headers=session,
                json={
                    "text": "那個點的 y 呢？",
                    "previous_result_id": q.json()["result_id"],
                },
            ).json()["status"]
            == "needs_clarification"
        )
        assert client.delete(child_route, headers=session).status_code == 204
        assert client.get(route, headers=session).status_code == 404
        assert client.get(child_route, headers=session).status_code == 404
        assert client.delete(child_route, headers=session).status_code == 204


def test_invalid_upload_refusal_origin_and_limits():
    with TestClient(app) as client:
        session = {"X-GraphVoice-Session": str(uuid4())}
        invalid = client.post(
            "/v1/scenes", headers=session, files={"image": ("bad.png", b"bad", "image/png")}
        )
        assert invalid.status_code == 415 and invalid.json()["error"]["code"] == "UNSUPPORTED_MEDIA"
        forbidden = client.get("/healthz", headers={"Origin": "https://example.com"})
        assert forbidden.status_code == 403
        too_large = client.post("/v1/scenes", headers=session | {"Content-Length": str(11 * 1024 * 1024)})
        assert too_large.status_code == 413
        invalid_audio = client.post(
            "/v1/transcriptions", headers=session, files={"audio": ("x.wav", b"bad", "audio/wav")}
        )
        assert invalid_audio.status_code == 400
        declined = client.post(
            "/v1/scenes",
            headers=session,
            files={"image": ("missing.png", example_png("missing-ticks"), "image/png")},
        )
        scene = declined.json()["scene"]
        assert scene["quality"]["status"] == "needs_review"
        q = client.post(f"/v1/scenes/{scene['scene_id']}/questions", headers=session, json={"text": "求交點"})
        assert q.json()["status"] == "needs_review" and q.json()["values"]["x"] is None


def test_wrong_tick_example_is_refused_by_third_tick_check():
    scene = parse(normalize(example_png("wrong-tick")), "wrong-tick.png", uuid4()).scene
    assert scene.quality.status == "needs_review"
    assert "X_TICK_RESIDUAL" in scene.quality.reason_codes


def test_new_jpeg_export_not_the_built_in_image():
    image = normalize(example_png("offset"))
    draw = ImageDraw.Draw(image)
    draw.text((95, 35), "Graph Voice - new export", fill="#142532")
    target = BytesIO()
    image.save(target, format="JPEG", quality=96)
    scene = parse(normalize(target.getvalue()), "new.jpg", uuid4()).scene
    assert scene.quality.status == "ready"
    assert scene.axes.x.domain and scene.axes.x.domain[0] == pytest.approx(4, abs=0.05)
    assert scene.axes.y.domain and scene.axes.y.domain[-1] == pytest.approx(18, abs=0.05)

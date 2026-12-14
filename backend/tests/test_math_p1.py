from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import DEFAULT_CONFIG
from app.intent import understand
from app.main import app
from app.math_engine import answer, calibrate
from app.schemas import Axes, Box, Estimate, Intent, Point, Quality, Scene, Series, Size, Tick, Versions


def scene_with_lines(first=(0.5, 2), second=(-0.5, 8), *, domain=(-5, 10), ydomain=(-5, 10)):
    def axis(low, high, start, end, label):
        return calibrate(
            [
                Tick(pixel=p, value=v, evidence_id=f"{label}-{i}")
                for i, (p, v) in enumerate(
                    [
                        (start, low),
                        ((start + end) / 2, (low + high) / 2),
                        (end, high),
                    ]
                )
            ],
            (min(start, end), max(start, end)),
            label,
        )

    xaxis = axis(*domain, 80, 680, "x")
    yaxis = axis(*ydomain, 640, 40, "y")
    mx, my = xaxis.mapping, yaxis.mapping
    assert mx and my
    lines = []
    for index, (m, b) in enumerate((first, second)):
        estimate = Estimate(m=m, b=b)
        # Endpoints represent only the supported visible line segment.
        low, high = domain
        if m:
            ybounds = sorted(((ydomain[0] - b) / m, (ydomain[1] - b) / m))
            low, high = max(low, ybounds[0]), min(high, ybounds[1])
        lines.append(
            Series(
                id=("series_a", "series_b")[index],
                display_name=("線 A", "線 B")[index],
                color_hex=("#e4572e", "#1769aa")[index],
                estimate=estimate,
                visible_x_intervals=[(low, high)],
                pixel_endpoints=tuple(
                    Point(x=(x - mx.b) / mx.a, y=(estimate.at(x) - my.b) / my.a) for x in (low, high)
                ),
                fit_residual_px=0,
                error_px=1,
                point_count=401,
                evidence_ids=[],
            )
        )
    return Scene(
        session_id=uuid4(),
        image_sha256="0" * 64,
        title="獨立手算驗證",
        plot_box_px=Box(left=80, right=680, top=40, bottom=640),
        image_size=Size(width=760, height=700),
        axes=Axes(x=xaxis, y=yaxis),
        series=lines,
        quality=Quality(status="ready"),
        versions=Versions(config_hash=DEFAULT_CONFIG.fingerprint),
    )


def query(scene, text):
    return answer(scene, understand(text, scene, None))


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("x = 2 時，哪條線比較高？差多少？", "compare_at_x"),
        ("x等於負二點五時哪條線比較高？", "compare_at_x"),
        ("哪條線比較陡？", "compare_slope"),
        ("那條線比較抖。", "compare_slope"),  # 本機 Whisper 對「陡」的同音轉寫
        ("哪條線上升比較快？", "compare_slope"),
        ("線 A 和 y 軸的交點在哪？", "axis_intercept"),
        ("線 B 的 x 軸截距？", "axis_intercept"),
    ],
)
def test_new_intents(text, kind):
    assert understand(text, scene_with_lines(), None).intent == kind


def test_grouped_x_values_are_not_truncated():
    scene = scene_with_lines()
    prompt = "x = 1,000.25 時，哪條線比較高？"
    intent = understand(prompt, scene, None)
    assert intent.x == 1000.25
    assert query(scene, prompt).status == "out_of_domain"
    assert understand("x = 1,00 時，哪條線比較高？", scene, None).intent == "clarify"


def test_read_y_rejects_wide_sensitivity_and_preserves_ablation():
    scene = scene_with_lines()
    first, second = scene.series
    scene = scene.model_copy(update={"series": [first.model_copy(update={"error_px": 60}), second]})
    intent = understand("線 A 在 x=2 時，y 是多少？", scene, None)
    result = answer(scene, intent)
    assert result.status == "uncertain" and result.values.x is result.values.y is None
    assert result.sensitivity and result.sensitivity.perturbations == 64
    low, high = result.sensitivity.y_range
    assert high - low == pytest.approx(3.075)
    assert scene.axes.y.main_tick * DEFAULT_CONFIG.sensitivity_fraction == 1.5
    assert answer(scene, intent, config=replace(DEFAULT_CONFIG, verify_sensitivity=False)).values.y == 3


def test_read_y_exact_threshold_uses_configured_tick_fraction():
    # 600 px cover 150 units. With 29 px line error and 1 px axis error,
    # the total span is 2 * 30 * 0.25 = 15, exactly 20% of a 75-unit tick.
    scene = scene_with_lines(first=(0, 0), domain=(-75, 75), ydomain=(-75, 75))
    first, second = scene.series
    scene = scene.model_copy(update={"series": [first.model_copy(update={"error_px": 29}), second]})
    intent = understand("線 A 在 x=0 時？", scene, None)
    exact = answer(scene, intent)
    assert exact.status == "answered" and exact.sensitivity.y_range == (-7.5, 7.5)
    strict = answer(scene, intent, config=replace(DEFAULT_CONFIG, sensitivity_fraction=0.19))
    assert strict.status == "uncertain" and strict.values.y is None


def test_read_y_visible_x_endpoints_and_perturbed_y_outside_frame():
    scene = scene_with_lines()
    assert query(scene, "A 線在 x=-5 時？").values.y == -0.5
    assert query(scene, "A 線在 x=10 時？").values.y == 7
    assert query(scene, "B 線在 x=-5 時？").status == "out_of_domain"
    boundary = query(scene, "B 線在 x=-4 時？")
    assert boundary.status == "uncertain" and boundary.values.y is None
    low, high = boundary.sensitivity.y_range
    assert low < 10 < high and high - low < scene.axes.y.main_tick * DEFAULT_CONFIG.sensitivity_fraction


def test_intent_ambiguity_and_strict_schema():
    scene = scene_with_lines()
    for text in (
        "哪條線比較高？",
        "x=2 和 x=3 時哪條線比較高？",
        "和 y 軸的交點？",
        "線 A 的截距？",
        "線 A 和 x 軸及 y 軸的交點？",
    ):
        assert understand(text, scene, None).intent == "clarify"
    assert understand("哪條線斜率比較大？", scene, None).slope_mode == "increase"
    assert understand("把線延伸到 x=50 比較高低", scene, None).intent == "unsupported"
    for fields in (
        {"intent": "compare_at_x", "series_ids": ["series_a", "series_b"]},
        {"intent": "compare_slope", "series_ids": ["series_a", "series_a"]},
        {"intent": "axis_intercept", "series_ids": ["series_a"]},
        {"intent": "axis_intercept", "series_ids": ["series_a", "series_b"], "component": "x"},
    ):
        with pytest.raises(ValidationError):
            Intent(**fields)


def test_comparison_values_difference_and_negative_decimal():
    scene = scene_with_lines()
    result = query(scene, "x = -2.5 時，哪條線比較高？差多少？")
    assert result.status == "answered"
    comparison = result.comparison
    assert comparison and comparison.metric == "y" and comparison.x == -2.5
    assert [line.value for line in comparison.series] == [0.75, 9.25]
    assert comparison.higher == "series_b" and comparison.difference == 8.5
    assert (
        comparison.difference_range and comparison.difference_range[0] < 8.5 < comparison.difference_range[1]
    )
    for item in comparison.series:
        assert item.range[0] < item.value < item.range[1]
    assert result.values.x is None and result.values.y is None
    assert query(scene, "x=2 時哪條線比較高？").model_dump(exclude={"result_id", "timing_ms"}) == query(
        scene, "x=2 時哪條線比較高？"
    ).model_dump(exclude={"result_id", "timing_ms"})


def test_comparison_overlap_retains_only_independently_valid_values():
    scene = scene_with_lines()
    result = query(scene, "x=6 時哪條線比較高？")
    assert result.status == "uncertain" and result.comparison
    assert [line.value for line in result.comparison.series] == [5, 5]
    assert result.comparison.higher is None
    assert result.comparison.difference is None and result.comparison.difference_range is None
    assert result.values.x is None and result.values.y is None
    assert "無法可靠判斷高低" in result.display_text
    # A wide individual uncertainty must not release apparently useful sample numbers.
    bad = scene.model_copy(
        update={"series": [scene.series[0].model_copy(update={"error_px": 60}), scene.series[1]]}
    )
    result = query(bad, "x=2 時哪條線比較高？")
    assert result.status == "uncertain" and result.comparison is None


def test_comparison_only_in_common_visible_domain_and_valid_y():
    scene = scene_with_lines()
    for text in ("x=-6 時哪條線比較高？", "x=-4.5 時哪條線比較高？"):
        result = query(scene, text)
        assert result.status == "out_of_domain" and result.comparison is None
    missing_support = scene.series[0].model_copy(update={"visible_x_intervals": [(-5, 1), (3, 10)]})
    gap = scene.model_copy(update={"series": [missing_support, scene.series[1]]})
    assert query(gap, "x=2 時哪條線比較高？").status == "out_of_domain"
    boundary_support = scene.series[0].model_copy(update={"visible_x_intervals": [(2, 10)]})
    boundary_scene = scene.model_copy(update={"series": [boundary_support, scene.series[1]]})
    boundary = query(boundary_scene, "x=2 時哪條線比較高？")
    assert boundary.status == "uncertain" and boundary.comparison is None
    # A nominal point at y=10 whose perturbations leave the image is not a safe readout.
    assert query(scene, "x=-4 時哪條線比較高？").comparison is None
    assert (
        query(
            scene.model_copy(update={"quality": Quality(status="needs_review")}), "x=2 時哪條線比較高？"
        ).status
        == "needs_review"
    )


def test_slope_steepness_is_distinct_from_signed_increase():
    scene = scene_with_lines(first=(-1.1, 3), second=(0.4, 2), domain=(-3, 5))
    steepness = query(scene, "哪條線比較陡？")
    increase = query(scene, "哪條線上升比較快？")
    assert steepness.status == increase.status == "answered"
    assert steepness.comparison and increase.comparison
    assert steepness.comparison.higher == "series_a" and steepness.comparison.slope_mode == "steepness"
    assert steepness.comparison.difference == pytest.approx(0.7)
    assert increase.comparison.higher == "series_b" and increase.comparison.slope_mode == "increase"
    assert increase.comparison.difference == pytest.approx(1.5)
    assert [line.direction for line in steepness.comparison.series] == ["falling", "rising"]
    assert query(scene, "哪條線斜率比較大？").comparison.higher == "series_b"
    equal = query(scene_with_lines(first=(0.5, 2), second=(-0.5, 4)), "哪條線比較陡？")
    assert equal.status == "uncertain" and equal.comparison and equal.comparison.higher is None


def test_axis_intercepts_visible_outside_horizontal_and_boundary():
    scene = scene_with_lines()
    y = query(scene, "線 A 和 y 軸交點在哪？")
    x = query(scene, "線 A 和 x 軸交點在哪？")
    assert y.status == x.status == "answered"
    assert (y.values.x, y.values.y) == (0, 2)
    assert (x.values.x, x.values.y) == (-4, 0)
    assert x.sensitivity and x.sensitivity.x_range[0] < -4 < x.sensitivity.x_range[1]
    outside = query(scene_with_lines(domain=(1, 10)), "線 A 和 y 軸交點？")
    assert outside.status == "no_visible_intersection" and outside.values.x is None
    unsupported_axis = query(scene_with_lines(ydomain=(1, 10)), "線 A 和 x 軸交點？")
    assert unsupported_axis.status == "no_visible_intersection"
    for intercept in (0, 0.005):
        horizontal = query(scene_with_lines(first=(0, intercept)), "線 A 和 x 軸交點？")
        assert horizontal.status == "uncertain" and horizontal.values.x is None
    horizontal_above = query(scene_with_lines(first=(0, 2)), "線 A 和 x 軸交點？")
    assert horizontal_above.status == "no_visible_intersection"
    boundary = query(scene_with_lines(first=(0.5, 2.5)), "線 A 和 x 軸交點？")
    assert boundary.status == "uncertain" and boundary.values.x is None
    no_support = scene.model_copy(
        update={
            "series": [scene.series[0].model_copy(update={"visible_x_intervals": [(1, 10)]}), scene.series[1]]
        }
    )
    assert query(no_support, "線 A 和 y 軸交點？").status == "no_visible_intersection"


def test_new_features_never_bypass_sensitivity_when_ablation_disables_old_gate():
    scene = scene_with_lines(first=(0, 0))
    intent = understand("線 A 和 x 軸交點？", scene, None)
    assert (
        answer(scene, intent, config=replace(DEFAULT_CONFIG, verify_sensitivity=False)).status == "uncertain"
    )


def test_real_questions_route_new_math_and_p0_regression():
    with TestClient(app) as client:
        headers = {"X-GraphVoice-Session": str(uuid4())}
        image = client.get("/v1/examples/crossing").content
        uploaded = client.post(
            "/v1/scenes", headers=headers, files={"image": ("graph.png", image, "image/png")}
        )
        scene = uploaded.json()["scene"]
        assert scene["quality"]["status"] == "ready"
        route = f"/v1/scenes/{scene['scene_id']}/questions"
        for text, kind in (
            ("x=2 時哪條線比較高？", "compare_at_x"),
            ("哪條線上升比較快？", "compare_slope"),
            ("線 A 和 y 軸交點？", "axis_intercept"),
            ("兩線交點？", "intersection"),
            ("線 A 在 x=2 時 y 是多少？", "read_y"),
        ):
            response = client.post(route, headers=headers, json={"text": text})
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["intent"]["intent"] == kind
            assert result["status"] == "answered", result
            if kind.startswith("compare_"):
                assert result["comparison"] and all(value is None for value in result["values"].values())

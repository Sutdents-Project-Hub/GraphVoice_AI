"""Image-only regressions for the expanded, conservative local parser."""

from io import BytesIO
from uuid import uuid4

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.config import DEFAULT_CONFIG
from app.math_engine import QualityError, answer
from app.schemas import Intent
from app.vision import locate, parse


def chart(
    frame="l_axis", direction="out", labels=("A", "B"), inside=False,
    colors=("#e4572e", "#1769aa"), wrong_tick=False, same_color=False, alpha=1.0, compact=False,
    occlusion=None, cross_origin=None, cross_x_ticks=None, cross_bad_tick=False, missing_spine=None,
):
    fig, ax = plt.subplots(figsize=(6.4, 4.8) if compact else (8.4, 6.3), dpi=100 if compact else 120)
    fig.subplots_adjust(left=0.15, bottom=0.15, right=0.80, top=0.92)
    ax.set_xlim(-6, 6)
    ax.set_ylim(-6, 6)
    ticks = [-6, -4, -2, 0, 2, 4, 6]
    ax.set_xticks(ticks)
    ax.set_yticks(ticks)
    ax.tick_params(labelsize=11 if compact else 12, direction=direction, length=3.5 if compact else 5)
    if compact:
        ax.set_xlabel("x")
        ax.set_ylabel("y")
    for side in ax.spines.values():
        side.set_linewidth(1.35)
    if frame == "l_axis":
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    if frame == "cross":
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_position("zero")
        ax.spines["bottom"].set_position("zero")
        ax.spines["left"].set_zorder(1.9)
        ax.spines["bottom"].set_zorder(1.9)
        if missing_spine:
            ax.spines[missing_spine].set_visible(False)
        ax.grid(True, color="0.85", linestyle="--")
        cross_x_ticks = cross_x_ticks or ticks
        tick_labels = [str(tick) if tick else "" for tick in cross_x_ticks]
        if cross_bad_tick:
            tick_labels[1] = "-5"
        ax.set_xticks(cross_x_ticks, tick_labels)
        ax.set_yticks(ticks, [str(tick) if tick else "" for tick in ticks])
        if cross_origin is not None:
            ax.annotate(cross_origin, (0, 0), xytext=(-7, -6), textcoords="offset points",
                        ha="right", va="top", fontsize=12)
        ax.plot(6, 0, marker=">", color="black", clip_on=False)
        ax.plot(0, 6, marker="^", color="black", clip_on=False)
        ax.annotate("a", (-6, -3), xytext=(-10, 0), textcoords="offset points",
                    ha="right", color=colors[0], annotation_clip=False)
        fig.text(0.02, 0.35, "x-axis", color=colors[1], fontsize=17)
    ax.plot(
        [-6, 6], [5.55, -2.85] if occlusion else [-3, 3],
        color=colors[0], lw=2.5, label=labels[0], alpha=alpha,
    )
    ax.plot(
        [-6, 6], [4, -2], color=colors[0] if same_color else colors[1],
        lw=2.5, label=labels[1], alpha=alpha,
    )
    if wrong_tick:
        ax.set_xticklabels(["-6", "-4", "-2", "1", "2", "4", "6"])
    if occlusion:
        ax.legend(
            loc="upper left", frameon=True, framealpha=1.0, fontsize=12,
            edgecolor="#aaaaaa" if occlusion != "unframed" else "none", facecolor="white",
        )
        if occlusion == "extra_gap":
            ax.axvspan(0.25, 0.75, color="white", zorder=4)
    elif inside:
        ax.legend(loc="upper left", frameon=False, fontsize=12)
    else:
        ax.legend(loc="center left", bbox_to_anchor=(1.03, 0.5), frameon=False, fontsize=12)
    data = BytesIO()
    fig.savefig(data, format="png")
    plt.close(fig)
    data.seek(0)
    return Image.open(data).convert("RGB")


@pytest.mark.parametrize(
    "frame,direction,labels,inside,colors",
    [
        ("rectangle", "out", ("A", "B"), False, ("#e4572e", "#1769aa")),
        ("l_axis", "in", ("L1", "L2"), True, ("#25417d", "#7f3292")),
        ("l_axis", "inout", ("f", "g"), False, ("#698c9b", "#a47e69")),
        ("l_axis", "out", ("A", "B"), True, ("#e4572e", "#1769aa")),
        ("l_axis", "out", ("A", "B"), False, ("#ad315a", "#008c9e")),
    ],
)
def test_styles_keep_independent_calibration_and_pixel_color_identity(frame, direction, labels, inside, colors):
    scene = parse(chart(frame, direction, labels, inside, colors), "independent render", uuid4()).scene
    assert scene.quality.status == "ready", scene.quality.reason_codes
    assert scene.parser_version == "2.2.0"
    assert next(e for e in scene.evidence if e.id == "plot").metadata["frame_type"] == frame
    assert all(len(axis.independent_checks) >= 1 for axis in (scene.axes.x, scene.axes.y))
    # The muted f has higher hue than g. Labels must follow actual stroke colors.
    by_name = {s.display_name: s for s in scene.series}
    assert set(by_name) == set(labels)
    assert all(s.name_status == "confirmed" for s in scene.series)
    assert by_name[labels[0]].estimate.m == pytest.approx(0.5, abs=0.015)
    assert by_name[labels[1]].estimate.m == pytest.approx(-0.5, abs=0.015)
    assert by_name[labels[1]].estimate.b == pytest.approx(1.0, abs=0.03)
    if labels in (("A", "B"), ("L1", "L2")):
        assert by_name[labels[0]].id == "series_a" and by_name[labels[1]].id == "series_b"
    assert {e.metadata["location"] for e in scene.evidence if e.kind == "legend"} == {
        "inside" if inside else "outside"
    }


@pytest.mark.parametrize("kwargs", [{"wrong_tick": True}, {"same_color": True}, {"alpha": 0.3}])
def test_expanded_styles_do_not_bypass_refusal(kwargs):
    scene = parse(chart(**kwargs), "invalid", uuid4()).scene
    assert scene.quality.status != "ready"
    assert not scene.supported_queries
    if kwargs.get("wrong_tick"):
        assert "X_TICK_RESIDUAL" in scene.quality.reason_codes


def test_ambiguous_internal_legend_is_not_removed_to_force_a_line_fit():
    scene = parse(chart(labels=("unknown", "B"), inside=True), "untrusted label", uuid4()).scene
    assert scene.quality.status != "ready"
    assert not scene.supported_queries


def test_confirmed_legend_preserves_visible_line_segments():
    scene = parse(chart(occlusion="boxed"), "legend covers the first line", uuid4()).scene
    assert scene.quality.status == "ready", scene.quality.reason_codes
    assert all(len(axis.independent_checks) >= 1 for axis in (scene.axes.x, scene.axes.y))
    first, second = scene.series
    assert (first.display_name, second.display_name) == ("A", "B")
    (_, left_end), (right_start, _) = first.visible_x_intervals
    assert len(second.visible_x_intervals) == 1
    visible = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=3))
    assert visible.status == "answered"
    assert visible.values.y == pytest.approx(-0.75, abs=0.04)
    hidden = answer(scene, Intent(intent="read_y", series_ids=["series_a"], x=(left_end + right_start) / 2))
    assert hidden.status == "out_of_domain" and hidden.values.y is None and hidden.values.x is None


@pytest.mark.parametrize("occlusion", ["unframed", "extra_gap"])
def test_unexplained_gap_still_requires_review(occlusion):
    scene = parse(chart(occlusion=occlusion), "unverified gap", uuid4()).scene
    assert scene.quality.status == "needs_review"
    assert "DISCONTINUOUS_SERIES" in scene.quality.reason_codes
    assert not scene.supported_queries


def test_ambiguous_y1_ocr_is_not_coerced_from_a_letter_to_a_number():
    scene = parse(chart(frame="rectangle", direction="in", labels=("y1", "y2")), "ambiguous", uuid4()).scene
    assert scene.quality.status == "ready"
    assert scene.series[0].display_name == "線 A" and scene.series[0].name_status == "temporary"
    assert scene.series[1].display_name == "y2" and scene.series[1].name_status == "confirmed"


def test_small_plot_short_ticks_and_nearby_axis_titles():
    scene = parse(chart(compact=True, direction="inout"), "640 pixel chart", uuid4()).scene
    assert scene.quality.status == "ready", scene.quality.reason_codes
    assert scene.axes.x.domain and scene.axes.x.domain == pytest.approx((-6, 6), abs=0.05)
    assert scene.axes.y.domain and scene.axes.y.domain == pytest.approx((-6, 6), abs=0.05)


@pytest.mark.parametrize("origin", [None, "0"])
def test_cross_axes_use_observed_ticks_and_visible_strokes(origin):
    scene = parse(chart(frame="cross", direction="inout", cross_origin=origin), "interior axes", uuid4()).scene
    assert scene.quality.status == "ready", scene.quality.reason_codes
    plot = next(item for item in scene.evidence if item.id == "plot")
    assert plot.metadata["frame_type"] == "cross"
    x, y = plot.metadata["crossing_px"]
    for axis, pixel in ((scene.axes.x, x), (scene.axes.y, y)):
        assert axis.mapping and axis.independent_checks
        assert axis.anchors[0].value * axis.anchors[1].value < 0
        assert axis.mapping.value(pixel) == pytest.approx(0, abs=0.04)
    cross = answer(scene, Intent(intent="intersection", series_ids=["series_a", "series_b"]))
    assert cross.status == "answered"
    assert (cross.values.x, cross.values.y) == pytest.approx((1, 0.5), abs=0.04)
    read = answer(scene, Intent(intent="read_y", series_ids=["series_b"], x=-2))
    assert read.status == "answered"
    assert read.values.y == pytest.approx(2, abs=0.07)
    hidden = answer(scene, Intent(intent="read_y", series_ids=["series_b"], x=6.5))
    assert hidden.status == "out_of_domain" and hidden.values.y is None


@pytest.mark.parametrize(
    "kwargs,reason",
    [({"cross_origin": "3"}, "ORIGIN_MISMATCH"), ({"wrong_tick": True}, "ORIGIN_MISMATCH"),
     ({"cross_bad_tick": True}, "X_TICK_RESIDUAL"),
     ({"cross_x_ticks": [-6, 6]}, "UNSUPPORTED_GRAPH"),
     ({"missing_spine": "left"}, "UNSUPPORTED_GRAPH")],
)
def test_cross_axes_refuse_incomplete_or_contradictory_evidence(kwargs, reason):
    scene = parse(chart(frame="cross", direction="inout", **kwargs), "uncertain axes", uuid4()).scene
    assert scene.quality.status != "ready"
    assert reason in scene.quality.reason_codes
    reply = answer(scene, Intent(intent="intersection", series_ids=["series_a", "series_b"]))
    assert reply.values.x is None and reply.values.y is None


@pytest.mark.parametrize(
    "frames",
    [
        [((80, 60, 960, 900), "l_axis"), ((280, 220, 820, 760), "rectangle")],
        [((80, 60, 960, 900), "rectangle"), ((280, 220, 820, 760), "l_axis")],
        [((80, 100, 600, 900), "rectangle"), ((850, 120, 1450, 850), "l_axis")],
        [((80, 100, 600, 900), "rectangle"), ((850, 120, 1450, 850), "cross")],
    ],
    ids=["L_with_rectangular_inset", "rectangle_with_L_inset", "adjacent_rectangle_and_L",
         "adjacent_rectangle_and_cross"],
)
def test_distinct_large_mixed_frames_are_rejected_before_any_scale_can_be_selected(frames):
    # Independent hand-drawn geometry, without research generator fixtures or
    # evaluator truth. Every frame independently exceeds the P0 minimum size.
    image = Image.new("RGB", (1600, 1050), "white")
    draw = ImageDraw.Draw(image)
    for (left, top, right, bottom), kind in frames:
        if kind == "cross":
            x, y = (left + right) // 2, (top + bottom) // 2
            draw.line([(left, y), (right, y)], fill="black", width=3)
            draw.line([(x, top), (x, bottom)], fill="black", width=3)
            continue
        draw.line([(left, top), (left, bottom), (right, bottom)], fill="black", width=3)
        if kind == "rectangle":
            draw.line([(left, top), (right, top), (right, bottom)], fill="black", width=3)
    with pytest.raises(QualityError, match="MULTIPLE_PLOT_FRAMES"):
        locate(np.asarray(image), DEFAULT_CONFIG)
    parsed = parse(image, "multiple independent coordinate plots", uuid4()).scene
    assert parsed.quality.status == "rejected"
    assert parsed.quality.reason_codes == ["MULTIPLE_PLOT_FRAMES"]
    assert parsed.plot_box_px is None and not parsed.series and not parsed.supported_queries

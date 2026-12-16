from itertools import pairwise, product
from math import ceil, isclose, isfinite, log10
from statistics import median
from time import perf_counter
from typing import Any, Literal

from .config import DEFAULT_CONFIG, ParserConfig
from .schemas import (
    Axis,
    Check,
    Comparison,
    ComparisonSeries,
    Estimate,
    Intent,
    Interval,
    Mapping,
    Result,
    Scene,
    Sensitivity,
    Series,
    Status,
    Tick,
    Values,
)


class QualityError(ValueError):
    pass



def _name(line: Any) -> str:
    """Series name followed by a space when it ends in a Latin letter or digit."""
    name = str(line.display_name)
    return f"{name} " if name[-1:].isascii() and name[-1:].isalnum() else name

def calibrate(
    ticks: list[Tick],
    bounds: tuple[float, float],
    axis: str,
    config: ParserConfig = DEFAULT_CONFIG,
    *,
    teacher: bool = False,
    residual_limits: dict[str, float] | None = None,
) -> Axis:
    ticks = sorted(ticks, key=lambda tick: tick.pixel)
    need_checks = config.verify_third and not teacher
    if len(ticks) < (3 if need_checks else 2):
        raise QualityError("INSUFFICIENT_ANCHORS")
    first, last = ticks[0], ticks[-1]
    distance = last.pixel - first.pixel
    if distance < (bounds[1] - bounds[0]) * config.anchor_span:
        raise QualityError("LOW_ANCHOR_SPAN")
    values = [t.value for t in ticks]
    if any(abs(value) > 1e9 for value in values):
        raise QualityError("UNSUPPORTED_SCALE")
    slope = (last.value - first.value) / distance
    if (axis == "x" and slope <= 0) or (axis == "y" and slope >= 0):
        raise QualityError("NONLINEAR_AXIS")
    mapping = Mapping(a=slope, b=first.value - slope * first.pixel)
    intervals = [abs(b.value - a.value) for a, b in pairwise(ticks)]
    typical_distance = median(b.pixel - a.pixel for a, b in pairwise(ticks))
    if typical_distance <= 1:
        raise QualityError("NONLINEAR_AXIS")
    tick_step = abs(slope) * typical_distance
    if tick_step < 1e-9:
        raise QualityError("UNSUPPORTED_SCALE")
    checks = [
        Check(**tick.model_dump(), residual=tick.value - mapping.value(tick.pixel)) for tick in ticks[1:-1]
    ]
    if config.verify_third:
        if any((b.value - a.value) * slope <= 0 or b.pixel - a.pixel <= 1 for a, b in pairwise(ticks)):
            raise QualityError("NONLINEAR_AXIS")
        limit = tick_step * config.tick_residual
        if checks and residual_limits is not None:
            residual_limits[axis] = limit
        if any(abs(check.residual) > limit for check in checks):
            raise QualityError("TICK_RESIDUAL")
    error_px = max(1.0, max((abs(check.residual / slope) for check in checks), default=0.0))
    ends = sorted(mapping.value(p) for p in bounds)
    return Axis(
        scale="linear",
        label=axis,
        anchors=[first, last],
        independent_checks=checks,
        mapping=mapping,
        main_tick=median(intervals) if teacher and len(ticks) == 2 else tick_step,
        domain=(ends[0], ends[1]),
        error_px=error_px if config.verify_third else 1.0,
    )


def estimate_from_pixels(
    p: tuple[float, float], q: tuple[float, float], mx: Mapping, my: Mapping
) -> Estimate:
    x1, x2 = mx.value(p[0]), mx.value(q[0])
    y1, y2 = my.value(p[1]), my.value(q[1])
    slope = (y2 - y1) / (x2 - x1)
    return Estimate(m=slope, b=y1 - slope * x1)


def _within(value: float, interval: Interval, epsilon: float = 0) -> bool:
    return interval[0] - epsilon <= value <= interval[1] + epsilon


def _visible(x: float, series: Series, epsilon: float = 0) -> bool:
    return any(_within(x, domain, epsilon) for domain in series.visible_x_intervals)


def _cross(first: Estimate, second: Estimate) -> tuple[float, float] | None:
    gap = first.m - second.m
    if isclose(first.m, second.m, rel_tol=1e-13, abs_tol=1e-15):
        return None
    x = (second.b - first.b) / gap
    y = first.at(x)
    if not isfinite(x) or not isfinite(y) or not isclose(y, second.at(x), rel_tol=1e-8, abs_tol=1e-8):
        return None
    return x, y


def _perturbed(axis: Axis) -> list[Mapping]:
    first, last = axis.anchors
    maps = []
    for lo, hi in product((-axis.error_px, axis.error_px), repeat=2):
        pixel = first.pixel + lo
        a = (last.value - first.value) / (last.pixel + hi - pixel)
        maps.append(Mapping(a=a, b=first.value - a * pixel))
    return maps


def _lines(series: Series, mx: Mapping, my: Mapping) -> list[Estimate]:
    p, q = series.pixel_endpoints
    width = series.error_px
    return [
        estimate_from_pixels((p.x, p.y + lo), (q.x, q.y + hi), mx, my)
        for lo, hi in product((-width, width), repeat=2)
    ]


def describe_number(value: float, places: int) -> str:
    rounded = round(value, places)
    return f"{rounded or 0:.{places}f}".rstrip("0").rstrip(".") if places else f"{rounded or 0:.0f}"


def _places(tick: float, extent: float) -> int:
    pixel_and_rounding = max(tick / 100, extent / 2, 1e-8)
    return max(0, min(8, ceil(-log10(pixel_and_rounding))))


def _range(values: list[float]) -> Interval:
    return min(values), max(values)


def _samples(series: Series, xaxis: Axis, yaxis: Axis) -> list[Estimate]:
    return [series.estimate] + [
        line
        for mx, my in product(_perturbed(xaxis), _perturbed(yaxis))
        for line in _lines(series, mx, my)
    ]


def _magnitude_range(interval: Interval) -> Interval:
    low, high = interval
    return (0 if low <= 0 <= high else min(abs(low), abs(high)), max(abs(low), abs(high)))


def _perturbed_visible(x: float, series: Series, original: Mapping, perturbed: Mapping) -> bool:
    intervals = [
        sorted(perturbed.value((value - original.b) / original.a) for value in interval)
        for interval in series.visible_x_intervals
    ]
    return any(low <= x <= high for low, high in intervals)


def answer(
    scene: Scene,
    intent: Intent,
    previous: Result | None = None,
    config: ParserConfig = DEFAULT_CONFIG,
) -> Result:
    started = perf_counter()

    def respond(
        state: Status,
        message: str,
        *,
        code: str | None = None,
        values: Values | None = None,
        sensitivity: Sensitivity | None = None,
        precision: dict[str, int] | None = None,
        speech: str | None = None,
        comparison: Comparison | None = None,
    ) -> Result:
        return Result(
            scene_id=scene.scene_id,
            intent=intent,
            status=state,
            display_text=message,
            speech_text=speech or message.replace("-", "負"),
            values=values or Values(),
            sensitivity=sensitivity,
            comparison=comparison,
            precision=precision or {},
            reason_codes=[code] if code else [],
            evidence_ids=[item.id for item in scene.evidence],
            source_mode=scene.input_mode,
            timing_ms=(perf_counter() - started) * 1000,
        )

    if scene.quality.status != "ready":
        return respond(
            "needs_review", "這張圖的證據不足。請換一張清晰圖，或使用教師核對。", code="NEEDS_REVIEW"
        )
    if intent.intent == "clarify":
        return respond(
            "needs_clarification",
            intent.clarification_question or "請說明要查哪一條線和哪個 x。",
            code="AMBIGUOUS_INTENT",
        )
    if intent.intent == "unsupported":
        return respond(
            "unsupported",
            "目前可以介紹圖形、查指定 x 的 y、比較兩線高低或斜率，以及查圖內交點與軸交點。",
            code="UNSUPPORTED_QUERY",
        )

    xaxis, yaxis = scene.axes.x, scene.axes.y
    if not (
        xaxis.domain
        and yaxis.domain
        and xaxis.mapping
        and yaxis.mapping
        and xaxis.main_tick
        and yaxis.main_tick
        and len(scene.series) == 2
    ):
        return respond("needs_review", "座標軸或線條資料不足。", code="NEEDS_REVIEW")
    xdomain, ydomain = xaxis.domain, yaxis.domain
    xtick, ytick = xaxis.main_tick, yaxis.main_tick
    series_by_id = {line.id: line for line in scene.series}

    if intent.intent in {"overview", "list_series"}:
        labels = "、".join(
            f"{line.display_name}（{
                '近乎水平'
                if abs(line.estimate.m) * (xdomain[1] - xdomain[0]) < 0.02 * (ydomain[1] - ydomain[0])
                else '向右上升'
                if line.estimate.m > 0
                else '向右下降'
            }）"
            for line in scene.series
        )
        text = f"圖中有 {labels}。"
        if intent.intent == "overview":
            x_summary = " 到 ".join(describe_number(v, _places(xtick, 0)) for v in xdomain)
            y_summary = " 到 ".join(describe_number(v, _places(ytick, 0)) for v in ydomain)
            mode = "教師核對" if scene.input_mode == "teacher_prepared" else "自動解析"
            text += f"{mode}。圖框的 x 約為 {x_summary}，y 約為 {y_summary}。可查交點或指定 x 的 y。"
        return respond("answered", text)
    if intent.intent == "last_result_component":
        component = intent.component
        if previous and previous.scene_id == scene.scene_id and previous.status == "answered" and component:
            value = getattr(previous.values, component)
            if value is not None:
                text = f"上一個結果的 {component} 約為 {describe_number(value, previous.precision.get(component, 2))}。"
                result_values = Values(**{component: value})
                return respond(
                    "answered",
                    text,
                    values=result_values,
                    precision=previous.precision,
                    sensitivity=previous.sensitivity,
                )
        return respond("needs_clarification", "請先查詢這張圖的交點或線上座標。", code="MISSING_CONTEXT")

    if intent.intent == "read_y":
        x = intent.x
        line = series_by_id.get(intent.series_ids[0])
        if line is None or x is None:
            return respond("needs_clarification", "請確認系列名稱與 x。", code="AMBIGUOUS_INTENT")
        y = line.estimate.at(x)
        xepsilon = abs(xaxis.mapping.a) * 0.51
        yepsilon = abs(yaxis.mapping.a) * 0.51
        if (
            not _within(x, xdomain, xepsilon)
            or not _visible(x, line, xepsilon)
            or not _within(y, ydomain, yepsilon)
        ):
            places = _places(xtick, 0)
            areas = "、".join(
                f"{describe_number(lo, places)} 到 {describe_number(hi, places)}"
                for lo, hi in line.visible_x_intervals
            )
            return respond(
                "out_of_domain", f"{line.display_name} 的可查 x 約為 {areas}。", code="OUTSIDE_VISIBLE_DOMAIN"
            )
        if config.verify_sensitivity and len(line.visible_x_intervals) > 1 and not all(
            _perturbed_visible(x, line, xaxis.mapping, mapping) for mapping in _perturbed(xaxis)
        ):
            return respond(
                "uncertain", "指定位置接近可見線段邊界，像素誤差會影響是否可查。", code="OUTSIDE_VISIBLE_DOMAIN"
            )
        ys = [candidate.at(x) for candidate in _samples(line, xaxis, yaxis)]
        if not all(isfinite(value) for value in ys):
            return respond("uncertain", "無法可靠估算 y，請核對線條與刻度。", code="UNSTABLE_READ_Y")
        ymin, ymax = _range(ys)
        sensitivity = Sensitivity(y_range=(ymin, ymax), perturbations=len(ys) - 1)
        if config.verify_sensitivity and (
            not _within(ymin, ydomain)
            or not _within(ymax, ydomain)
            or ymax - ymin > ytick * config.sensitivity_fraction
        ):
            return respond(
                "uncertain", "像素誤差使 y 的估計範圍過大或超出圖框，請核對線條與刻度。",
                code="UNSTABLE_READ_Y", sensitivity=sensitivity,
            )
        yp = _places(ytick, ymax - ymin)
        xp = max(0, min(8, len(f"{x:.8f}".rstrip("0").partition(".")[2])))
        text = f"{_name(line)}在 x 等於 {describe_number(x, xp)} 時，y 約為 {describe_number(y, yp)}。"
        return respond(
            "answered",
            text,
            values=Values(x=x, y=y, series_id=line.id),
            sensitivity=sensitivity,
            precision={"x": xp, "y": yp},
        )

    if intent.intent == "axis_intercept":
        line = series_by_id.get(intent.series_ids[0])
        axis = intent.component
        if line is None or axis is None:
            return respond("needs_clarification", "請指定一條線與 x 軸或 y 軸。", code="AMBIGUOUS_INTENT")
        intercept_line = line
        none_text = f"圖內可見範圍未見 {_name(line)}與 {axis} 軸相交。"
        if not _within(0, ydomain if axis == "x" else xdomain):
            return respond("no_visible_intersection", none_text, code="OUTSIDE_VISIBLE_DOMAIN")

        def axis_point(estimate: Estimate) -> tuple[float, float] | None:
            if axis == "y":
                return 0, estimate.b
            if isclose(estimate.m, 0, abs_tol=1e-15):
                return None
            x = -estimate.b / estimate.m
            return (x, 0) if isfinite(x) else None

        def axis_classify(estimate: Estimate, pad_x: float = 0, pad_y: float = 0) -> str:
            point = axis_point(estimate)
            if point is None:
                return "unstable" if isclose(estimate.b, 0, abs_tol=1e-15) else "outside"
            x, y = point
            return (
                "inside"
                if _within(x, xdomain, pad_x) and _visible(x, intercept_line, pad_x) and _within(y, ydomain, pad_y)
                else "outside"
            )

        candidates = _samples(line, xaxis, yaxis)
        classifications = {axis_classify(candidate) for candidate in candidates}
        for candidate in candidates:
            if axis_classify(candidate, abs(xaxis.mapping.a), abs(yaxis.mapping.a)) != axis_classify(candidate):
                classifications.add("boundary")
        if classifications == {"outside"}:
            return respond("no_visible_intersection", none_text, code="OUTSIDE_VISIBLE_DOMAIN")
        points = [point for candidate in candidates if (point := axis_point(candidate)) is not None]
        xr = _range([point[0] for point in points]) if points else None
        yr = _range([point[1] for point in points]) if points else None
        sensitivity = Sensitivity(x_range=xr, y_range=yr, perturbations=len(candidates) - 1)
        original = axis_point(line.estimate)
        if (
            classifications != {"inside"} or not original or not xr or not yr
            or xr[1] - xr[0] > xtick * config.sensitivity_fraction
            or yr[1] - yr[0] > ytick * config.sensitivity_fraction
        ):
            return respond(
                "uncertain", "像素位置的微小變動會影響軸交點，無法可靠估算。",
                sensitivity=sensitivity, code="UNSTABLE_AXIS_INTERCEPT",
            )
        xp, yp = _places(xtick, xr[1] - xr[0]), _places(ytick, yr[1] - yr[0])
        x, y = original
        text = (f"{_name(line)}與 {axis} 軸的圖內交點約在 x 等於 {describe_number(x, xp)}，"
                f"y 等於 {describe_number(y, yp)}。")
        return respond(
            "answered", text, values=Values(x=x, y=y, series_id=line.id),
            sensitivity=sensitivity, precision={"x": xp, "y": yp},
        )

    selected = [series_by_id.get(key) for key in intent.series_ids]
    first, second = selected
    if first is None or second is None:
        return respond("needs_clarification", "請確認要比較的兩條線。", code="AMBIGUOUS_INTENT")
    if intent.intent in {"compare_at_x", "compare_slope"}:
        x = intent.x
        at_x = intent.intent == "compare_at_x"
        if at_x and (
            x is None or not _within(x, xdomain) or not _visible(x, first) or not _visible(x, second)
        ):
            return respond(
                "out_of_domain", "指定的 x 不在兩條線共同可查的可見範圍。", code="OUTSIDE_VISIBLE_DOMAIN"
            )
        records = []
        comparison_ranges = []
        comparison_values = []
        comparison_places = []
        for line in (first, second):
            if at_x and x is not None and not all(
                _perturbed_visible(x, line, xaxis.mapping, mapping) for mapping in _perturbed(xaxis)
            ):
                return respond(
                    "uncertain", "指定位置接近可見線段邊界，像素誤差會影響是否可查。", code="UNSTABLE_COMPARISON"
                )
            candidates = _samples(line, xaxis, yaxis)
            samples = [candidate.at(x) if at_x and x is not None else candidate.m for candidate in candidates]
            low, high = _range(samples)
            span = high - low
            # A comparison never releases individual values that fail their own domain/error gate.
            scale = 1 if at_x else xdomain[1] - xdomain[0]
            if (
                not all(isfinite(value) for value in samples)
                or span * scale > ytick * config.sensitivity_fraction
                or (at_x and (not _within(low, ydomain) or not _within(high, ydomain)))
            ):
                return respond(
                    "uncertain", "圖像誤差或可見範圍不足，無法可靠比較這兩條線。", code="UNSTABLE_COMPARISON"
                )
            value = line.estimate.at(x) if at_x and x is not None else line.estimate.m
            near_horizontal = 0.02 * (ydomain[1] - ydomain[0]) / (xdomain[1] - xdomain[0])
            direction: Literal["rising", "falling", "horizontal", "uncertain"] = (
                "horizontal" if max(abs(low), abs(high)) < near_horizontal
                else "rising" if low > 0 else "falling" if high < 0 else "uncertain"
            )
            records.append(ComparisonSeries(
                series_id=line.id, value=value, range=(low, high), direction=None if at_x else direction,
            ))
            magnitude = not at_x and intent.slope_mode == "steepness"
            comparison_ranges.append(_magnitude_range((low, high)) if magnitude else (low, high))
            comparison_values.append(abs(value) if magnitude else value)
            comparison_places.append(_places(ytick if at_x else ytick / scale, span))
        left, right = comparison_ranges
        higher_index = 0 if left[0] > right[1] else 1 if right[0] > left[1] else None
        difference = None
        difference_range = None
        if higher_index is not None:
            lower_index = 1 - higher_index
            hi, lo = comparison_ranges[higher_index], comparison_ranges[lower_index]
            difference = comparison_values[higher_index] - comparison_values[lower_index]
            difference_range = (hi[0] - lo[1], hi[1] - lo[0])
        comparison = Comparison(
            metric="y" if at_x else "slope", slope_mode=None if at_x else intent.slope_mode,
            x=x if at_x else None, series=(records[0], records[1]),
            higher=(first, second)[higher_index].id if higher_index is not None else None,
            difference=difference, difference_range=difference_range,
        )
        if at_x:
            assert x is not None
            xp = max(0, min(8, len(f"{x:.8f}".rstrip("0").partition(".")[2])))
            text = f"x 等於 {describe_number(x, xp)} 時，"
            text += "，".join(
                f"{_name(line)}的 y 約為 {describe_number(record.value, digits)}"
                for line, record, digits in zip((first, second), records, comparison_places, strict=True)
            ) + "。"
        else:
            direction_labels = {"rising": "向右上升", "falling": "向右下降", "horizontal": "近乎水平", "uncertain": "方向不確定"}
            text = "；".join(
                f"{_name(line)}斜率約為 {describe_number(record.value, digits)}，{direction_labels[record.direction or 'uncertain']}"
                for line, record, digits in zip((first, second), records, comparison_places, strict=True)
            ) + "。"
        if higher_index is None:
            text += "兩線非常接近，無法可靠判斷高低。" if at_x else "兩線斜率的擾動範圍重疊，無法可靠判斷比較結果。"
            return respond("uncertain", text, comparison=comparison, code="OVERLAPPING_COMPARISON")
        higher = (first, second)[higher_index]
        relation = "較高" if at_x else "較陡" if intent.slope_mode == "steepness" else "斜率較大"
        assert difference is not None and difference_range is not None
        dp = _places(ytick if at_x else ytick / (xdomain[1] - xdomain[0]),
                     difference_range[1] - difference_range[0])
        text += f"{_name(higher)}{relation}，差約 {describe_number(difference, dp)}。"
        return respond("answered", text, comparison=comparison)

    common = [
        (max(a, c), min(b, d))
        for (a, b), (c, d) in product(first.visible_x_intervals, second.visible_x_intervals)
        if max(a, c) <= min(b, d)
    ]
    none_text = "兩條線共同可見的範圍內沒有找到交點。"
    has_hidden_span = any(len(line.visible_x_intervals) > 1 for line in (first, second))
    if not common and not has_hidden_span:
        return respond("no_visible_intersection", none_text, code="NO_OVERLAP")
    extents = [
        (min(lo for lo, _ in intervals), max(hi for _, hi in intervals))
        for line in (first, second)
        if (intervals := line.visible_x_intervals)
    ]

    def classify(point: tuple[float, float] | None, pad_x: float = 0, pad_y: float = 0) -> str:
        if point is None:
            return "unstable"
        x, y = point
        if not _within(y, ydomain, pad_y):
            return "outside"
        if any(_within(x, area, pad_x) for area in common):
            return "inside"
        if has_hidden_span and len(extents) == 2 and all(_within(x, area) for area in extents):
            return "occluded"
        return "outside"

    original = _cross(first.estimate, second.estimate)
    status = classify(original)
    points = [original] if original else []
    classifications = {status}
    if config.verify_sensitivity:
        for mx, my in product(_perturbed(xaxis), _perturbed(yaxis)):
            for f, g in product(_lines(first, mx, my), _lines(second, mx, my)):
                point = _cross(f, g)
                tested = classify(point)
                classifications.add(tested)
                if point and tested == "inside":
                    points.append(point)
                if point and classify(point, abs(mx.a), abs(my.a)) != tested:
                    classifications.add("boundary")
    if classifications == {"outside"}:
        return respond("no_visible_intersection", none_text, code="OUTSIDE_VISIBLE_DOMAIN")
    if "occluded" in classifications:
        return respond("uncertain", "交點可能落在線段遮擋處，無法從圖中確認。", code="UNSTABLE_INTERSECTION")
    xr = _range([point[0] for point in points]) if points else None
    yr = _range([point[1] for point in points]) if points else None
    sensitivity = Sensitivity(x_range=xr, y_range=yr, perturbations=256 if config.verify_sensitivity else 0)
    if (
        classifications != {"inside"}
        or not original
        or not xr
        or not yr
        or (
            config.verify_sensitivity
            and (
                xr[1] - xr[0] > xtick * config.sensitivity_fraction
                or yr[1] - yr[0] > ytick * config.sensitivity_fraction
            )
        )
    ):
        return respond(
            "uncertain",
            "像素位置的微小變動會影響交點，這張圖無法可靠估算交點。",
            sensitivity=sensitivity,
            code="UNSTABLE_INTERSECTION",
        )
    xp, yp = _places(xtick, xr[1] - xr[0]), _places(ytick, yr[1] - yr[0])
    x, y = original
    text = f"圖內交點約在 x 等於 {describe_number(x, xp)}，y 等於 {describe_number(y, yp)}。"
    return respond(
        "answered", text, values=Values(x=x, y=y), sensitivity=sensitivity, precision={"x": xp, "y": yp}
    )

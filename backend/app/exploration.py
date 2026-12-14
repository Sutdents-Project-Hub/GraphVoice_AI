"""Sample one continuous shared span without creating conversation turns."""

from itertools import product
from math import ceil, log10

from .math_engine import answer
from .schemas import Intent, Scene, TracePoint


def trace_points(scene: Scene) -> list[TracePoint]:
    if scene.quality.status != "ready" or len(scene.series) != 2:
        return []
    first, second = scene.series
    shared = [
        (max(a, c), min(b, d))
        for (a, b), (c, d) in product(first.visible_x_intervals, second.visible_x_intervals)
        if max(a, c) < min(b, d)
    ]
    if not shared:
        return []
    left, right = max(shared, key=lambda pair: pair[1] - pair[0])
    # Eleven positions, leaving a step on either side to avoid uncertain endpoints.
    step = (right - left) / 12
    if step < 1e-8:
        return []
    digits = min(8, max(2, 1 + ceil(-log10(step))))
    xs = [round(left + i * step, digits) for i in range(1, 12)]
    if not left < xs[0] or not xs[-1] < right or len(set(xs)) != len(xs):
        return []
    points = []
    for x in xs:
        intent = Intent(intent="compare_at_x", series_ids=[first.id, second.id], x=x)
        result = answer(scene, intent)
        points.append(TracePoint(
            x=x, status=result.status, display_text=result.display_text, comparison=result.comparison
        ))
    return points

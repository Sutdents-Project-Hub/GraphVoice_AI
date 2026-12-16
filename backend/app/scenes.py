from collections import OrderedDict
from dataclasses import dataclass, field
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from .config import DEFAULT_CONFIG
from .math_engine import QualityError, calibrate, estimate_from_pixels
from .schemas import Axes, Correction, Evidence, Quality, Result, Series, TeacherInput, Tick
from .vision import IDS, QUERIES, Parsed


@dataclass
class Entry:
    parsed: Parsed
    family: UUID
    expires: float
    results: OrderedDict[UUID, Result] = field(default_factory=OrderedDict)


class SceneStore:
    def __init__(self, ttl: int = 1800, capacity: int = 16, max_bytes: int = 64 * 1024 * 1024) -> None:
        self.ttl = ttl
        self.capacity = capacity
        self.max_bytes = max_bytes
        self.entries: OrderedDict[UUID, Entry] = OrderedDict()
        self.lock = RLock()

    def purge(self) -> None:
        with self.lock:
            now = monotonic()
            for key in [key for key, item in self.entries.items() if item.expires <= now]:
                self.entries.pop(key, None)

    def get(self, scene_id: UUID, session: UUID) -> Entry | None:
        with self.lock:
            self.purge()
            found = self.entries.get(scene_id)
            if found is None or found.parsed.scene.session_id != session:
                return None
            return found

    def add(self, parsed: Parsed, parent_id: UUID | None = None) -> bool:
        scene = parsed.scene
        with self.lock:
            self.purge()
            parent = self.get(parent_id, scene.session_id) if parent_id else None
            if parent_id and parent is None:
                return False
            family = parent.family if parent else scene.scene_id
            limit = parent.expires if parent else monotonic() + self.ttl
            if sum(len(data) for data in parsed.artifacts.values()) > self.max_bytes:
                return False
            self.entries[scene.scene_id] = Entry(parsed, family, limit)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)
            while (
                sum(
                    len(data)
                    for data in {
                        id(data): data
                        for entry in self.entries.values()
                        for data in entry.parsed.artifacts.values()
                    }.values()
                )
                > self.max_bytes
            ):
                self.entries.popitem(last=False)
            return self.entries.get(scene.scene_id) is not None

    def delete(self, scene_id: UUID, session: UUID) -> None:
        with self.lock:
            found = self.get(scene_id, session)
            if found:
                for key in [key for key, item in self.entries.items() if item.family == found.family]:
                    self.entries.pop(key, None)

    def result(self, scene_id: UUID, session: UUID, result_id: UUID | None) -> Result | None:
        with self.lock:
            found = self.get(scene_id, session)
            return found.results.get(result_id) if found and result_id else None

    def save_result(self, scene_id: UUID, session: UUID, result: Result) -> bool:
        with self.lock:
            found = self.get(scene_id, session)
            if not found:
                return False
            found.results[result.result_id] = result
            while len(found.results) > 30:
                found.results.popitem(last=False)
            return True


def correct(parent: Parsed, data: TeacherInput) -> Parsed:
    scene = parent.scene
    box = data.plot_box_px
    if box.right >= scene.image_size.width or box.bottom >= scene.image_size.height:
        raise QualityError("INVALID_PLOT_BOX")
    if box.right - box.left < 80 or box.bottom - box.top < 80:
        raise QualityError("INVALID_PLOT_BOX")
    if (
        data.series[0].display_name.strip().casefold() == data.series[1].display_name.strip().casefold()
        or data.series[0].color_hex.lower() == data.series[1].color_hex.lower()
    ):
        raise QualityError("SERIES_AMBIGUOUS")
    reason = data.reason.strip()
    evidence = [Evidence(id="teacher-frame", kind="plot_box", source="teacher", bbox_px=box)]
    history = list(scene.corrections)
    xbounds, ybounds = (box.left, box.right), (box.top, box.bottom)

    def record(path: str, old: object, new: object) -> None:
        if old != new:
            history.append(Correction(field_path=path, old_value=old, new_value=new, reason=reason))

    record("plot_box_px", scene.plot_box_px.model_dump() if scene.plot_box_px else None, box.model_dump())
    axes = []
    residual_limits: dict[str, float] = {}
    for axis, supplied, bounds in [("x", data.x_ticks, xbounds), ("y", data.y_ticks, ybounds)]:
        if any(not bounds[0] <= tick.pixel <= bounds[1] for tick in supplied):
            raise QualityError("INVALID_TICK_POSITION")
        ticks = []
        for i, tick in enumerate(supplied):
            eid = f"teacher-{axis}-{i + 1}"
            ticks.append(Tick(pixel=tick.pixel, value=tick.value, evidence_id=eid))
            evidence.append(
                Evidence(
                    id=eid,
                    kind="ocr_tick",
                    source="teacher",
                    raw_text=str(tick.value),
                    numeric_candidate=tick.value,
                    metadata={"axis": axis, "pixel": tick.pixel},
                )
            )
        new_axis = calibrate(ticks, bounds, axis, teacher=True, residual_limits=residual_limits)
        axes.append(new_axis)
        old_axis = scene.axes.x if axis == "x" else scene.axes.y
        record(f"axes.{axis}", old_axis.model_dump(mode="json"), new_axis.model_dump(mode="json"))
    xaxis, yaxis = axes
    assert xaxis.mapping and yaxis.mapping
    lines = []
    for i, raw in enumerate(data.series):
        p, q = sorted(raw.points, key=lambda point: point.x)
        if q.x - p.x < 20 or any(
            not (box.left <= v.x <= box.right and box.top <= v.y <= box.bottom) for v in (p, q)
        ):
            raise QualityError("INVALID_SERIES_POINTS")
        estimate = estimate_from_pixels((p.x, p.y), (q.x, q.y), xaxis.mapping, yaxis.mapping)
        eid = f"teacher-line-{i + 1}"
        evidence.append(
            Evidence(id=eid, kind="fit", source="teacher", metadata={"pixels": [[p.x, p.y], [q.x, q.y]]})
        )
        line = Series(
            id=IDS[i],
            display_name=raw.display_name.strip(),
            name_status="confirmed",
            color_hex=raw.color_hex,
            estimate=estimate,
            visible_x_intervals=[(xaxis.mapping.value(p.x), xaxis.mapping.value(q.x))],
            pixel_endpoints=(p, q),
            fit_residual_px=0,
            error_px=1,
            point_count=2,
            evidence_ids=[eid],
        )
        lines.append(line)
        old = next((item for item in scene.series if item.id == line.id), None)
        record(
            f"series.{line.id}", old.model_dump(mode="json") if old else None, line.model_dump(mode="json")
        )
    if all(
        abs(lines[0].estimate.at(value) - lines[1].estimate.at(value)) < abs(yaxis.mapping.a)
        for value in (xaxis.mapping.value(box.left), xaxis.mapping.value(box.right))
    ):
        raise QualityError("SERIES_AMBIGUOUS")
    checks = {"x": len(xaxis.independent_checks), "y": len(yaxis.independent_checks)}
    result = scene.model_copy(
        update={
            "scene_id": uuid4(),
            "input_mode": "teacher_prepared",
            "parent_scene_id": scene.scene_id,
            "plot_box_px": box,
            "axes": Axes(x=xaxis, y=yaxis),
            "series": lines,
            "evidence": evidence,
            "corrections": history,
            "supported_queries": QUERIES,
            "quality": Quality(
                status="ready",
                measured=False,
                axis_checks=checks,
                reason_codes=["TEACHER_TWO_ANCHORS"] if min(checks.values()) == 0 else [],
                threshold_results={
                    "independent_tick_check": min(checks.values()) > 0,
                    "tick_residual_limits": residual_limits,
                    "sensitivity": DEFAULT_CONFIG.verify_sensitivity,
                },
            ),
        }
    )
    return Parsed(result, {"image": parent.artifacts["image"]} if "image" in parent.artifacts else {})

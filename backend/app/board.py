"""Read the fixed red/blue tactile teaching board without OCR."""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from itertools import product
from threading import BoundedSemaphore
from typing import Any, Literal
from uuid import uuid4

import cv2
import numpy as np
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from .vision import MAX_IMAGE_BYTES, ImageError, normalize

# Keep in sync with web/lib/lesson.ts. Sheet coordinates increase downwards.
SHEET_WIDTH_MM, SHEET_HEIGHT_MM = 297, 210
PLOT_LEFT_MM, PLOT_TOP_MM, PLOT_WIDTH_MM, PLOT_HEIGHT_MM = 42, 28, 210, 140
MARKER_SIZE_MM = 16
MARKER_CENTERS_MM = (
    (14, 14), (148.5, 14), (283, 14), (283, 105),
    (283, 196), (148.5, 196), (14, 196), (14, 105),
)
MARKER_DICTIONARY = cv2.aruco.DICT_4X4_50
MIN_MARKERS = 4
MAX_ROPE_WIDTH_MM = 7.7
MAX_REPROJECTION_MM = 1.5
PIXELS_PER_MM = 3
MIN_BRIGHTNESS = 55
MIN_MARKER_SHARPNESS = 0.19
MIN_LINE_LENGTH_MM = 45.0
MIN_HORIZONTAL_FRACTION = 0.15
MAX_LINE_RESIDUAL_MM = 2.8
MAX_OCCLUSION_MM = 38
MIN_ROPE_COVERAGE = 0.78
ENDPOINT_SHIFT_MM = 1.5
MAX_INTERSECTION_SHIFT_MM = 12.0
MIN_INTERSECTION_ANGLE_SINE = 0.10
INTERSECTION_EDGE_MARGIN_MM = 5.0

MESSAGES = {
    "INVALID_INPUT": "輸入格式不符。請核對欄位後再送出。",
    "IMAGE_TOO_LARGE": "圖片超過大小限制，請選擇較小的 PNG 或 JPEG。",
    "REQUEST_TOO_LARGE": "請求太大，請縮小圖片或縮短錄音。",
    "UNSUPPORTED_MEDIA": "請選擇單張有效的 PNG 或 JPEG。",
    "CAPACITY": "服務正在處理其他請求，請稍後重試。",
    "MARKERS_INSUFFICIENT": "可用的定位標記不足，請露出至少四個標記再拍一次。",
    "MARKER_GEOMETRY": "定位標記的位置無法校準，請將圖板攤平並重新拍攝。",
    "LINE_MISSING": "無法辨識到兩條繩子，請露出紅色與藍色繩子再拍一次。",
    "LINE_SHORT": "至少一條繩子在圖內太短，請拉長後再拍一次。",
    "LINE_CURVED": "至少一條繩子的走向不夠直，請把繩子拉直後再拍一次。",
    "LINE_VERTICAL": "至少一條繩子接近垂直，請將它改成有明顯水平跨度的直線。",
    "INTERSECTION_UNSTABLE": "兩條繩子接近平行或交會位置不穩，請加大兩線的夾角。",
    "INTERSECTION_OUTSIDE": "兩條繩子的交點在圖外或超出可見線段，請讓兩線在圖內交會。",
    "INTERSECTION_EDGE": "兩條繩子的交點太靠近圖框，請將交點往圖中央移動。",
    "IMAGE_MIRRORED": "這張照片左右相反，請關閉鏡像或改用後鏡頭再拍一次。",
    "IMAGE_DARK": "圖板照片太暗，請補光後再拍一次。",
    "IMAGE_BLURRY": "圖板細節過於模糊，請靠近圖板並對焦後再拍一次。",
}


class AxisRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min: FiniteFloat
    max: FiniteFloat
    tick: FiniteFloat

    @model_validator(mode="after")
    def increasing(self) -> AxisRange:
        span = self.max - self.min
        if not math.isfinite(span) or span <= 0 or self.tick <= 0:
            raise ValueError("Expected a finite, increasing axis with a positive tick.")
        return self


class LessonLine(BaseModel):
    id: Literal["a", "b"]
    name: str
    m: FiniteFloat
    b: FiniteFloat
    from_: FiniteFloat = Field(serialization_alias="from")
    to: FiniteFloat


class Goal(BaseModel):
    kind: Literal["intersection"] = "intersection"
    x: FiniteFloat
    y: FiniteFloat


class Lesson(BaseModel):
    id: str
    title: str
    x: AxisRange
    y: AxisRange
    lines: tuple[LessonLine, LessonLine]
    goal: Goal


@dataclass(frozen=True)
class BoardReading:
    lesson: Lesson | None = None
    residuals_mm: tuple[float, float] | None = None
    intersection_shift_mm: float | None = None
    reason: str | None = None
    message: str | None = None


class _Rejected(Exception):
    pass


Points = np.ndarray[Any, Any]


@dataclass(frozen=True)
class _Segment:
    left: Points
    right: Points
    residual_mm: float


def _rectify(rgb: Points) -> Points:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if cv2.resize(gray, (50, 35), interpolation=cv2.INTER_AREA).max() < MIN_BRIGHTNESS:
        raise _Rejected("IMAGE_DARK")

    # Detect on a bounded image; scale coordinates back before warping the original.
    scale = min(1.0, 1500 / max(gray.shape))
    scan = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.adaptiveThreshWinSizeMax = 41
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(MARKER_DICTIONARY), params)
    corners, ids, _ = detector.detectMarkers(scan)
    reference = np.asarray(MARKER_CENTERS_MM)
    if ids is None or not np.any(ids < len(reference)):
        _, mirrored, _ = detector.detectMarkers(cv2.flip(scan, 1))
        found = mirrored is not None and np.count_nonzero(mirrored < len(reference)) >= MIN_MARKERS
        raise _Rejected("IMAGE_MIRRORED" if found else "MARKERS_INSUFFICIENT")

    offsets = MARKER_SIZE_MM / 2 * np.asarray([[-1, -1], [1, -1], [1, 1], [-1, 1]])
    valid_ids = [int(marker_id) for marker_id in ids.ravel() if marker_id < len(reference)]
    if len(set(valid_ids)) < MIN_MARKERS:
        raise _Rejected("MARKERS_INSUFFICIENT")
    if len(set(valid_ids)) != len(valid_ids):
        raise _Rejected("MARKER_GEOMETRY")
    source = np.asarray([
        corner[0] / scale for corner, marker_id in zip(corners, ids.ravel(), strict=True)
        if marker_id < len(reference)
    ], dtype=np.float64)
    target = reference[valid_ids, None, :] + offsets
    homography, _ = cv2.findHomography(source.reshape(-1, 2), target.reshape(-1, 2),
                                      cv2.RANSAC, MAX_REPROJECTION_MM)
    if homography is None:
        raise _Rejected("MARKER_GEOMETRY")

    def errors(transform: Points) -> Points:
        projected = cv2.perspectiveTransform(source.reshape(-1, 1, 2), transform).reshape(-1, 4, 2)
        return np.linalg.norm(projected - target, axis=2)

    # A marker counts only when its entire quadrilateral agrees with the sheet.
    inliers = np.max(errors(homography), axis=1) <= MAX_REPROJECTION_MM
    if np.count_nonzero(inliers) < MIN_MARKERS:
        raise _Rejected("MARKER_GEOMETRY")
    homography, _ = cv2.findHomography(source[inliers].reshape(-1, 2), target[inliers].reshape(-1, 2), 0)
    if homography is None or np.max(errors(homography)[inliers]) > MAX_REPROJECTION_MM:
        raise _Rejected("MARKER_GEOMETRY")

    left, top = PLOT_LEFT_MM, PLOT_TOP_MM
    right, bottom = left + PLOT_WIDTH_MM, top + PLOT_HEIGHT_MM
    plot_corners = np.asarray([[[left, top], [right, top], [right, bottom], [left, bottom]]], dtype=float)
    try:
        inverse = np.linalg.inv(homography)
    except np.linalg.LinAlgError as error:
        raise _Rejected("MARKER_GEOMETRY") from error
    denominators = (plot_corners[0] @ inverse[2, :2]) + inverse[2, 2]
    if not (np.all(denominators > 0) or np.all(denominators < 0)):
        raise _Rejected("MARKER_GEOMETRY")
    in_photo = cv2.perspectiveTransform(plot_corners, inverse)[0]
    height, width = gray.shape
    if not (np.isfinite(in_photo).all() and np.all(in_photo >= -1)
            and np.all(in_photo <= [width, height])):
        raise _Rejected("MARKER_GEOMETRY")

    sharpness = []
    for marker in source[inliers]:
        size = 48
        square = np.asarray([[0, 0], [size, 0], [size, size], [0, size]], dtype=np.float32)
        transform = cv2.getPerspectiveTransform(marker.astype(np.float32), square)
        patch = cv2.warpPerspective(gray, transform, (size, size)).astype(np.float32)
        contrast = float(np.percentile(patch, 90) - np.percentile(patch, 10))
        gradient = np.maximum(np.abs(np.diff(patch, axis=0))[:, :-1],
                              np.abs(np.diff(patch, axis=1))[:-1, :])
        sharpness.append(float(np.percentile(gradient, 92)) / max(contrast, 1))
    if float(np.median(sharpness)) < MIN_MARKER_SHARPNESS:
        raise _Rejected("IMAGE_BLURRY")

    p = PIXELS_PER_MM
    to_plot_pixels = np.asarray([[p, 0, -left * p], [0, p, -top * p], [0, 0, 1]])
    plot = cv2.warpPerspective(rgb, to_plot_pixels @ homography, (PLOT_WIDTH_MM * p, PLOT_HEIGHT_MM * p),
                              borderMode=cv2.BORDER_REPLICATE)
    if float(np.median(cv2.cvtColor(plot, cv2.COLOR_RGB2GRAY))) < MIN_BRIGHTNESS:
        raise _Rejected("IMAGE_DARK")
    return plot


def _color_masks(plot: Points) -> tuple[Points, Points]:
    # The printed plot is neutral paper/ink. Estimate a white point from its bright quantiles.
    white = np.percentile(plot[::4, ::4], 85, axis=(0, 1))
    gain = np.clip(np.mean(white) / np.maximum(white, 1), 0.67, 1.5)
    corrected = np.clip(plot.astype(np.float32) * gain, 0, 255).astype(np.uint8)
    hue, saturation, value = cv2.split(cv2.cvtColor(corrected, cv2.COLOR_RGB2HSV))
    red = (value >= 42) & ((hue <= 17) | (hue >= 162))
    blue = (value >= 42) & (hue >= 90) & (hue <= 142)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    def clean(color: Points, core_saturation: int) -> Points:
        strong = cv2.morphologyEx((color & (saturation >= core_saturation)).astype(np.uint8),
                                  cv2.MORPH_OPEN, kernel)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(strong)
        sizes = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
        retained = (np.arange(count) != 0) & (sizes >= 7 * PIXELS_PER_MM)
        strong = retained[labels].astype(np.uint8)
        rows, cols = np.nonzero(strong)
        if len(cols) < 6 * PIXELS_PER_MM**2:
            return strong
        seeds = np.column_stack((cols, rows)).astype(np.float32)
        sample = seeds[::max(1, len(seeds) // 1500)]
        dx, dy, cx, cy = cv2.fitLine(sample, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        rows, cols = np.ogrid[:color.shape[0], :color.shape[1]]
        tinted = (color & (saturation >= 66)).astype(np.uint8)
        # Skin and wood are red too. A finger along the rope would stretch it and invent a crossing,
        # so leave out everything a disc wider than a rope fits into, and a few millimetres around it.
        disc, rim = (cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
                     for size in (round(MAX_ROPE_WIDTH_MM * PIXELS_PER_MM), 6 * PIXELS_PER_MM + 1))
        # A glare streak must not split a finger into two halves that each pass for a rope.
        gap = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        whole = cv2.morphologyEx(tinted, cv2.MORPH_CLOSE, gap)
        bare = cv2.dilate(cv2.morphologyEx(whole, cv2.MORPH_OPEN, disc), rim) == 0
        strong &= bare
        # Recover faded rope pixels in a narrow strip around the high-chroma evidence.
        strip = np.abs((rows - cy) * dx - (cols - cx) * dy) <= 4 * PIXELS_PER_MM
        weak = (tinted.astype(bool) & strip & bare).astype(np.uint8)
        return cv2.morphologyEx(weak | strong, cv2.MORPH_OPEN, kernel)

    return clean(red, 115), clean(blue, 90)


def _fit_segment(mask: Points) -> _Segment:
    rows, cols = np.nonzero(mask)
    p = PIXELS_PER_MM
    if len(cols) < 6 * p * p:
        raise _Rejected("LINE_MISSING")

    # First find a direction orthogonal to the residuals, including for vertical ropes.
    pixels = np.column_stack((cols, rows)).astype(np.float32) / p
    sample = pixels[::max(1, len(pixels) // 2200)]
    dx, dy, cx, cy = cv2.fitLine(sample, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    direction = np.array([dx, dy]) * (1 if dx >= 0 else -1)
    normal = np.array([-direction[1], direction[0]])
    coords = pixels - [cx, cy]
    along = coords @ direction
    across = coords @ normal

    # A median per millimetre gives thin and thick rope sections equal influence.
    bins = np.floor(along).astype(int)
    order = np.argsort(bins)
    cuts = np.flatnonzero(np.diff(bins[order])) + 1
    groups = np.split(order, cuts)
    centers = np.asarray([(np.median(along[g]), np.median(across[g])) for g in groups if len(g) >= p])
    if len(centers) < 3:
        raise _Rejected("LINE_SHORT")
    span = centers[-1, 0] - centers[0, 0]
    if span < MIN_LINE_LENGTH_MM:
        raise _Rejected("LINE_SHORT")
    if np.max(np.diff(centers[:, 0])) > MAX_OCCLUSION_MM or len(centers) / span < MIN_ROPE_COVERAGE:
        raise _Rejected("LINE_MISSING")

    ux, uy, px, py = cv2.fitLine(centers.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    slope, intercept = uy / ux, py - px * (uy / ux)
    residuals = np.abs(centers[:, 1] - (slope * centers[:, 0] + intercept)) / math.hypot(1, slope)
    residual = float(np.percentile(residuals, 90))
    if residual > MAX_LINE_RESIDUAL_MM:
        raise _Rejected("LINE_CURVED")

    # Require most colored pixels to belong to the same narrow band as the fitted rope.
    distance = np.abs(across - (slope * along + intercept)) / math.hypot(1, slope)
    if np.mean(distance <= 5) < 0.85:
        raise _Rejected("LINE_CURVED")
    corrected = direction + slope * normal
    if abs(corrected[0]) / np.linalg.norm(corrected) < MIN_HORIZONTAL_FRACTION:
        raise _Rejected("LINE_VERTICAL")

    origin = np.array([cx, cy]) + intercept * normal
    endpoints = origin + centers[[0, -1], 0, None] * corrected
    if endpoints[0, 0] > endpoints[1, 0]:
        endpoints = endpoints[::-1]
    # Clip along the fitted line so the visible range and equation remain consistent.
    m = corrected[1] / corrected[0]
    b = origin[1] - m * origin[0]
    left = max(0.0, float(endpoints[0, 0]))
    right = min(float(PLOT_WIDTH_MM), float(endpoints[1, 0]))
    if m != 0:
        bound_left, bound_right = sorted((-b / m, (PLOT_HEIGHT_MM - b) / m))
        left, right = max(left, bound_left), min(right, bound_right)
    if (right - left) * math.hypot(1, m) < MIN_LINE_LENGTH_MM:
        raise _Rejected("LINE_SHORT")
    return _Segment(np.array([left, m * left + b]), np.array([right, m * right + b]), residual)


def _cross(a: Points, b: Points) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


def _intersect(a: Points, b: Points, c: Points, d: Points) -> Points:
    ab, cd = b - a, d - c
    det = _cross(ab, cd)
    if abs(det) / (np.linalg.norm(ab) * np.linalg.norm(cd)) < MIN_INTERSECTION_ANGLE_SINE:
        raise _Rejected("INTERSECTION_UNSTABLE")
    return a + ab * (_cross(c - a, cd) / det)


def _goal(first: _Segment, second: _Segment) -> tuple[Points, float]:
    a, b = first.left, first.right
    c, d = second.left, second.right
    point = _intersect(a, b, c, d)
    x, y = point
    if not (0 <= x <= PLOT_WIDTH_MM and 0 <= y <= PLOT_HEIGHT_MM):
        raise _Rejected("INTERSECTION_OUTSIDE")
    edge = INTERSECTION_EDGE_MARGIN_MM
    if min(x, y, PLOT_WIDTH_MM - x, PLOT_HEIGHT_MM - y) <= edge:
        raise _Rejected("INTERSECTION_EDGE")
    if not max(a[0], c[0]) <= x <= min(b[0], d[0]):
        raise _Rejected("INTERSECTION_OUTSIDE")

    def normal_shift(start: Points, end: Points) -> Points:
        delta = end - start
        return ENDPOINT_SHIFT_MM * np.array([-delta[1], delta[0]]) / np.linalg.norm(delta)

    shift1, shift2 = normal_shift(a, b), normal_shift(c, d)
    worst = max(float(np.linalg.norm(_intersect(
        a + i * shift1, b + j * shift1, c + k * shift2, d + h * shift2
    ) - point)) for i, j, k, h in product((-1, 1), repeat=4))
    if worst > MAX_INTERSECTION_SHIFT_MM:
        raise _Rejected("INTERSECTION_UNSTABLE")
    return point, worst


def read_board(
    image_bytes: bytes,
    x_axis: AxisRange | dict[str, float],
    y_axis: AxisRange | dict[str, float],
) -> BoardReading:
    """Return a lesson and geometric evidence, or a refusal with a stable reason code.

    Invalid files raise ImageError. Invalid axis inputs raise ValueError.
    """
    x_axis, y_axis = AxisRange.model_validate(x_axis), AxisRange.model_validate(y_axis)
    rgb = np.asarray(normalize(image_bytes))
    try:
        first, second = (_fit_segment(mask) for mask in _color_masks(_rectify(rgb)))
        intersection, shift = _goal(first, second)
    except _Rejected as error:
        reason = str(error)
        return BoardReading(reason=reason, message=MESSAGES[reason])

    def x_value(mm: float) -> float:
        return x_axis.min + mm / PLOT_WIDTH_MM * (x_axis.max - x_axis.min)

    def y_value(mm: float) -> float:
        return y_axis.max - mm / PLOT_HEIGHT_MM * (y_axis.max - y_axis.min)

    def line(segment: _Segment, id_: Literal["a", "b"], name: str) -> LessonLine:
        start, end = x_value(segment.left[0]), x_value(segment.right[0])
        if end <= start:
            raise ValueError("Axis precision cannot represent the visible segment.")
        y = y_value(segment.left[1])
        m = float((y_value(segment.right[1]) - y) / (end - start))
        return LessonLine(id=id_, name=name, m=m, b=y - m * start, from_=start, to=end)

    lesson = Lesson(
        id=str(uuid4()), title="觸覺圖板的兩條直線", x=x_axis, y=y_axis,
        lines=(line(first, "a", "紅繩"), line(second, "b", "藍繩")),
        goal=Goal(x=x_value(intersection[0]), y=y_value(intersection[1])),
    )
    return BoardReading(lesson, (first.residual_mm, second.residual_mm), shift)


def spoken_summary(reading: BoardReading) -> str:
    """Compare heights at the leftmost shared x without reading solution coordinates."""
    if reading.lesson is None:
        return reading.message or ""
    first, second = reading.lesson.lines
    shared_left = max(first.from_, second.from_)
    difference = (first.m - second.m) * shared_left + first.b - second.b
    y_span = reading.lesson.y.max - reading.lesson.y.min
    if abs(difference) / y_span * PLOT_HEIGHT_MM <= ENDPOINT_SHIFT_MM:
        height = "紅繩和藍繩差不多高"
    else:
        height = "紅繩比藍繩高" if difference > 0 else "藍繩比紅繩高"

    def direction(line: LessonLine) -> str:
        vertical_change = line.m * (line.to - line.from_) / y_span * PLOT_HEIGHT_MM
        if abs(vertical_change) <= ENDPOINT_SHIFT_MM:
            return "大致水平"
        return "向上" if vertical_change > 0 else "向下"

    return f"從左往右，紅繩{direction(first)}、藍繩{direction(second)}，在兩繩都看得見的最左側{height}。"


_MAX_REQUEST_BYTES = MAX_IMAGE_BYTES + 65_536
_slots = BoundedSemaphore(2)
router = APIRouter()


class _RequestTooLarge(Exception):
    pass


class _MemoryMultipart(MultiPartParser):
    # The entire request is capped at this size, so file spooling never rolls over.
    spool_max_size = _MAX_REQUEST_BYTES

    def __init__(self, request: Request) -> None:
        super().__init__(request.headers, self._limited_stream(request),
                         max_files=1, max_fields=2, max_part_size=4096)
        self.finished = False

    async def _limited_stream(self, request: Request) -> AsyncGenerator[bytes]:
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > _MAX_REQUEST_BYTES:
                raise _RequestTooLarge
            if chunk:
                yield chunk

    def on_end(self) -> None:
        self.finished = True


@router.post("/v1/touch/board", openapi_extra={
    "requestBody": {
        "required": True,
        "content": {"multipart/form-data": {"schema": {
            "type": "object",
            "required": ["image", "x_axis", "y_axis"],
            "properties": {
                "image": {"type": "string", "format": "binary"},
                "x_axis": {"type": "string", "description": "AxisRange JSON object"},
                "y_axis": {"type": "string", "description": "AxisRange JSON object"},
            },
        }}},
    },
})
async def create_board(request: Request) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or str(uuid4())

    def response_error(code: str, status: int) -> JSONResponse:
        return JSONResponse({"error": {
            "code": code,
            "message": MESSAGES.get(code, MESSAGES["INVALID_INPUT"]),
            "request_id": request_id,
            "retryable": status == 429,
        }}, status_code=status, headers={"Cache-Control": "no-store"})

    length = request.headers.get("content-length")
    if length and (len(length) > 12 or not length.isascii() or not length.isdecimal()
                   or int(length) > _MAX_REQUEST_BYTES):
        return response_error("REQUEST_TOO_LARGE", 413)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        return response_error("INVALID_INPUT", 422)
    if not _slots.acquire(blocking=False):
        return response_error("CAPACITY", 429)
    try:
        parser = _MemoryMultipart(request)
        async with asyncio.timeout(25):
            form = await parser.parse()
        try:
            image, x_json, y_json = form.get("image"), form.get("x_axis"), form.get("y_axis")
            if (not parser.finished or len(form.multi_items()) != 3 or not isinstance(image, UploadFile)
                    or not isinstance(x_json, str) or not isinstance(y_json, str)):
                return response_error("INVALID_INPUT", 422)
            axes = AxisRange.model_validate_json(x_json), AxisRange.model_validate_json(y_json)
            data = await image.read(MAX_IMAGE_BYTES + 1)
        finally:
            await form.close()
        reading = await run_in_threadpool(read_board, data, *axes)
    except _RequestTooLarge:
        return response_error("REQUEST_TOO_LARGE", 413)
    except ImageError as error:
        return response_error(error.code, error.status)
    except (MultiPartException, TimeoutError, ClientDisconnect):
        return response_error("INVALID_INPUT", 400)
    except (ValidationError, ValueError):
        return response_error("INVALID_INPUT", 422)
    finally:
        _slots.release()
    if reading.lesson is None:
        return response_error(reading.reason or "INVALID_INPUT", 422)
    return JSONResponse({
        "lesson": reading.lesson.model_dump(mode="json", by_alias=True),
        "residuals_mm": reading.residuals_mm,
        "intersection_shift_mm": reading.intersection_shift_mm,
        "spoken_summary": spoken_summary(reading),
    }, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

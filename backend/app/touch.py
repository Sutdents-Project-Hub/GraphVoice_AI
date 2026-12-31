"""Turn a teacher's picture into a practice lesson, or say what a person has to look at."""

from collections.abc import Callable
from typing import Literal
from uuid import UUID

from PIL import Image
from pydantic import Field

from .math_engine import QualityError
from .redraw import MESSAGES as READER_MESSAGES
from .redraw import Reading, verify
from .schemas import Box, Model, Scene
from .tactile import Lesson, lesson_from_scene, sheet_svg
from .vision import parse, png

MESSAGES = READER_MESSAGES | {
    "SHEET_LABEL_TOO_LONG": "刻度數字太長，點字排不下。請換一張數字較短的圖。",
    "UNSUPPORTED_GRAPH": "找不到兩條直線的座標圖。",
    "UNREADABLE_TICKS": "看不清楚刻度數字。",
    "INSUFFICIENT_ANCHORS": "可以確認的刻度不到三個。",
    "LOW_IMAGE_CLARITY": "圖片不夠清楚。",
    "MULTIPLE_PLOT_FRAMES": "圖片裡不只一張座標圖，請裁成一張再試。",
    "DISCONTINUOUS_SERIES": "線條有中斷。",
    "OCR_UNAVAILABLE": "這台電腦目前無法辨識刻度數字。",
    "NONLINEAR_AXIS": "座標軸不是等距刻度。",
    "UNSUPPORTED_SCALE": "座標軸不是等距刻度。",
    "TICK_RESIDUAL": "刻度數值和位置對不起來。",
    "ORIGIN_MISMATCH": "刻度推算的原點和兩軸交叉處不同。",
    "LOW_ANCHOR_SPAN": "刻度太集中，無法確認整條軸。",
    "SERIES_AMBIGUOUS": "無法分清楚兩條線。",
    "NONLINEAR_SERIES": "線條不是直線。",
    "LOW_SPAN": "線條太短。",
    "NO_OVERLAP": "兩條線在圖內沒有共同範圍。",
    "OUTSIDE_VISIBLE_DOMAIN": "兩條線的交點不在圖內。",
    "UNSTABLE_INTERSECTION": "兩條線太接近平行，交點位置不穩定。",
}


class TouchProblem(Model):
    code: str
    message: str
    box: Box | None = None


class TouchReading(Model):
    status: Literal["ready", "needs_teacher"]
    # How the picture was read: on this machine, or placed by a vision model and measured again here.
    source: Literal["local", "reader"] | None = None
    lesson: Lesson | None = None
    sheet_svg: str | None = None
    problems: list[TouchProblem] = Field(default_factory=list)


def _problem(code: str, box: Box | None = None) -> TouchProblem:
    axis, _, rest = code.partition("_")
    known, where = (rest, f"{axis.lower()} 軸：") if axis in {"X", "Y"} else (code, "")
    return TouchProblem(code=code, message=where + MESSAGES.get(known, "這張圖需要老師核對。"), box=box)


def _ready(scene: Scene, source: Literal["local", "reader"]) -> TouchReading:
    lesson = lesson_from_scene(scene)
    return TouchReading(status="ready", source=source, lesson=lesson, sheet_svg=sheet_svg(lesson))


def read_graph(
    image: Image.Image, session: UUID, nominate: Callable[[bytes], Reading] | None = None, model_id: str | None = None,
) -> TouchReading:
    """`nominate` may send the picture to an outside model; pass it only with the teacher's consent."""
    scene = parse(image, "座標圖", session).scene
    if scene.quality.status == "ready":
        try:
            return _ready(scene, "local")
        except QualityError as error:
            return TouchReading(status="needs_teacher", problems=[_problem(str(error))])
    if nominate is None:
        codes = list(dict.fromkeys(scene.quality.reason_codes)) or ["NEEDS_REVIEW"]
        return TouchReading(status="needs_teacher", problems=[_problem(code) for code in codes])
    verdict = verify(image, nominate(png(image)), session, model_id=model_id)
    if verdict.scene is None:
        return TouchReading(status="needs_teacher", problems=[_problem(p.code, p.box) for p in verdict.problems])
    try:
        return _ready(verdict.scene, "reader")
    except QualityError as error:
        return TouchReading(status="needs_teacher", problems=[_problem(str(error))])

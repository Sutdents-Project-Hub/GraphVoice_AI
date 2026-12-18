from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, SecretStr, field_validator, model_validator

SeriesID = Literal["series_a", "series_b"]
Mode = Literal["image_only", "teacher_prepared"]
Interval = tuple[FiniteFloat, FiniteFloat]


def now() -> datetime:
    return datetime.now(UTC)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Point(Model):
    x: FiniteFloat
    y: FiniteFloat


class Box(Model):
    left: int = Field(ge=0)
    top: int = Field(ge=0)
    right: int = Field(ge=0)
    bottom: int = Field(ge=0)

    @model_validator(mode="after")
    def ordered(self) -> "Box":
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError("invalid box")
        return self


class Size(Model):
    width: int
    height: int


class Tick(Model):
    pixel: FiniteFloat
    value: FiniteFloat
    evidence_id: str


class Check(Tick):
    residual: FiniteFloat


class Mapping(Model):
    a: FiniteFloat
    b: FiniteFloat

    def value(self, pixel: float) -> float:
        return self.a * pixel + self.b


class Axis(Model):
    scale: Literal["linear", "unknown", "unsupported"] = "unknown"
    label: str | None = None
    unit: str | None = None
    anchors: list[Tick] = Field(default_factory=list)
    independent_checks: list[Check] = Field(default_factory=list)
    mapping: Mapping | None = None
    main_tick: FiniteFloat | None = None
    domain: Interval | None = None
    error_px: FiniteFloat = 1


class Axes(Model):
    x: Axis = Field(default_factory=Axis)
    y: Axis = Field(default_factory=Axis)


class Estimate(Model):
    m: FiniteFloat
    b: FiniteFloat

    def at(self, x: float) -> float:
        return self.m * x + self.b


class Series(Model):
    id: SeriesID
    display_name: str
    name_status: Literal["confirmed", "temporary"] = "temporary"
    color_hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    family: Literal["nonvertical_line"] = "nonvertical_line"
    estimate: Estimate
    visible_x_intervals: list[Interval]
    pixel_endpoints: tuple[Point, Point]
    fit_residual_px: FiniteFloat
    error_px: FiniteFloat
    point_count: int
    evidence_ids: list[str]
    quality_status: Literal["ready"] = "ready"


class Evidence(Model):
    id: str
    kind: Literal["plot_box", "ocr_tick", "legend", "mask", "sample_points", "fit", "quality_check"]
    bbox_px: Box | None = None
    source: Literal["ocr", "vlm_candidate", "cv", "teacher"]
    raw_text: str | None = None
    numeric_candidate: FiniteFloat | None = None
    artifact_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Quality(Model):
    status: Literal["ready", "needs_review", "rejected"]
    reason_codes: list[str] = Field(default_factory=list)
    measured: bool = True
    axis_checks: dict[str, Any] = Field(default_factory=dict)
    separation_checks: dict[str, Any] = Field(default_factory=dict)
    fit_checks: dict[str, Any] = Field(default_factory=dict)
    config_version: str = "p0-v1"
    threshold_results: dict[str, Any] = Field(default_factory=dict)


class Correction(Model):
    field_path: str
    old_value: Any
    new_value: Any
    reason: str
    confirmed_at: datetime = Field(default_factory=now)


class Versions(Model):
    config_hash: str
    model_id: str | None = None
    prompt_version: str | None = None
    ocr_version: str | None = None
    ocr_model_sha256: str | None = None


class Scene(Model):
    schema_version: Literal["1"] = "1"
    scene_id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    image_sha256: str
    title: str
    input_mode: Mode = "image_only"
    parent_scene_id: UUID | None = None
    parser_version: str = "1.0.0"
    created_at: datetime = Field(default_factory=now)
    plot_box_px: Box | None = None
    image_size: Size
    axes: Axes = Field(default_factory=Axes)
    series: list[Series] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    quality: Quality
    supported_queries: list[str] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    versions: Versions


IntentName = Literal[
    "overview", "list_series", "read_y", "intersection", "clarify", "unsupported", "last_result_component",
    "compare_at_x", "compare_slope", "axis_intercept",
]


class Intent(Model):
    intent: IntentName
    series_ids: list[SeriesID] = Field(default_factory=list, max_length=2)
    x: FiniteFloat | None = None
    component: Literal["x", "y"] | None = None
    slope_mode: Literal["steepness", "increase"] = "steepness"
    domain: Literal["visible_only"] = "visible_only"
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def fields_match_intent(self) -> "Intent":
        if self.intent == "read_y" and (self.x is None or len(self.series_ids) != 1):
            raise ValueError("read_y requires one series and x")
        if self.intent in {"intersection", "compare_at_x", "compare_slope"} and len(set(self.series_ids)) != 2:
            raise ValueError("comparison/intersection requires two distinct series")
        if self.intent == "compare_at_x" and self.x is None:
            raise ValueError("compare_at_x requires x")
        if self.intent == "axis_intercept" and (len(self.series_ids) != 1 or self.component is None):
            raise ValueError("axis_intercept requires one series and axis component")
        if self.intent == "last_result_component" and self.component is None:
            raise ValueError("component required")
        return self


class IntentReading(Intent):
    """AI 判讀結果。line_words 是問句中指明線條的原文，供程式核對。"""

    line_words: str | None = Field(default=None, max_length=40)


Status = Literal[
    "answered",
    "no_visible_intersection",
    "uncertain",
    "unsupported",
    "needs_clarification",
    "needs_review",
    "out_of_domain",
    "error",
]


class Values(Model):
    x: FiniteFloat | None = None
    y: FiniteFloat | None = None
    series_id: SeriesID | None = None


class Sensitivity(Model):
    x_range: Interval | None = None
    y_range: Interval | None = None
    perturbations: int


class ComparisonSeries(Model):
    series_id: SeriesID
    value: FiniteFloat
    range: Interval
    direction: Literal["rising", "falling", "horizontal", "uncertain"] | None = None


class Comparison(Model):
    metric: Literal["y", "slope"]
    slope_mode: Literal["steepness", "increase"] | None = None
    x: FiniteFloat | None = None
    series: tuple[ComparisonSeries, ComparisonSeries]
    higher: SeriesID | None = None
    difference: FiniteFloat | None = None
    difference_range: Interval | None = None


class TracePoint(Model):
    x: FiniteFloat
    status: Status
    display_text: str
    comparison: Comparison | None


class Result(Model):
    result_id: UUID = Field(default_factory=uuid4)
    scene_id: UUID
    intent: Intent
    status: Status
    values: Values = Field(default_factory=Values)
    sensitivity: Sensitivity | None = None
    comparison: Comparison | None = None
    display_text: str
    speech_text: str
    precision: dict[str, int] = Field(default_factory=dict)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    source_mode: Mode
    timing_ms: FiniteFloat
    version: str = "1.0.0"


class Question(Model):
    text: str = Field(min_length=1, max_length=280, pattern=r"\S")
    previous_result_id: UUID | None = None


class ManualTick(Model):
    pixel: FiniteFloat
    value: Annotated[FiniteFloat, Field(ge=-1e9, le=1e9)]


class ManualLine(Model):
    display_name: str = Field(min_length=1, max_length=24, pattern=r"\S")
    color_hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    points: tuple[Point, Point]


class TeacherInput(Model):
    plot_box_px: Box
    x_ticks: list[ManualTick] = Field(min_length=2, max_length=12)
    y_ticks: list[ManualTick] = Field(min_length=2, max_length=12)
    series: tuple[ManualLine, ManualLine]
    reason: str = Field(min_length=3, max_length=200, pattern=r"\S")
    confirmed: Literal[True]


class SceneResponse(Model):
    scene: Scene
    request_id: str


class ExampleInfo(Model):
    id: str
    title: str


OpenAIModel = Literal["gpt-5.4-mini", "gpt-5.4"]


class OpenAISettings(Model):
    api_key: SecretStr = Field(min_length=8, max_length=512, repr=False)
    model: OpenAIModel = "gpt-5.4-mini"
    budget: int = Field(default=5, ge=1, le=20, strict=True)

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, key: SecretStr) -> SecretStr:
        value = key.get_secret_value()
        if not value.isascii() or not value.isprintable() or " " in value:
            raise ValueError("invalid credential")
        return key


class OpenAIStatus(Model):
    config_id: UUID
    model: OpenAIModel
    budget: int
    ttl_seconds: int


class Capabilities(Model):
    platform: Literal["windows", "macos", "linux"] | None = None
    session_openai: bool = False
    local_ocr: bool
    vision_provider: bool
    intent_provider: bool
    transcription: Literal["local_whisper", "openai", "unavailable"]
    speech: Literal["system", "openai", "browser"]
    voice_tested: bool = False


class Transcript(Model):
    text: str
    confirmation_hints: list[str]
    source: str


class SpeechRequest(Model):
    scene_id: UUID
    result_id: UUID

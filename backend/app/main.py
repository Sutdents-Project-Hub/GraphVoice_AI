import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import PurePath
from threading import BoundedSemaphore
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .evaluation_summary import EvaluationSummary, load_summary
from .examples import EXAMPLES, example_png, examples
from .exploration import trace_points
from .intent import beyond_scope, clarify, understand
from .math_engine import QualityError, answer
from .providers import MAX_AUDIO_BYTES, Providers, ProviderUnavailable
from .scenes import SceneStore, correct
from .schemas import (
    Capabilities,
    ExampleInfo,
    Question,
    Result,
    SceneResponse,
    SpeechRequest,
    TeacherInput,
    TracePoint,
    Transcript,
)
from .vision import MAX_IMAGE_BYTES, ImageError, normalize, parse

HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"]
ORIGINS = ["http://127.0.0.1:3215", "http://localhost:3215"]
if extra_origin := os.getenv("GRAPHVOICE_ALLOWED_ORIGIN"):
    origin = urlsplit(extra_origin)
    if (
        origin.scheme == "http"
        and origin.hostname in {"127.0.0.1", "localhost"}
        and origin.netloc == origin.hostname + (f":{origin.port}" if origin.port else "")
        and not any((origin.path, origin.query, origin.fragment))
    ):
        ORIGINS.append(extra_origin)

MESSAGES = {
    "INVALID_INPUT": "輸入格式不符。請核對欄位後再送出。",
    "IMAGE_TOO_LARGE": "圖片超過大小限制，請選擇較小的 PNG 或 JPEG。",
    "REQUEST_TOO_LARGE": "請求太大，請縮小圖片或縮短錄音。",
    "UNSUPPORTED_MEDIA": "請選擇單張有效的 PNG 或 JPEG。",
    "EXPIRED_SCENE": "這張圖已清除或逾期，請重新選圖。",
    "EXPIRED_RESULT": "這筆回答已清除或逾期。",
    "PROVIDER_UNAVAILABLE": "語音服務目前無法完成。請改用文字操作。",
    "AUDIO_INVALID": "音訊無法讀取或超過 30 秒，請重新錄音。",
    "CAPACITY": "服務正在處理其他請求，請稍後重試。",
    "ORIGIN_FORBIDDEN": "請從本機工作台開啟服務。",
    "INVALID_PLOT_BOX": "圖框必須在圖片內，且至少 80 × 80 像素。",
    "INVALID_TICK_POSITION": "校準刻度必須落在對應的圖框軸上。",
    "INVALID_SERIES_POINTS": "線上兩點必須在圖框內，且 x 像素相距至少 20。",
    "NONLINEAR_AXIS": "刻度方向不符線性座標軸，請重新核對。",
    "LOW_ANCHOR_SPAN": "最外兩個刻度至少要跨過一半的座標軸。",
    "TICK_RESIDUAL": "獨立刻度與兩端校準結果不符，請重新核對。",
    "SERIES_AMBIGUOUS": "請核對兩條線的名稱、顏色與位置。",
}

session_header = Annotated[UUID, Header(alias="X-GraphVoice-Session")]
model_header = Annotated[bool, Header(alias="X-GraphVoice-Use-Provider")]
try:
    scene_ttl = max(1, min(1800, int(os.getenv("GRAPHVOICE_SESSION_TTL_SECONDS", "1800"))))
except ValueError:
    scene_ttl = 1800
store = SceneStore(ttl=scene_ttl)
providers = Providers()
vision_slots = BoundedSemaphore(2)
voice_slots = BoundedSemaphore(2)


def _error(code: str, status: int, request_id: str) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": MESSAGES.get(code, MESSAGES["INVALID_INPUT"]),
                "request_id": request_id,
                "retryable": status in {429, 503},
            }
        },
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


class RequestBoundary:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        if headers.get("host", "").split(":")[0] not in HOSTS:
            await _error("ORIGIN_FORBIDDEN", 403, request_id)(scope, receive, send)
            return
        origin = headers.get("origin")
        if origin and origin not in ORIGINS:
            await _error("ORIGIN_FORBIDDEN", 403, request_id)(scope, receive, send)
            return

        async def uncached(message: Message) -> None:
            if message["type"] == "http.response.start" and scope["path"].startswith("/v1/"):
                response_headers = MutableHeaders(scope=message)
                response_headers["Cache-Control"] = "no-store"
                response_headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        if scope["method"] != "POST":
            await self.app(scope, receive, uncached)
            return

        limit = {
            "/v1/scenes": MAX_IMAGE_BYTES + 65_536,
            "/v1/transcriptions": MAX_AUDIO_BYTES + 65_536,
        }.get(scope["path"], 32_768)
        length = headers.get("content-length")
        if length and length.isdecimal() and int(length) > limit:
            await _error("REQUEST_TOO_LARGE", 413, request_id)(scope, receive, send)
            return

        data = bytearray()
        while True:
            try:
                message = await asyncio.wait_for(receive(), 25)
            except TimeoutError:
                await _error("INVALID_INPUT", 400, request_id)(scope, receive, send)
                return
            if message["type"] == "http.disconnect":
                return
            data.extend(message.get("body", b""))
            if len(data) > limit:
                await _error("REQUEST_TOO_LARGE", 413, request_id)(scope, receive, send)
                return
            if not message.get("more_body"):
                break
        sent = False

        async def buffered():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(data), "more_body": False}

        await self.app(scope, buffered, uncached)


@asynccontextmanager
async def lifespan(_: FastAPI):
    async def sweep() -> None:
        while True:
            await asyncio.sleep(min(store.ttl, 30))
            store.purge()

    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="GraphVoice_AI", version="1.0.0", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
app.add_middleware(RequestBoundary)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-GraphVoice-Session", "X-GraphVoice-Use-Provider"],
)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return _error(str(exc.detail), exc.status_code, request.state.request_id)


@app.exception_handler(RequestValidationError)
async def bad_schema(request: Request, _: RequestValidationError) -> JSONResponse:
    return _error("INVALID_INPUT", 422, request.state.request_id)


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/capabilities")
def capabilities() -> Capabilities:
    return providers.capabilities()


@app.get("/v1/evaluation-summary")
def evaluation_summary() -> EvaluationSummary:
    return load_summary()


@app.get("/v1/examples")
def list_examples() -> list[ExampleInfo]:
    return examples()


@app.get("/v1/examples/{id}", responses={200: {"content": {"image/png": {}}}}, response_class=Response)
def get_example(id: str) -> Response:
    if id not in EXAMPLES:
        raise HTTPException(404, "INVALID_INPUT")
    return Response(example_png(id), media_type="image/png")


def _title(name: str | None) -> str:
    filename = PurePath((name or "座標圖").replace("\\", "/")).name
    return "".join(ch for ch in filename if ch.isprintable())[:100] or "座標圖"


@app.post("/v1/scenes")
def create_scene(
    request: Request,
    x_graphvoice_session: session_header,
    image: Annotated[UploadFile, File()],
    x_graphvoice_use_provider: model_header = False,
) -> SceneResponse:
    if not vision_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        try:
            normalized = normalize(image.file.read(MAX_IMAGE_BYTES + 1))
        except ImageError as error:
            raise HTTPException(error.status, error.code) from None
        parsed = parse(normalized, _title(image.filename), x_graphvoice_session)
        if x_graphvoice_use_provider and providers.capabilities().vision_provider:
            try:
                hints = providers.extract_candidates(parsed.artifacts["image"])
                from .vision import enrich_candidates

                parsed = enrich_candidates(parsed, hints, providers.model)
            except ProviderUnavailable:
                pass
        if not store.add(parsed):
            raise HTTPException(429, "CAPACITY")
        return SceneResponse(scene=parsed.scene, request_id=request.state.request_id)
    finally:
        vision_slots.release()


@app.get("/v1/scenes/{scene_id}")
def get_scene(scene_id: UUID, request: Request, x_graphvoice_session: session_header) -> SceneResponse:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry:
        raise HTTPException(404, "EXPIRED_SCENE")
    return SceneResponse(scene=entry.parsed.scene, request_id=request.state.request_id)


@app.get(
    "/v1/scenes/{scene_id}/evidence/{id}",
    responses={200: {"content": {"image/png": {}}}},
    response_class=Response,
)
def artifact(scene_id: UUID, id: str, x_graphvoice_session: session_header) -> Response:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry or id not in entry.parsed.artifacts:
        raise HTTPException(404, "EXPIRED_SCENE")
    return Response(
        entry.parsed.artifacts[id],
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.post("/v1/scenes/{scene_id}/corrections")
def correction(
    scene_id: UUID,
    request: Request,
    data: TeacherInput,
    x_graphvoice_session: session_header,
) -> SceneResponse:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry:
        raise HTTPException(404, "EXPIRED_SCENE")
    try:
        corrected = correct(entry.parsed, data)
    except QualityError as error:
        raise HTTPException(422, str(error)) from None
    if not store.add(corrected, parent_id=scene_id):
        raise HTTPException(404, "EXPIRED_SCENE")
    return SceneResponse(scene=corrected.scene, request_id=request.state.request_id)


@app.get("/v1/scenes/{scene_id}/trace")
def trace(scene_id: UUID, x_graphvoice_session: session_header) -> list[TracePoint]:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry:
        raise HTTPException(404, "EXPIRED_SCENE")
    return trace_points(entry.parsed.scene)


@app.post("/v1/scenes/{scene_id}/questions")
def ask(
    scene_id: UUID,
    data: Question,
    x_graphvoice_session: session_header,
    x_graphvoice_use_provider: model_header = False,
) -> Result:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry:
        raise HTTPException(404, "EXPIRED_SCENE")
    scene = entry.parsed.scene
    previous = store.result(scene_id, x_graphvoice_session, data.previous_result_id)
    intent = understand(data.text, scene, previous)
    if (
        x_graphvoice_use_provider
        and intent.intent == "unsupported"
        and not beyond_scope(data.text)
        and scene.quality.status == "ready"
        and providers.capabilities().intent_provider
    ):
        try:
            candidate = providers.parse_intent(
                data.text,
                scene,
                {
                    "scene_id": str(scene_id),
                    "has_previous_result": previous is not None,
                },
            )
            if candidate.intent == "clarify" or candidate.needs_clarification:
                intent = clarify("請說明要查哪一條線和哪個 x。")
            elif candidate.intent in {
                "overview",
                "list_series",
                "intersection",
                "last_result_component",
                "read_y",
                "compare_at_x",
                "compare_slope",
                "axis_intercept",
            }:
                intent = candidate
        except ProviderUnavailable:
            pass
    result = answer(scene, intent, previous)
    if not store.save_result(scene_id, x_graphvoice_session, result):
        raise HTTPException(404, "EXPIRED_SCENE")
    return result


@app.delete("/v1/scenes/{scene_id}", status_code=204, response_class=Response)
def delete_scene(scene_id: UUID, x_graphvoice_session: session_header) -> Response:
    store.delete(scene_id, x_graphvoice_session)
    return Response(status_code=204)


@app.post("/v1/transcriptions")
def transcribe(x_graphvoice_session: session_header, audio: Annotated[UploadFile, File()]) -> Transcript:
    if not voice_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        clip = audio.file.read(MAX_AUDIO_BYTES + 1)
        if len(clip) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "REQUEST_TOO_LARGE")
        return providers.transcribe(clip, audio.content_type or "")
    except ValueError:
        raise HTTPException(400, "AUDIO_INVALID") from None
    except ProviderUnavailable:
        raise HTTPException(503, "PROVIDER_UNAVAILABLE") from None
    finally:
        voice_slots.release()


@app.post("/v1/speech", responses={200: {"content": {"audio/wav": {}}}}, response_class=Response)
def speech(data: SpeechRequest, x_graphvoice_session: session_header) -> Response:
    result = store.result(data.scene_id, x_graphvoice_session, data.result_id)
    if not result:
        raise HTTPException(404, "EXPIRED_RESULT")
    if not voice_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        sound = providers.speak(result.speech_text)
    except ProviderUnavailable:
        raise HTTPException(503, "PROVIDER_UNAVAILABLE") from None
    finally:
        voice_slots.release()
    return Response(sound, media_type="audio/wav", headers={"Cache-Control": "no-store"})

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import PurePath
from threading import BoundedSemaphore
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import Field
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import board, desktop_voice
from .evaluation_summary import EvaluationSummary, load_summary
from .examples import EXAMPLES, example_png, examples
from .exploration import trace_points
from .intent import ai_may_help, check_ai_intent, clarify, understand
from .math_engine import QualityError, answer
from .providers import MAX_AUDIO_BYTES, Providers, ProviderUnavailable
from .scenes import SceneStore, correct
from .schemas import (
    Capabilities,
    ExampleInfo,
    Intent,
    OpenAISettings,
    OpenAIStatus,
    Question,
    Result,
    Scene,
    SceneResponse,
    SpeechRequest,
    TeacherInput,
    TracePoint,
    Transcript,
)
from .session_openai import OpenAISessions, SessionProvider
from .touch import TouchReading, read_graph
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
    "LOCKED": "請先輸入網站密碼。",
    "INCORRECT_PASSWORD": "密碼錯誤，請再試一次。",
    "UNAVAILABLE": "網站目前無法使用。",
    "FORBIDDEN": "請從同一個網站操作。",
    "VOICE_DISABLED": "此操作只限桌面版。",
    "VOICE_UNSUPPORTED": "此平台不支援自動安裝語音。",
    "VOICE_CANCELLED": "已取消系統管理員授權，未安裝語音。",
    "VOICE_NETWORK": "無法連線至 Windows Update，請檢查網路。",
    "VOICE_FAILED": "系統操作失敗。請檢查網路與系統權限，或手動開啟系統設定。",
    "VOICE_PENDING": "可能仍在安裝，本次執行不再啟動安裝。請檢查系統設定或重新開機後再試。",
    "VOICE_TIMEOUT": "等候系統回應逾時，無法確認結果。請先檢查系統設定。",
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
line_names_form = Annotated[list[Annotated[str, Field(max_length=200)]], Form(max_length=2)]
model_header = Annotated[bool, Header(alias="X-GraphVoice-Use-Provider")]
config_header = Annotated[UUID | None, Header(alias="X-GraphVoice-OpenAI-Config")]
ALLOW_SESSION_OPENAI = os.getenv("GRAPHVOICE_ALLOW_SESSION_OPENAI", "").lower() == "true"
try:
    scene_ttl = max(1, min(1800, int(os.getenv("GRAPHVOICE_SESSION_TTL_SECONDS", "1800"))))
except ValueError:
    scene_ttl = 1800
store = SceneStore(ttl=scene_ttl)
session_openai = OpenAISessions(ttl=scene_ttl)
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
                "retryable": status in {429, 503} and code != "VOICE_PENDING",
            }
        },
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def _local_session_enabled(scope: Scope, headers: Headers) -> bool:
    client = scope.get("client")
    return bool(
        ALLOW_SESSION_OPENAI
        and client and client[0] in {"127.0.0.1", "::1"}
        and headers.get("host", "").split(":")[0] in {"127.0.0.1", "localhost"}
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

        uses_settings = scope["path"].startswith("/v1/session/openai") or "x-graphvoice-openai-config" in headers
        if uses_settings and (
            not _local_session_enabled(scope, headers)
            or origin not in ORIGINS
            or len(headers.getlist("origin")) != 1
        ):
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
            "/v1/touch/read": MAX_IMAGE_BYTES + 65_536,
            "/v1/touch/board": MAX_IMAGE_BYTES + 65_536,
            "/v1/transcriptions": MAX_AUDIO_BYTES + 65_536,
        }.get(scope["path"], 32_768)
        await limited_body(self.app, scope, receive, uncached, request_id, limit)


async def limited_body(
    app: ASGIApp, scope: Scope, receive: Receive, send: Send, request_id: str, limit: int
) -> None:
    headers = Headers(scope=scope)
    length = headers.get("content-length")
    if length and (len(length) > 12 or not length.isdecimal() or int(length) > limit):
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

    await app(scope, buffered, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    async def sweep() -> None:
        while True:
            await asyncio.sleep(min(store.ttl, 30))
            store.purge()
            session_openai.purge()

    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        session_openai.close()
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
    allow_headers=[
        "Content-Type", "X-GraphVoice-Session", "X-GraphVoice-Use-Provider", "X-GraphVoice-OpenAI-Config",
    ],
    expose_headers=["X-GraphVoice-OpenAI-Remaining", "X-GraphVoice-OpenAI-Result"],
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
def capabilities(request: Request) -> Capabilities:
    return providers.capabilities().model_copy(
        update={
            "session_openai": _local_session_enabled(request.scope, request.headers),
            "platform": desktop_voice.platform() if providers.desktop else None,
        }
    )


@app.post("/v1/desktop/voice/install")
async def install_voice(request: Request) -> desktop_voice.VoiceResult:
    if not providers.desktop:
        raise HTTPException(404, "VOICE_DISABLED")
    if (
        not _local_session_enabled(request.scope, request.headers)
        or request.headers.getlist("origin") != [f"http://{request.headers['host']}"]
        or request.headers.get("sec-fetch-site") != "same-origin"
        or request.headers.get("x-graphvoice-voice") != "1"
    ):
        raise HTTPException(403, "ORIGIN_FORBIDDEN")
    if request.url.query or await request.body():
        raise HTTPException(400, "INVALID_INPUT")
    return await asyncio.to_thread(desktop_voice.install)


@app.post("/v1/session/openai")
def configure_openai(
    request: Request, x_graphvoice_session: session_header, data: OpenAISettings
) -> OpenAIStatus:
    status = session_openai.configure(x_graphvoice_session, request.headers["origin"], data)
    if status is None:
        raise HTTPException(429, "CAPACITY")
    return status


@app.delete("/v1/session/openai", status_code=204, response_class=Response)
def clear_openai(request: Request, x_graphvoice_session: session_header) -> Response:
    session_openai.delete(x_graphvoice_session, request.headers["origin"])
    return Response(status_code=204)


def _select_provider(
    request: Request, session: UUID, config_id: UUID | None, consent: bool
) -> Providers | None:
    if not consent:
        return None
    if config_id is not None:
        # A stale selection must never switch to the administrator's credentials.
        return session_openai.get(session, request.headers["origin"], config_id)
    return providers


def _session_feedback(
    response: Response, provider: Providers | None, config_id: UUID | None, outcome: str
) -> None:
    if config_id is None:
        return
    remaining = provider.remaining() if isinstance(provider, SessionProvider) else 0
    response.headers["X-GraphVoice-OpenAI-Remaining"] = str(remaining)
    response.headers["X-GraphVoice-OpenAI-Result"] = outcome if provider else "inactive"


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
    response: Response,
    x_graphvoice_session: session_header,
    image: Annotated[UploadFile, File()],
    x_graphvoice_use_provider: model_header = False,
    x_graphvoice_openai_config: config_header = None,
) -> SceneResponse:
    if not vision_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        try:
            normalized = normalize(image.file.read(MAX_IMAGE_BYTES + 1))
        except ImageError as error:
            raise HTTPException(error.status, error.code) from None
        parsed = parse(normalized, _title(image.filename), x_graphvoice_session)
        selected = _select_provider(
            request, x_graphvoice_session, x_graphvoice_openai_config, x_graphvoice_use_provider
        )
        outcome = "local"
        if selected and selected.capabilities().vision_provider:
            try:
                hints = selected.extract_candidates(parsed.artifacts["image"])
                from .vision import enrich_candidates

                parsed = enrich_candidates(parsed, hints, selected.model)
                outcome = "completed"
            except ProviderUnavailable:
                outcome = "failed"
        _session_feedback(response, selected, x_graphvoice_openai_config, outcome)
        if not store.add(parsed):
            raise HTTPException(429, "CAPACITY")
        return SceneResponse(scene=parsed.scene, request_id=request.state.request_id)
    finally:
        vision_slots.release()


@app.post("/v1/touch/read", response_model_exclude_none=True)
def read_touch(
    request: Request,
    response: Response,
    x_graphvoice_session: session_header,
    image: Annotated[UploadFile, File()],
    x_graphvoice_use_provider: model_header = False,
    x_graphvoice_openai_config: config_header = None,
) -> TouchReading:
    if not vision_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        normalized = normalize(image.file.read(MAX_IMAGE_BYTES + 1))
        selected = _select_provider(
            request, x_graphvoice_session, x_graphvoice_openai_config, x_graphvoice_use_provider
        )
        if not (selected and selected.capabilities().vision_provider):
            return read_graph(normalized, x_graphvoice_session)
        outcome = "completed"
        try:
            return read_graph(normalized, x_graphvoice_session, selected.locate, selected.model)
        except ProviderUnavailable:
            outcome = "failed"
            return read_graph(normalized, x_graphvoice_session)
        finally:
            _session_feedback(response, selected, x_graphvoice_openai_config, outcome)
    except ImageError as error:
        raise HTTPException(error.status, error.code) from None
    finally:
        vision_slots.release()


app.include_router(board.router)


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
    request: Request,
    response: Response,
    scene_id: UUID,
    data: Question,
    x_graphvoice_session: session_header,
    x_graphvoice_use_provider: model_header = False,
    x_graphvoice_openai_config: config_header = None,
) -> Result:
    entry = store.get(scene_id, x_graphvoice_session)
    if not entry:
        raise HTTPException(404, "EXPIRED_SCENE")
    scene = entry.parsed.scene
    previous = store.result(scene_id, x_graphvoice_session, data.previous_result_id)
    selected = _select_provider(
        request, x_graphvoice_session, x_graphvoice_openai_config, x_graphvoice_use_provider
    )
    result, outcome = resolve_question(scene, data, previous, selected)
    _session_feedback(response, selected, x_graphvoice_openai_config, outcome)
    if not store.save_result(scene_id, x_graphvoice_session, result):
        raise HTTPException(404, "EXPIRED_SCENE")
    return result


def resolve_question(
    scene: Scene, data: Question, previous: Result | None, selected: Providers | None
) -> tuple[Result, str]:
    intent = understand(data.text, scene, previous)
    outcome = "local"
    if (
        selected
        and intent.intent in {"unsupported", "clarify"}
        and ai_may_help(data.text)
        and scene.quality.status == "ready"
        and selected.capabilities().intent_provider
    ):
        try:
            candidate = selected.parse_intent(
                data.text,
                scene,
                {
                    "scene_id": str(scene.scene_id),
                    "has_previous_result": previous is not None,
                    # 只帶上一題問了什麼，不帶答案數值。
                    "previous_query": previous.intent.model_dump(include={"intent", "series_ids", "x"})
                    if previous and previous.status == "answered"
                    else None,
                },
            )
            outcome = "completed"
            if candidate.intent == "clarify" or candidate.needs_clarification:
                if intent.intent == "unsupported":
                    intent = clarify("請說明要查哪一條線和哪個 x。")
            elif candidate.intent != "unsupported":
                read = Intent.model_validate(candidate.model_dump(exclude={"line_words"}))
                intent = check_ai_intent(read, candidate.line_words, data.text, scene, previous) or intent
        except ProviderUnavailable:
            outcome = "failed"
    return answer(scene, intent, previous), outcome


@app.delete("/v1/scenes/{scene_id}", status_code=204, response_class=Response)
def delete_scene(scene_id: UUID, x_graphvoice_session: session_header) -> Response:
    store.delete(scene_id, x_graphvoice_session)
    return Response(status_code=204)


@app.post("/v1/transcriptions")
def transcribe(
    x_graphvoice_session: session_header, audio: Annotated[UploadFile, File()], line_names: line_names_form = ()
) -> Transcript:
    return transcribe_clip(audio, providers, line_names)


def transcribe_clip(audio: UploadFile, provider: Providers, line_names: list[str]) -> Transcript:
    if not voice_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        clip = audio.file.read(MAX_AUDIO_BYTES + 1)
        if len(clip) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "REQUEST_TOO_LARGE")
        return provider.transcribe(clip, audio.content_type or "", line_names)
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
    return render_speech(result, providers)


def render_speech(result: Result, provider: Providers) -> Response:
    if not voice_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        sound = provider.speak(result.speech_text)
    except ProviderUnavailable:
        raise HTTPException(503, "PROVIDER_UNAVAILABLE") from None
    finally:
        voice_slots.release()
    return Response(sound, media_type="audio/wav", headers={"Cache-Control": "no-store"})

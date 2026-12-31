"""Public Vercel entry point. No local administration routes or persistent scene store."""

import base64
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from pydantic import Field, SecretStr

from . import board, main
from .exploration import trace_points
from .main import session_header
from .math_engine import QualityError
from .providers import Providers
from .scenes import correct
from .schemas import (
    Capabilities,
    Model,
    Question,
    Result,
    Scene,
    SceneResponse,
    SpeechRequest,
    TeacherInput,
    TracePoint,
    Transcript,
)
from .touch import TouchReading, read_graph
from .vision import ImageError, Parsed, normalize, parse
from .web_security import MAX_BODY, MAX_TOKEN, WebBoundary, WebSecurity

security = WebSecurity()
providers = Providers(web=True)
app = FastAPI(title="GraphVoice Web", openapi_url=None, redirect_slashes=False)
app.add_middleware(WebBoundary, security=security)
app.exception_handler(HTTPException)(main.http_error)
app.exception_handler(RequestValidationError)(main.bad_schema)


class Unlock(Model):
    password: SecretStr = Field(max_length=512, repr=False)


class SignedScene(SceneResponse):
    scene_token: str
    masks: dict[str, str]


class SceneToken(Model):
    scene_token: str = Field(max_length=MAX_TOKEN)


class CorrectionRequest(SceneToken):
    correction: TeacherInput


class SignedQuestion(SceneToken, Question):
    result_token: str | None = Field(default=None, max_length=MAX_TOKEN)


class SignedAnswer(Model):
    result: Result
    result_token: str


class SignedSpeech(SceneToken, SpeechRequest):
    result_token: str = Field(max_length=MAX_TOKEN)


@app.post("/api/unlock", status_code=204)
def unlock(request: Request, data: Unlock) -> Response:
    peer = request.headers.get("x-vercel-forwarded-for") or (request.client.host if request.client else "")
    cookie = security.unlock(data.password.get_secret_value(), peer)
    response = Response(status_code=204)
    response.headers["set-cookie"] = security.cookie_header(cookie)
    return response


@app.get("/api/session", status_code=204)
def session() -> Response:
    return Response(status_code=204)


@app.get("/api/v1/capabilities")
def capabilities() -> Capabilities:
    return providers.capabilities()


app.get("/api/healthz")(main.health)
app.get("/api/v1/examples")(main.list_examples)
app.get("/api/v1/examples/{id}", response_class=Response)(main.get_example)
app.get("/api/v1/evaluation-summary")(main.evaluation_summary)


def signed_scene(request: Request, parsed: Parsed) -> SignedScene:
    masks = {
        name: base64.b64encode(data).decode()
        for name, data in parsed.artifacts.items()
        if name in {"mask-1", "mask-2"}
    }
    result = SignedScene(
        request_id=request.state.request_id,
        scene=parsed.scene,
        masks=masks,
        scene_token=security.seal(request.state.login, parsed.scene),
    )
    if len(result.model_dump_json().encode()) > MAX_BODY:
        raise HTTPException(413, "REQUEST_TOO_LARGE")
    return result


@app.post("/api/v1/scenes")
def create_scene(
    request: Request, x_graphvoice_session: session_header, image: Annotated[UploadFile, File()]
) -> SignedScene:
    if not main.vision_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        normalized = normalize(image.file.read(MAX_BODY))
        parsed = parse(normalized, main._title(image.filename), x_graphvoice_session)
        return signed_scene(request, parsed)
    except ImageError as error:
        raise HTTPException(error.status, error.code) from None
    finally:
        main.vision_slots.release()


@app.post("/api/v1/touch/read", response_model_exclude_none=True)
def read_touch(x_graphvoice_session: session_header, image: Annotated[UploadFile, File()]) -> TouchReading:
    if not main.vision_slots.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        return read_graph(normalize(image.file.read(MAX_BODY)), x_graphvoice_session)
    except ImageError as error:
        raise HTTPException(error.status, error.code) from None
    finally:
        main.vision_slots.release()


app.include_router(board.router, prefix="/api")


@app.post("/api/v1/scenes/{scene_id}")
def read_scene(
    request: Request, scene_id: UUID, x_graphvoice_session: session_header, data: SceneToken
) -> SceneResponse:
    scene = security.restore(request.state.login, data.scene_token, Scene, scene_id, x_graphvoice_session)
    return SceneResponse(scene=scene, request_id=request.state.request_id)


@app.post("/api/v1/scenes/{scene_id}/trace")
def trace(
    request: Request, scene_id: UUID, x_graphvoice_session: session_header, data: SceneToken
) -> list[TracePoint]:
    return trace_points(read_scene(request, scene_id, x_graphvoice_session, data).scene)


@app.post("/api/v1/scenes/{scene_id}/corrections")
def correction(
    request: Request, scene_id: UUID, x_graphvoice_session: session_header, data: CorrectionRequest
) -> SignedScene:
    parent = read_scene(request, scene_id, x_graphvoice_session, data).scene
    try:
        return signed_scene(request, correct(Parsed(parent, {}), data.correction))
    except QualityError as error:
        raise HTTPException(422, str(error)) from None


def verified_result(request: Request, token: str, scene: Scene, result_id: UUID) -> Result:
    result = security.restore(request.state.login, token, Result, scene.scene_id, scene.session_id)
    if result.result_id != result_id:
        raise HTTPException(404, "EXPIRED_RESULT")
    return result


@app.post("/api/v1/scenes/{scene_id}/questions")
def ask(
    request: Request, scene_id: UUID, x_graphvoice_session: session_header, data: SignedQuestion
) -> SignedAnswer:
    scene = read_scene(request, scene_id, x_graphvoice_session, data).scene
    previous = None
    if data.previous_result_id:
        previous = verified_result(request, data.result_token or "", scene, data.previous_result_id)
    result, _ = main.resolve_question(scene, data, previous, providers)
    return SignedAnswer(result=result, result_token=security.seal(request.state.login, result))


@app.delete("/api/v1/scenes/{scene_id}", status_code=204)
def delete_scene(
    request: Request, scene_id: UUID, x_graphvoice_session: session_header, data: SceneToken
) -> Response:
    # The tab owns the only copy. A copied token is still valid until expiry.
    read_scene(request, scene_id, x_graphvoice_session, data)
    return Response(status_code=204)


@app.post("/api/v1/transcriptions")
def transcribe(
    x_graphvoice_session: session_header,
    audio: Annotated[UploadFile, File()],
    line_names: main.line_names_form = (),
) -> Transcript:
    return main.transcribe_clip(audio, providers, line_names)


@app.post("/api/v1/speech", response_class=Response)
def speech(request: Request, x_graphvoice_session: session_header, data: SignedSpeech) -> Response:
    scene = read_scene(request, data.scene_id, x_graphvoice_session, data).scene
    result = verified_result(request, data.result_token, scene, data.result_id)
    response = main.render_speech(result, providers)
    if len(response.body) > MAX_BODY:
        raise HTTPException(413, "REQUEST_TOO_LARGE")
    return response

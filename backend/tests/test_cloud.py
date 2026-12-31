"""Hosted API integration tests. Only synthetic images and offline OpenAI transports."""

import base64
import io
import json
import subprocess
import sys
import time
import wave
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cloud, main
from app.providers import Providers
from app.schemas import Scene
from app.web_security import COOKIE, MAX_BODY, NS, WebSecurity

ORIGIN = "https://demo.invalid"
PASSWORD = "測試用密碼"
KEY = "test-signing-only-" * 3
LOGIN = "/api/unlock"
SCENES = "/api/v1/scenes"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(cloud.security, "password", PASSWORD.encode())
    monkeypatch.setattr(cloud.security, "key", KEY.encode())
    monkeypatch.setattr(cloud.security, "failures", OrderedDict())
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("GRAPHVOICE_REQUEST_BUDGET", "0")
    monkeypatch.setenv("GRAPHVOICE_AI_ENABLED", "false")
    for name in ("GRAPHVOICE_ASR_MODEL", "GRAPHVOICE_TTS_MODEL", "GRAPHVOICE_OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cloud, "providers", Providers(web=True))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("unexpected network"))
    with TestClient(
        cloud.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-GraphVoice-Session": str(uuid4())}
    ) as connection:
        yield connection


def login(client):
    response = client.post(LOGIN, json={"password": PASSWORD})
    assert response.status_code == 204 and response.content == b""
    header = response.headers["set-cookie"].lower()
    assert all(part in header for part in ["secure", "httponly", "samesite=strict", "path=/"])
    assert PASSWORD not in header and "domain=" not in header
    return client.cookies[COOKIE]


def upload(client):
    image = client.get("/api/v1/examples/crossing")
    assert image.status_code == 200
    response = client.post(SCENES, files={"image": ("sample.png", image.content, "image/png")})
    assert response.status_code == 200 and len(response.content) < MAX_BODY
    data = response.json()
    assert data["scene"]["quality"]["status"] == "ready"
    assert base64.b64decode(data["masks"]["mask-1"]).startswith(b"\x89PNG")
    assert "image" not in data["masks"]
    return data


def test_closed_and_password_throttle(client, monkeypatch, caplog):
    for path in ["/api/session", "/api/v1/examples", "/api/healthz", "/api/v1/capabilities"]:
        assert client.get(path).status_code == 401
    assert client.post(SCENES, content=b"bad").status_code == 401
    for _ in range(20):
        response = client.post(LOGIN, json={"password": "bad-secret"})
        assert response.status_code == 403 and "bad-secret" not in response.text
        assert "set-cookie" not in response.headers
    assert client.post(LOGIN, json={"password": PASSWORD}).status_code == 429
    other = client.post(LOGIN, json={"password": PASSWORD}, headers={"x-vercel-forwarded-for": "192.0.2.1"})
    assert other.status_code == 204
    assert "bad-secret" not in caplog.text and PASSWORD not in caplog.text
    assert cloud.providers._calls == 0
    monkeypatch.setenv("GRAPHVOICE_LOCAL_DEV", "1")
    for field in ["password", "key"]:
        with monkeypatch.context() as changes:
            changes.setattr(cloud.security, field, b"")
            assert client.post(LOGIN, json={"password": PASSWORD}).status_code == 503
            assert client.get("/api/session").status_code == 503


def test_cookie_cross_site_and_body_boundary(client):
    for headers in [{"Origin": "https://other.invalid"}, {"Origin": "null"}, {"Sec-Fetch-Site": "same-site"}]:
        assert client.post(LOGIN, json={"password": PASSWORD}, headers=headers).status_code == 403
    cookie = login(client)
    assert client.get("/api/session").status_code == 204
    assert client.get("/api/v1/examples", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/v1/examples").headers["cache-control"] == "private, no-store"
    assert client.post("/api/v1/session/openai", json={}).status_code == 404
    assert client.post(SCENES, headers={"Content-Length": str(MAX_BODY + 1)}).status_code == 413
    assert client.post(SCENES, content=iter([b"a" * MAX_BODY, b"b"])).status_code == 413
    assert client.post(SCENES, headers={"Origin": "https://other.invalid"}).status_code == 403
    payload = f"{time.time_ns() - 1}.{cookie.split('.')[1]}"
    expired = payload + "." + cloud.security.sign("login", payload)
    for invalid in (cookie[:-1] + ("a" if cookie[-1] != "a" else "b"), expired, "not-a-ticket"):
        assert client.get("/api/session", headers={"Cookie": f"{COOKIE}={invalid}"}).status_code == 401
    del client.headers["Origin"]
    assert client.get("/api/session").status_code == 204
    assert client.post(LOGIN, json={"password": PASSWORD}).status_code == 403


def test_no_key_disables_web_voice(client, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setattr(cloud, "providers", Providers(web=True))
    login(client)
    caps = client.get("/api/v1/capabilities").json()
    assert caps["speech"] != "openai" and caps["transcription"] == "unavailable"
    assert not caps["intent_provider"] and not caps["vision_provider"]


def test_sliding_login_keeps_scene_and_answer(client, monkeypatch):
    monkeypatch.delenv("GRAPHVOICE_LOGIN_TTL_SECONDS", raising=False)
    assert WebSecurity().login_ttl == 43200
    monkeypatch.setenv("GRAPHVOICE_LOGIN_TTL_SECONDS", "120")
    monkeypatch.setattr(cloud.security, "login_ttl", WebSecurity().login_ttl)
    start = time.time_ns()
    monkeypatch.setattr(time, "time_ns", lambda: start)
    cookie = login(client)
    deadline, nonce, _ = cookie.split(".")
    assert int(deadline) == start + 120 * NS
    data = upload(client)
    path = SCENES + "/" + data["scene"]["scene_id"] + "/questions"
    body = {"scene_token": data["scene_token"]}
    answer = client.post(path, json=body | {"text": "線 A 在 x=2 的 y 是多少？"}).json()
    follow = body | {
        "text": "另一條呢？",
        "previous_result_id": answer["result"]["result_id"],
        "result_token": answer["result_token"],
    }
    monkeypatch.setattr(time, "time_ns", lambda: start + 60 * NS)
    assert "set-cookie" not in client.get("/api/session").headers
    monkeypatch.setattr(time, "time_ns", lambda: start + 61 * NS)
    renewed = client.get("/api/session")
    assert renewed.status_code == 204
    header = renewed.headers["set-cookie"].lower()
    assert all(part in header for part in ["max-age=120", "secure", "httponly", "samesite=strict"])
    current = client.cookies[COOKIE]
    assert current != cookie and current.split(".")[1] == nonce
    monkeypatch.setattr(time, "time_ns", lambda: start + 121 * NS)
    for invalid in (cookie, current.replace(nonce, uuid4().hex)):
        denied = client.post(path, json=follow, headers={"Cookie": f"{COOKIE}={invalid}"})
        assert denied.status_code == 401 and "set-cookie" not in denied.headers
    assert client.post(path, json=follow | {"result_token": "bad"}).status_code == 404
    result = client.post(path, json=follow).json()["result"]
    assert result["status"] == "answered" and result["values"]["series_id"] == "series_b"
    assert result["values"]["x"] == 2
    monkeypatch.setattr(time, "time_ns", lambda: start + 181 * NS)
    assert client.get("/api/session").status_code == 401


def test_stateless_corrections_and_token_boundaries(client):
    cookie = login(client)
    data = upload(client)
    token = data["scene_token"]
    scene = data["scene"]
    path = SCENES + "/" + scene["scene_id"]
    body = {"scene_token": token}
    assert client.post(path, json=body).json()["scene"] == scene
    assert len(client.post(path + "/trace", json=body).json()) == 11
    assert client.post(path, json=body, headers={"X-GraphVoice-Session": str(uuid4())}).status_code == 404
    assert client.post(SCENES + "/" + str(uuid4()), json=body).status_code == 404
    stale = Scene.model_validate(scene).model_copy(update={"created_at": datetime(2000, 1, 1, tzinfo=UTC)})
    for bad in [token + "x", "x" + token[1:], cloud.security.seal(cookie.split(".")[1], stale)]:
        assert client.post(path, json={"scene_token": bad}).status_code == 404
    manual = {
        "plot_box_px": scene["plot_box_px"],
        **{
            f"{axis}_ticks": [
                {"pixel": t["pixel"], "value": t["value"]} for t in scene["axes"][axis]["anchors"]
            ]
            for axis in ["x", "y"]
        },
        "series": [
            {"display_name": s["display_name"], "points": s["pixel_endpoints"], "color_hex": s["color_hex"]}
            for s in scene["series"]
        ],
        "reason": "確認刻度與兩條直線",
        "confirmed": True,
    }
    child = client.post(path + "/corrections", json=body | {"correction": manual}).json()
    assert child["scene"]["quality"]["threshold_results"]["tick_residual_limits"] == {}
    assert child["scene"]["input_mode"] == "teacher_prepared"
    assert child["scene"]["created_at"] == scene["created_at"]
    assert client.post(path, json={"scene_token": child["scene_token"]}).status_code == 404
    assert client.request("DELETE", path, json=body).status_code == 204
    login(client)
    assert client.post(path, json=body).status_code == 404


def test_fresh_process_followup(client, monkeypatch):
    cookie = login(client)
    data = upload(client)
    path = SCENES + "/" + data["scene"]["scene_id"] + "/questions"
    body = {"scene_token": data["scene_token"]}
    first = client.post(path, json=body | {"text": "交點在哪裡？"}).json()["result"]
    assert first["status"] == "answered" and first["values"]["x"] == pytest.approx(0.36, abs=0.1)
    second = client.post(path, json=body | {"text": "線 A 在 x=2 的 y 是多少？"}).json()
    assert second["result"]["values"]["series_id"] == "series_a"
    assert not any(str(key) == data["scene"]["scene_id"] for key in main.store.entries)
    payload = body | {
        "text": "另一條呢？",
        "previous_result_id": second["result"]["result_id"],
        "result_token": second["result_token"],
    }
    assert client.post(path, json=payload | {"result_token": "broken"}).status_code == 404
    monkeypatch.setenv("GRAPHVOICE_PASSWORD", PASSWORD)
    monkeypatch.setenv("GRAPHVOICE_SIGNING_KEY", KEY)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    script = """
import json,sys
from fastapi.testclient import TestClient
from app.cloud import app
origin, path, headers, payload = json.load(sys.stdin)
with TestClient(app, base_url=origin, headers=headers) as c:
    reply = c.post(path, json=payload)
    assert reply.status_code == 200
    print(json.dumps(reply.json()["result"]))
"""
    headers = {
        "Origin": ORIGIN,
        "Cookie": f"{COOKIE}={cookie}",
        "X-GraphVoice-Session": client.headers["X-GraphVoice-Session"],
    }
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
        cwd=Path(main.__file__).resolve().parents[1],
        input=json.dumps([ORIGIN, path, headers, payload]),
        timeout=45,
    )
    follow = json.loads(completed.stdout)
    assert follow["status"] == "answered" and follow["values"]["series_id"] == "series_b"
    assert follow["values"]["x"] == 2
    for result in (first, second["result"], follow):
        print(result["display_text"])


def wav(seconds):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(bytes(32000 * seconds))
    return buf.getvalue()


def test_openai_wire_contract_and_signed_speech(client, monkeypatch):
    login(client)
    caps = client.get("/api/v1/capabilities").json()
    assert caps["transcription"] == caps["speech"] == "openai"
    assert caps["intent_provider"] and not caps["vision_provider"] and not caps["session_openai"]
    calls = []

    def offline(_, request):
        assert request.url.host == "api.openai.com"
        assert request.headers["authorization"] == "Bearer sk-test-not-a-real-key"
        calls.append(request.url.path)
        content = request.read()
        if request.url.path == "/v1/audio/transcriptions":
            assert b"gpt-transcribe" in content and b"languages[]" in content and b"zh-tw" in content
            assert wav(1) in content
            assert content.count(b'name="keywords[]"') == 4 and "甲線".encode() in content
            return httpx.Response(200, json={"text": "兩線交點"})
        if request.url.path == "/v1/audio/speech":
            body = json.loads(content)
            assert body["model"] == "gpt-4o-mini-tts" and body["response_format"] == "wav"
            assert "台灣" in body["instructions"] and body["input"] == answer["result"]["speech_text"]
            return httpx.Response(200, content=wav(1), headers={"Content-Type": "audio/wav"})
        assert request.url.path == "/v1/responses"
        body = json.loads(content)
        assert body["store"] is False and body["model"] == "gpt-5.4-mini" and b"input_image" not in content
        intent = {"intent": "intersection", "series_ids": ["series_a", "series_b"]}
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [{"content": [{"type": "output_text", "text": json.dumps(intent)}]}],
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    data = upload(client)
    scene_id = data["scene"]["scene_id"]
    path = SCENES + "/" + scene_id + "/questions"
    body = {"scene_token": data["scene_token"]}
    answer = client.post(path, json=body | {"text": "交點在哪裡？"}).json()
    assert not calls
    for seconds in [31, 1, 1]:
        response = client.post(
            "/api/v1/transcriptions",
            files={"audio": ("a.wav", wav(seconds), "audio/wav")},
            data={"line_names": ["甲線", "乙線"]},
        )
        if seconds > 30:
            assert response.status_code == 400
        else:
            assert response.json()["text"] == "兩線交點"
    speech = body | {
        "scene_id": scene_id,
        "result_id": answer["result"]["result_id"],
        "result_token": answer["result_token"],
    }
    assert client.post("/api/v1/speech", json=speech | {"result_id": str(uuid4())}).status_code == 404
    assert client.post("/api/v1/speech", json=speech | {"result_token": "invalid"}).status_code == 404
    assert client.post("/api/v1/speech", json=speech).content == wav(1)
    inferred = client.post(path, json=body | {"text": "它們在哪裡碰面？"}).json()["result"]
    assert inferred["values"] == answer["result"]["values"] and inferred["status"] == "answered"
    assert calls == ["/v1/audio/transcriptions"] * 2 + ["/v1/audio/speech", "/v1/responses"]
    assert not cloud.providers.usage


def test_touch_needs_a_login_and_never_calls_a_model(client):
    image = {"image": ("a.png", main.example_png("crossing"), "image/png")}
    axes = {"x_axis": '{"min":0,"max":6,"tick":1}', "y_axis": '{"min":0,"max":4,"tick":1}'}
    assert client.post("/api/v1/touch/read", files=image).status_code == 401
    assert client.post("/api/v1/touch/board", files=image, data=axes).status_code == 401
    login(client)
    # The fixture fails on any outgoing request, so this also proves the picture stays here.
    body = client.post("/api/v1/touch/read", files=image, headers={"X-GraphVoice-Use-Provider": "true"}).json()
    assert body["status"] == "ready" and body["sheet_svg"].startswith("<svg")
    refused = client.post("/api/v1/touch/board", files=image, data=axes)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "MARKERS_INSUFFICIENT")

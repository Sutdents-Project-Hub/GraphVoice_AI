"""Local contract tests only. No OpenAI service or user credentials."""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import main, session_openai
from app.examples import example_png
from app.providers import ProviderUnavailable
from app.schemas import OpenAISettings
from app.session_openai import OpenAISessions

ORIGIN = "http://127.0.0.1:3215"
PATH = "/v1/session/openai"
CONFIG = "X-GraphVoice-OpenAI-Config"
CONSENT = "X-GraphVoice-Use-Provider"
SESSION = "X-GraphVoice-Session"
KEY = "offline-placeholder"
REMAINING = "X-GraphVoice-OpenAI-Remaining"
OUTCOME = "X-GraphVoice-OpenAI-Result"


@pytest.fixture
def calls(monkeypatch):
    requests = []

    def offline(self, request):
        assert request.url == "https://api.openai.com/v1/responses"
        requests.append(request)
        return httpx.Response(401, text=KEY + " upstream failure")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    monkeypatch.setattr(main, "ALLOW_SESSION_OPENAI", True)
    monkeypatch.setattr(main, "session_openai", OpenAISessions(1800))
    return requests


def client(host="127.0.0.1", origin=ORIGIN):
    headers = {SESSION: str(uuid4())}
    if origin:
        headers["Origin"] = origin
    return TestClient(main.app, headers=headers, base_url=ORIGIN, client=(host, 1234))


@pytest.mark.parametrize("enabled,host,origin", [
    (False, "127.0.0.1", ORIGIN),
    (True, "192.0.2.1", ORIGIN),
    (True, "127.0.0.1", None),
    (True, "127.0.0.1", "null"),
    (True, "127.0.0.1", "http://127.0.0.1:4321"),
])
def test_forbidden_before_reading_credential(calls, monkeypatch, enabled, host, origin):
    monkeypatch.setattr(main, "ALLOW_SESSION_OPENAI", enabled)
    with client(host, origin) as api:
        for response in (
            api.post(PATH, json={"api_key": KEY}),
            api.delete(PATH),
            api.post("/v1/scenes", headers={CONFIG: str(uuid4()), CONSENT: "true"}),
        ):
            assert response.status_code == 403
            assert KEY not in response.text
        if origin == ORIGIN:
            assert not api.get("/v1/capabilities").json()["session_openai"]
    assert not calls


@pytest.mark.parametrize("invalid", [
    {"model": "other"}, {"effort": "high"}, {"budget": 21}, {"budget": 0}, {"budget": True},
    {"budget": 1.5}, {"budget": "5"}, {"api_key": " "}, {"api_key": KEY + "\n"}, {"api_key": "a" * 513},
])
def test_reject_invalid_settings_without_echo(calls, invalid):
    with client() as api:
        response = api.post(PATH, json={"api_key": KEY, **invalid})
        assert response.status_code == 422
        assert KEY not in response.text and "api_key" not in response.text
        assert response.headers["cache-control"] == "no-store"
    assert not calls


def test_per_tab_isolation_replacement_clear_and_expiry(calls, monkeypatch):
    now = 1
    monkeypatch.setattr(session_openai, "monotonic", lambda: now)
    sessions = main.session_openai
    with client() as api:
        caps = api.get("/v1/capabilities").json()
        assert caps["session_openai"]
        response = api.post(PATH, json={"api_key": KEY})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert KEY not in response.text and "api_key" not in response.text
        config = response.json()
        assert config["budget"] == 5 and config["model"] == "gpt-5.4-mini"
        session, selection = UUID(api.headers[SESSION]), UUID(config["config_id"])
        original = sessions.get(session, ORIGIN, selection)
        assert original and not sessions.get(session, "http://localhost:3215", selection)
        assert original.capabilities().speech == "browser"
        assert original.capabilities().transcription == "unavailable"
        with pytest.raises(ProviderUnavailable):
            original.speak("離線測試")
        other = uuid4()
        second = api.post(PATH, headers={SESSION: str(other)}, json={"api_key": KEY, "budget": 20})
        other_id = UUID(second.json()["config_id"])
        assert not sessions.get(other, ORIGIN, selection)
        assert not sessions.get(session, ORIGIN, other_id)
        assert api.delete(PATH, headers={SESSION: str(other)}).status_code == 204
        assert not sessions.get(other, ORIGIN, other_id)
        assert sessions.get(session, ORIGIN, selection) is original
        replaced = api.post(PATH, json={"api_key": KEY, "model": "gpt-5.4"})
        current = UUID(replaced.json()["config_id"])
        assert not sessions.get(session, ORIGIN, selection)
        assert not original._key
        assert sessions.get(session, ORIGIN, current)
        now += config["ttl_seconds"]
        assert not sessions.get(session, ORIGIN, current)
        assert api.get("/v1/capabilities").json() == caps
    assert not calls


def test_concurrent_limit_and_revocation(calls):
    sessions = OpenAISessions(ttl=100, capacity=1)
    settings = OpenAISettings(api_key=SecretStr(KEY), budget=2)
    session = uuid4()
    status = sessions.configure(session, ORIGIN, settings)
    assert status and not sessions.configure(uuid4(), ORIGIN, settings)
    adapter = sessions.get(session, ORIGIN, status.config_id)
    assert adapter

    def attempt(_):
        with pytest.raises(ProviderUnavailable):
            adapter._request("responses", model=adapter.model)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(attempt, range(10)))
    assert len(calls) == 2 and adapter.remaining() == 0
    assert KEY not in repr(adapter.usage)
    assert not sessions.get(session, ORIGIN, status.config_id)
    status = sessions.configure(session, ORIGIN, settings)
    adapter = sessions.get(session, ORIGIN, status.config_id)
    sessions.delete(session, ORIGIN)
    attempt(None)
    assert len(calls) == 2


def test_consent_local_refusal_and_shared_attempt_cap(calls, monkeypatch, caplog):
    monkeypatch.setattr(main.providers, "extract_candidates", lambda *args: pytest.fail("admin image"))
    monkeypatch.setattr(main.providers, "parse_intent", lambda *args: pytest.fail("admin intent"))
    with client() as api:
        caps = api.get("/v1/capabilities").json()
        status = api.post(PATH, json={"api_key": KEY, "model": "gpt-5.4", "budget": 2}).json()
        consent = {CONFIG: status["config_id"], CONSENT: "true"}
        image = {"image": ("image.png", example_png("crossing"))}
        local = api.post("/v1/scenes", files=image)
        assert local.json()["scene"]["quality"]["status"] == "ready"
        questions = "/v1/scenes/" + local.json()["scene"]["scene_id"] + "/questions"
        unclear = {"text": "大致情況如何"}
        assert api.post(questions, json=unclear, headers={CONFIG: status["config_id"]}).is_success
        for text in ("第二個交點？", "兩條線在哪裡相交？", "線 A 在 y=3 呢？"):
            response = api.post(questions, json={"text": text}, headers=consent)
            assert response.headers[OUTCOME] == "local" and response.headers[REMAINING] == "2"
        assert not calls
        result = api.post("/v1/scenes", files=image, headers=consent)
        assert result.json()["scene"]["quality"]["status"] == "ready"
        assert result.headers[REMAINING] == "1" and result.headers[OUTCOME] == "failed"
        assert KEY not in result.text and "upstream failure" not in result.text
        assert len(calls) == 1
        question = api.post(questions, json=unclear, headers=consent)
        assert question.headers[REMAINING] == "0" and question.headers[OUTCOME] == "failed"
        assert question.json()["status"] == "unsupported"
        assert KEY not in question.text and KEY not in caplog.text
        assert api.post(questions, json=unclear, headers=consent).headers[OUTCOME] == "inactive"
        assert api.delete(PATH).status_code == 204
        assert api.post(questions, json=unclear, headers=consent).headers[OUTCOME] == "inactive"
        assert api.get("/v1/capabilities").json() == caps
        assert len(calls) == 2
        for request in calls:
            assert request.headers["authorization"] == "Bearer " + KEY
            assert KEY not in str(request.url) and KEY.encode() not in request.content
            payload = json.loads(request.content)
            assert payload["model"] == "gpt-5.4" and payload["reasoning"] == {"effort": "low"}
            assert not payload["store"]
        assert b"input_image" in calls[0].content and b"image.png" not in calls[0].content
        assert b"input_image" not in calls[1].content and b"has_previous_result" in calls[1].content


def test_offline_responses_still_use_local_math_and_validated_intent(calls, monkeypatch):
    def reply(value):
        return {"status": "completed", "output": [{"content": [
            {"type": "output_text", "text": json.dumps(value)}
        ]}]}

    outputs = iter([
        reply({
            "coordinate_system": "original_pixels", "plot_box_px": None, "x_scale": "linear",
            "y_scale": "linear", "x_ticks": [{"pixel": 2, "value": 999, "raw_text": "999"}],
            "y_ticks": [], "legend": [],
        }),
        reply({"intent": "intersection", "series_ids": ["series_a", "series_b"]}),
        reply({"intent": "read_y", "series_ids": ["series_a"], "x": 99999, "line_words": "線誒"}),
        reply({"intent": "read_y", "series_ids": ["unknown"], "x": 2}),
        reply({"intent": "overview", "clarification_question": KEY}),
        {"usage": None},
    ])

    def offline(self, request):
        calls.append(request)
        return httpx.Response(200, json=next(outputs))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    with client() as api:
        status = api.post(PATH, json={"api_key": KEY, "budget": 6}).json()
        consent = {CONFIG: status["config_id"], CONSENT: "true"}
        image = {"image": ("image.png", example_png("crossing"))}
        result = api.post("/v1/scenes", files=image, headers=consent)
        scene = result.json()["scene"]
        assert scene["versions"]["model_id"] == "gpt-5.4-mini"
        assert any(e["source"] == "vlm_candidate" for e in scene["evidence"])
        assert result.headers[OUTCOME] == "completed"
        questions = "/v1/scenes/" + scene["scene_id"] + "/questions"
        local = api.post(questions, json={"text": "兩線交點？"}).json()
        assert local["status"] == "answered"
        unclear = {"text": "兩者匯合的位置在哪"}
        assisted = api.post(questions, json=unclear, headers=consent)
        assert assisted.headers[OUTCOME] == "completed"
        assert assisted.json()["values"] == local["values"]
        far = {"text": "X等於99999時，線誒的Y是多少？"}
        outside = api.post(questions, json=far, headers=consent)
        assert outside.json()["status"] == "out_of_domain"
        for _ in range(3):
            rejected = api.post(questions, json=unclear, headers=consent)
            assert rejected.headers[OUTCOME] == "failed"
            assert rejected.json()["status"] == "unsupported" and KEY not in rejected.text
        assert len(calls) == 6 and rejected.headers[REMAINING] == "0"

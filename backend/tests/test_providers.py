"""Offline adapter contract tests; these are not live model evaluations."""

import io
import json
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.providers import Candidates, Providers, ProviderUnavailable


def provider(monkeypatch, **env):
    for name in [
        "OPENAI_API_KEY",
        "GRAPHVOICE_AI_ENABLED",
        "GRAPHVOICE_REQUEST_BUDGET",
        "GRAPHVOICE_OPENAI_MODEL",
    ]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GRAPHVOICE_WHISPER_MODEL", "/nonexistent/model.bin")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Providers()


def cloud(monkeypatch, budget="1"):
    return provider(
        monkeypatch,
        OPENAI_API_KEY="offline-test-key",
        GRAPHVOICE_AI_ENABLED="true",
        GRAPHVOICE_REQUEST_BUDGET=budget,
        GRAPHVOICE_OPENAI_MODEL="offline-mock-model",
    )


@pytest.mark.parametrize("budget", ["", "oops", "-1", "0"])
def test_bad_budget_never_calls(monkeypatch, budget):
    p = cloud(monkeypatch, budget)
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: pytest.fail("unexpected request"))
    with pytest.raises(ProviderUnavailable):
        p._request("responses", model=p.model, json={})
    assert not p.usage


def test_env_snapshot_and_lock_cap(monkeypatch):
    p = cloud(monkeypatch, "2")
    monkeypatch.setenv("GRAPHVOICE_REQUEST_BUDGET", "100")

    def post(*args, **kwargs):
        return httpx.Response(
            200,
            json={"usage": {"input_tokens": 7, "output_tokens": 3}},
            request=httpx.Request("POST", "https://api.openai.com/v1/responses"),
        )

    monkeypatch.setattr(httpx.Client, "post", post)

    def call(_):
        try:
            p._request("responses", model=p.model, json={})
            return True
        except ProviderUnavailable:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(call, range(20))) == 2
    assert len(p.usage) == 2
    assert p.usage[0]["usage"]["input_tokens"] == 7
    assert "offline-test-key" not in json.dumps(p.usage)


def test_upstream_error_sanitized(monkeypatch):
    p = cloud(monkeypatch)

    def post(*args, **kwargs):
        return httpx.Response(401, text="secret upstream content", request=httpx.Request("POST", "https://x"))

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(ProviderUnavailable) as err:
        p._request("responses", model=p.model)
    assert "secret" not in str(err.value)
    assert p.usage[0]["status"] == "error"


def test_candidate_bounds_and_missing_evidence(monkeypatch):
    p = provider(monkeypatch)
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, format="PNG")
    data = {
        "coordinate_system": "original_pixels",
        "plot_box_px": None,
        "x_scale": "linear",
        "y_scale": "linear",
        "x_ticks": [{"pixel": 101, "value": 2, "raw_text": "2"}],
        "y_ticks": [],
        "legend": [],
    }
    monkeypatch.setattr(p, "_json", lambda *a: Candidates(**data))
    with pytest.raises(ProviderUnavailable):
        p.extract_candidates(image.getvalue())
    data["x_ticks"] = [{"pixel": 50, "value": 2, "raw_text": None}]
    with pytest.raises(ProviderUnavailable):
        p.extract_candidates(image.getvalue())


def wav_audio(seconds):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(bytes(int(seconds * 16000) * 2))
    return buf.getvalue()


def test_local_audio_validation_and_cleanup(monkeypatch, tmp_path):
    p = provider(monkeypatch)
    with pytest.raises(ValueError):
        p._wav(b"", "audio/wav", tmp_path)
    with pytest.raises(ValueError):
        p._wav(b"data", "text/plain", tmp_path)
    with pytest.raises(ValueError):
        p._wav(wav_audio(30.5), "audio/wav", tmp_path)
    before = set(Path("/tmp").glob("graphvoice-audio-*"))
    with pytest.raises(ProviderUnavailable):
        p.transcribe(wav_audio(0.1), "audio/wav")
    assert set(Path("/tmp").glob("graphvoice-audio-*")) == before


@pytest.mark.parametrize("media", ["audio/wav", "audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg"])
def test_audio_playlist_disguised_as_media(monkeypatch, tmp_path, media):
    p = provider(monkeypatch)
    with pytest.raises(ValueError, match="格式不符"):
        p._wav(b"#EXTM3U\nfile:///etc/passwd\n", media, tmp_path)


def test_malformed_audio_is_input_error(monkeypatch, tmp_path):
    p = provider(monkeypatch)
    with pytest.raises(ValueError):
        p._wav(b"RIFF0000WAVEinvalid", "audio/wav", tmp_path)


def test_responses_schema_and_no_storage(monkeypatch):
    p = cloud(monkeypatch)

    def post(self, url, **kwargs):
        body = kwargs["json"]
        assert url == "https://api.openai.com/v1/responses"
        assert body["store"] is False
        assert body["text"]["format"]["strict"] is True
        assert "tools" not in body
        schema = body["text"]["format"]["schema"]
        assert set(schema["required"]) == set(schema["properties"])
        assert schema["additionalProperties"] is False
        content = json.dumps(
            {"status": "uncertain", "x": None, "y": None, "series_id": None, "explanation": "unreadable"}
        )
        return httpx.Response(
            200,
            json={"status": "completed", "output": [{"content": [{"type": "output_text", "text": content}]}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, format="PNG")
    result = p.direct_baseline(image.getvalue(), "交點？", {"truth": "must never send"})
    assert result["x"] is None


def test_invalid_json_fails_closed(monkeypatch):
    p = cloud(monkeypatch)

    def post(self, url, **kwargs):
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [{"content": [{"type": "output_text", "text": "{invalid"}]}],
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(ProviderUnavailable, match="資料契約"):
        p._json("candidates", {}, Candidates)
    assert len(p.usage) == 1  # No hidden retries or unbudgeted repair calls.

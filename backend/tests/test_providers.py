"""Offline adapter contract tests; these are not live model evaluations."""

import io
import json
import shutil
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


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="音訊解碼測試需要 ffmpeg（容器版不含錄音轉寫）")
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


@pytest.mark.parametrize("enabled", [False, True])
def test_local_math_prompt_preserves_raw_text_and_adds_review_hints(monkeypatch, enabled):
    from app import providers as module

    p = provider(monkeypatch, GRAPHVOICE_WHISPER_MATH_PROMPT=str(enabled).lower())
    p.asr_mode = "local_whisper"
    p._local_model_ready = True
    raw = "兩條線的焦點，付1.5，線A"
    monkeypatch.setattr(module.shutil, "which", lambda name: "/test/" + name)
    monkeypatch.setattr(p, "_wav", lambda audio, mime, directory: directory / "normalized.wav")

    def run(args, timeout):
        assert timeout == 90
        assert ("--prompt" in args) is enabled
        if enabled:
            assert args[args.index("--prompt") + 1] == module.WHISPER_MATH_PROMPT
        output = Path(args[args.index("-of") + 1]).with_suffix(".txt")
        output.write_text(raw)

    monkeypatch.setattr(module, "_run", run)
    result = p.transcribe(b"synthetic-offline-placeholder", "audio/wav")
    assert result.text == raw
    assert any("焦點" in hint for hint in result.confirmation_hints)
    assert any("正負顛倒" in hint for hint in result.confirmation_hints)
    assert any("小數點位置" in hint for hint in result.confirmation_hints)
    assert any("同一條線" in hint for hint in result.confirmation_hints)


def test_simplified_transcript_glyphs_become_traditional_and_parse():
    from app.intent import understand
    from app.providers import traditional_glyphs
    from app.schemas import Estimate
    from tests.test_core import known_scene

    text = traditional_glyphs("x等于1.5的时候，线A的y是多少？")
    assert text == "x等於1.5的時候，線A的y是多少？"
    assert traditional_glyphs("两条线的交点在哪里") == "兩條線的交點在哪裡"
    assert traditional_glyphs("線 A 與 y 軸") == "線 A 與 y 軸"
    scene = known_scene(Estimate(m=1, b=0), Estimate(m=-1, b=10))
    intent = understand(text, scene, None)
    assert intent.intent == "read_y" and intent.x == 1.5


def test_asr_prompt_env_is_snapshot_and_plain_text_has_only_general_hint(monkeypatch):
    from app.providers import transcription_hints

    p = provider(monkeypatch, GRAPHVOICE_WHISPER_MATH_PROMPT="false")
    monkeypatch.setenv("GRAPHVOICE_WHISPER_MATH_PROMPT", "true")
    assert p.whisper_math_prompt is False
    assert transcription_hints("請概述這張圖") == ["請確認負號、小數與線名後再送出。"]


@pytest.mark.parametrize(
    "status,retryable", [(400, False), (401, False), (429, True), (500, True), (503, True)]
)
def test_retry_classification_is_metadata_only_without_runtime_retry(monkeypatch, status, retryable):
    p = cloud(monkeypatch, "2")
    calls = []

    def post(self, url, **kwargs):
        calls.append(url)
        return httpx.Response(status, text="never retain this body", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(ProviderUnavailable):
        p._request("responses", model=p.model)
    assert len(calls) == 1
    assert p.usage[0]["http_status"] == status
    assert p.usage[0]["retryable"] is retryable
    assert "never retain" not in json.dumps(p.usage)


@pytest.mark.parametrize(
    "kind,retryable", [(httpx.ConnectError, True), (httpx.ConnectTimeout, True), (httpx.ReadTimeout, False)]
)
def test_connection_failure_retry_metadata(monkeypatch, kind, retryable):
    p = cloud(monkeypatch)

    def post(self, url, **kwargs):
        raise kind("do not expose network detail")

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(ProviderUnavailable):
        p._request("responses", model=p.model)
    assert p.usage[0]["http_status"] is None
    assert p.usage[0]["retryable"] is retryable
    assert "network detail" not in json.dumps(p.usage)


def test_asr_evaluator_exact_values_and_equivalent_followups():
    from scripts.evaluate_asr import PHRASES, score

    checks = PHRASES[8][1]
    assert all(score("x 等於負3時，線A的y是多少", checks).values())
    assert not all(score("x 等於負30，線A的y是多少", checks).values())
    checks = PHRASES[2][1]
    assert all(score("x等於負1.50，線A的y是多少", checks).values())
    assert not all(score("x等於負1.507，線A的y是多少", checks).values())
    assert not all(score("x等於付1.5，線A的y是多少", checks).values())
    assert not all(score("x等於負1.5，線A的買是多少", checks).values())
    assert all(score("另一條線呢", PHRASES[11][1]).values())
    assert "input_x" not in PHRASES[17][1]  # y-component follow-up does not utter x.


def test_transcription_context_uses_current_line_names():
    from app.providers import transcription_context

    context = transcription_context(["甲\n<b>", "y1", "多餘"])
    assert context["keywords[]"][:2] == ["甲 b", "y1"] and "多餘" not in str(context)
    assert "「甲 b」和「y1」" in context["prompt"] and "\n" not in str(context["keywords[]"])
    assert transcription_context([])["keywords[]"][:2] == ["線 A", "線 B"]

"""Exercise the packaged application via its actual loopback HTTP interface."""

import io
import wave
from uuid import uuid4

import httpx


def verify(origin: str) -> None:
    headers = {"Origin": origin, "X-GraphVoice-Session": str(uuid4())}
    with httpx.Client(base_url=origin, headers=headers, trust_env=False, timeout=120) as c:

        def get(path: str) -> httpx.Response:
            return c.get(path).raise_for_status()

        assert "GraphVoice" in get("/").text and "下載座標圖" in get("/practice.html").text
        assert "whisper.cpp" in get("/notices.txt").text
        assert c.get("/healthz", headers={"Origin": "https://example.org"}).status_code == 403
        assert c.post("/desktop/stop").status_code == 403
        caps = get("/v1/capabilities").json()
        assert caps["local_ocr"] and not caps["vision_provider"] and not caps["intent_provider"], caps
        assert caps["transcription"] == "local_whisper" and caps["speech"] == "browser", caps
        assert caps["session_openai"]
        settings = "/v1/session/openai"
        saved = c.post(settings, json={"api_key": "offline-placeholder"}).raise_for_status()
        assert saved.json()["model"] == "gpt-5.4-mini" and "offline-placeholder" not in saved.text
        assert c.delete(settings).status_code == 204
        assert any(x["run_id"] == "fresh-patch" for x in get("/v1/evaluation-summary").json()["runs"])
        for name in ("crossing", "missing-ticks"):
            data = get("/v1/examples/" + name).content
            response = c.post("/v1/scenes", files={"image": ("example.png", data, "image/png")})
            scene = response.raise_for_status().json()["scene"]
            if name == "missing-ticks":
                assert scene["quality"]["status"] != "ready"
                continue
            assert scene["quality"]["status"] == "ready", scene["quality"]["reason_codes"]
            url = "/v1/scenes/" + scene["scene_id"]
            result = c.post(url + "/questions", json={"text": "兩條線在哪裡相交？"}).raise_for_status().json()
            assert result["status"] == "answered"
            assert abs(result["values"]["x"] - 0.36) < 0.1 and abs(result["values"]["y"] - 0.30) < 0.1
            assert len(get(url + "/trace").json()) == 11

        # Exercise the packaged model and decoder, without a microphone or a network call.
        from app.main import providers
        from app.providers import ProviderUnavailable

        audio = io.BytesIO()
        with wave.open(audio, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            w.writeframes(bytes(32000))
        try:
            providers.transcribe(audio.getvalue(), "audio/wav")
        except ProviderUnavailable as exc:
            # Silence is allowed to yield no words, but binary/model load failures are not.
            if not str(exc).startswith("辨識文字為空"):
                raise
        assert c.post("/desktop/stop", headers={"X-GraphVoice-Exit": "1"}).status_code == 204

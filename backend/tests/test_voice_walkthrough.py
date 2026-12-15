"""Check evaluation bookkeeping only. These fixtures are not model results."""

import json
import sys

import httpx
import pytest

from scripts import voice_walkthrough as voice


@pytest.mark.parametrize("status", [200, 503])
def test_missing_transcript_never_fills_in_the_answer(monkeypatch, tmp_path, status):
    calls = []

    def handle(request):
        path = request.url.path
        calls.append(path)
        if path == "/v1/capabilities":
            return httpx.Response(200, json={"transcription": "local_whisper", "speech": "system"})
        if path == "/v1/scenes":
            return httpx.Response(200, json={"scene": {"scene_id": "test"}})
        if path == "/v1/transcriptions":
            return httpx.Response(status, json={"text": "  "})
        assert path in ("/v1/examples/crossing", "/v1/scenes/test")
        return httpx.Response(200)

    client = httpx.Client(transport=httpx.MockTransport(handle), base_url="http://testserver")
    monkeypatch.setattr(voice.httpx, "Client", lambda **kwargs: client)
    monkeypatch.setattr(voice, "synthesize", lambda *args: b"placeholder")
    monkeypatch.setattr(sys, "argv", ["voice_walkthrough", "--output", str(tmp_path)])
    voice.main()
    result = json.loads((tmp_path / "summary.json").read_text())
    assert result["answered_as_heard"] == result["speech_ok"] == 0
    assert result["phrases"] == calls.count("/v1/transcriptions") == 6
    assert all(row["status"] == "transcription_failed" for row in result["rows"])
    assert calls[-1] == "/v1/scenes/test"

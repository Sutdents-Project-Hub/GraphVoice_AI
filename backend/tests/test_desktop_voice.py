import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import desktop_voice as voice
from app import main

PATH = "/v1/desktop/voice/install"
ORIGIN = "http://127.0.0.1:3215"


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setattr(voice, "_install_timed_out", False)
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(voice.subprocess, "run", run)
    monkeypatch.setattr(voice, "_powershell", lambda: "system/powershell.exe")
    monkeypatch.setattr(main.providers, "desktop", True)
    monkeypatch.setattr(main, "ALLOW_SESSION_OPENAI", True)
    with TestClient(main.app, base_url=ORIGIN, client=("127.0.0.1", 5000), headers={
        "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "X-GraphVoice-Voice": "1",
    }) as api:
        yield api, run


def test_only_desktop_no_arguments(desktop, monkeypatch):
    api, run = desktop
    assert api.post(PATH, json={}).status_code == 400
    assert api.post(PATH + "?x=1").status_code == 400
    for headers in (
        {"Origin": "http://localhost:3215"}, {"Origin": "null"}, {"Host": "invalid"},
        {"Sec-Fetch-Site": "cross-site"}, {"X-GraphVoice-Voice": ""},
    ):
        assert api.post(PATH, headers=headers).status_code == 403
    monkeypatch.setattr(main.providers, "desktop", False)
    assert api.get("/v1/capabilities").json()["platform"] is None
    assert api.post(PATH).status_code == 404
    run.assert_not_called()


@pytest.mark.parametrize("platform,code,status,result", [
    ("linux", 0, 501, "VOICE_UNSUPPORTED"),
    ("macos", 0, 200, "settings_opened"),
    ("macos", 1, 503, "VOICE_FAILED"),
    ("windows", 0, 200, "installed"),
    ("windows", 3010, 200, "restart_required"),
    ("windows", 1223, 409, "VOICE_CANCELLED"),
    ("windows", 12029, 503, "VOICE_NETWORK"),
    ("windows", 1, 503, "VOICE_FAILED"),
])
def test_fixed_system_action(desktop, monkeypatch, platform, code, status, result):
    api, run = desktop
    monkeypatch.setattr(voice, "platform", lambda: platform)
    run.return_value.returncode = code
    assert api.get("/v1/capabilities").json()["platform"] == platform
    response = api.post(PATH)
    assert response.status_code == status
    assert (response.json() if status == 200 else response.json()["error"]["code"]) == result
    if platform == "linux":
        run.assert_not_called()
        return
    run.assert_called_once()
    assert not run.call_args.kwargs.get("shell")
    args = run.call_args.args[0]
    if platform == "macos":
        assert args == ["/usr/bin/open", "/System/Applications/System Settings.app"]
    else:
        assert args == ["system/powershell.exe", "-NoProfile", "-NonInteractive", "-Command", voice.WINDOWS_SCRIPT]
        assert "Add-WindowsCapability -Online -Name Language.TextToSpeech~~~zh-TW~0.0.1.0" in args[-1]


def test_system_errors(desktop, monkeypatch):
    api, run = desktop
    monkeypatch.setattr(voice, "platform", lambda: "windows")
    run.side_effect = OSError()
    assert api.post(PATH).status_code == 503


def test_powershell_contract():
    for script in (voice.INSTALL_SCRIPT, voice.WINDOWS_SCRIPT):
        assert script.splitlines() == [script]
        assert "#" not in script and "-EncodedCommand" not in script
        assert script.count("Add-WindowsCapability -Online -Name Language.TextToSpeech~~~zh-TW~0.0.1.0") == 1
    for fragment in (
        "$psi.UseShellExecute = $true", "$psi.Verb = 'runas'", "[Diagnostics.Process]::Start($psi)",
        "$null -eq $p", "$p.WaitForExit()", "$null -eq $p.ExitCode", "exit $p.ExitCode",
        "$cause.NativeErrorCode -eq 1223", "$cause.InnerException",
    ):
        assert fragment in voice.WINDOWS_SCRIPT


@pytest.mark.parametrize("header", ["Origin", "Sec-Fetch-Site", "X-GraphVoice-Voice"])
def test_missing_header(desktop, header):
    api, run = desktop
    del api.headers[header]
    assert api.post(PATH).status_code == 403
    run.assert_not_called()


def test_concurrent_install(desktop, monkeypatch):
    api, run = desktop
    monkeypatch.setattr(voice, "platform", lambda: "windows")
    started, finish = Event(), Event()

    def wait(*args, **kwargs):
        started.set()
        assert finish.wait(10)
        return subprocess.CompletedProcess([], 0)

    run.side_effect = wait
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(api.post, PATH)
        try:
            assert started.wait(5)
            response = api.post(PATH)
            assert response.status_code == 429
            assert response.json()["error"]["code"] == "CAPACITY"
        finally:
            finish.set()
        assert first.result().status_code == 200
    run.assert_called_once()


def test_install_timeout_blocks_further_attempts(desktop, monkeypatch):
    api, run = desktop
    monkeypatch.setattr(voice, "platform", lambda: "windows")
    run.side_effect = subprocess.TimeoutExpired("test", 600)
    assert api.post(PATH).status_code == 504
    for _ in range(2):
        response = api.post(PATH)
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "VOICE_PENDING"
        assert not response.json()["error"]["retryable"]
    run.assert_called_once()

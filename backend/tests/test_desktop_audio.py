"""Offline WAV and process contract checks, without requiring Whisper or ffmpeg."""

import io
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import providers


def clip(frames=16, *, channels=1, rate=16000, width=2):
    data = io.BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(bytes(range(1, width + 1)) * channels * frames)
    return data.getvalue()


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    monkeypatch.setenv("GRAPHVOICE_DESKTOP", "1")
    monkeypatch.setenv("GRAPHVOICE_WHISPER_MODEL", str(tmp_path / "模型.bin"))
    monkeypatch.setenv("GRAPHVOICE_AI_ENABLED", "false")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(providers.sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(providers.shutil, "which", lambda name: None)
    return providers.Providers()


@pytest.mark.parametrize("frames", [1, 16000 * 30])
def test_exact_pcm_without_external_decoder(desktop, tmp_path, monkeypatch, frames):
    monkeypatch.setattr(providers, "_run", lambda *a, **kw: pytest.fail("unexpected process"))
    data = clip(frames)
    target = desktop._wav(data, "audio/wav", tmp_path)
    assert target.read_bytes() == data
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(
    "invalid",
    [
        b"",
        b"RIFF0000WAVE",
        clip(0),
        clip(16000 * 30 + 1),
        clip(channels=2),
        clip(rate=44100),
        clip(width=1),
        clip(width=3),
        clip()[:-1],
        clip()[:-2],
        clip() + b"xx",
        clip() + clip(),
    ],
    ids=[
        "empty",
        "short-header",
        "no-frames",
        "over-30s",
        "stereo",
        "rate",
        "8bit",
        "24bit",
        "half-frame",
        "missing-frame",
        "trailing-frame",
        "multiple-wav",
    ],
)
def test_invalid_audio_never_reaches_cli(desktop, tmp_path, invalid):
    with pytest.raises(ValueError):
        desktop._wav(invalid, "audio/wav", tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("offset", [0, 4, 8, 12, 16, 20, 28, 32, 34, 36, 40])
def test_reject_inconsistent_header(desktop, tmp_path, offset):
    audio = bytearray(clip())
    audio[offset] ^= 2
    with pytest.raises(ValueError):
        desktop._wav(bytes(audio), "audio/wav", tmp_path)


def test_no_format_or_path_fallback(desktop, monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        desktop._wav(b"\x1aE\xdf\xa3webm", "audio/webm", tmp_path)
    with pytest.raises(ValueError):
        desktop._wav(clip(), "audio/webm", tmp_path)
    monkeypatch.setattr(providers.shutil, "which", lambda name: "/on-path/" + name)
    desktop._local_model_ready = True
    assert desktop.capabilities().transcription == "unavailable"
    assert desktop.capabilities().speech == "browser"
    with pytest.raises(providers.ProviderUnavailable):
        desktop.transcribe(clip(), "audio/wav")


@pytest.mark.parametrize("root", [None, "relative"])
def test_no_bundle_root_never_uses_path(desktop, monkeypatch, root):
    monkeypatch.setattr(providers.sys, "_MEIPASS", root)
    monkeypatch.setattr(providers.shutil, "which", lambda name: "/on-path/" + name)
    provider = providers.Providers()
    provider._local_model_ready = True
    assert provider.capabilities().transcription == "unavailable"


def test_non_desktop_still_requires_ffmpeg(desktop, monkeypatch):
    monkeypatch.setenv("GRAPHVOICE_DESKTOP", "0")
    monkeypatch.setenv("GRAPHVOICE_ASR", "local_whisper")
    monkeypatch.setenv("GRAPHVOICE_TTS", "system")
    provider = providers.Providers()
    provider._local_model_ready = True
    monkeypatch.setattr(providers.shutil, "which", lambda name: None if name == "ffmpeg" else name)
    assert provider.capabilities().transcription == "unavailable"
    monkeypatch.setattr(providers.shutil, "which", lambda name: "/on-path/" + name)
    assert provider.capabilities().transcription == "local_whisper"
    assert provider.capabilities().speech == "system"


@pytest.mark.parametrize("copy_fallback", [False, True])
def test_windows_relative_arguments_and_cleanup(desktop, tmp_path, monkeypatch, copy_fallback):
    bundle = tmp_path / "展 示版"
    monkeypatch.setattr(providers, "sys", SimpleNamespace(platform="win32", _MEIPASS=str(bundle)))
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setenv("GRAPHVOICE_ASR", "openai")
    monkeypatch.setenv("GRAPHVOICE_TTS", "openai")
    provider = providers.Providers()
    cli = bundle / "bin" / "whisper-cli.exe"
    cli.parent.mkdir(parents=True)
    cli.touch(mode=0o700)
    assert provider.capabilities().transcription == "unavailable"  # model not verified
    provider.whisper_model.write_bytes(b"fixture")
    provider._local_model_ready = True
    assert provider.capabilities().transcription == "local_whisper"
    assert provider.capabilities().speech == "browser"
    if copy_fallback:

        def deny_link(*args):
            raise OSError("different volumes")

        monkeypatch.setattr(providers.os, "link", deny_link)
    workdirs = []

    def run(args, *, cwd, creationflags, timeout, **kwargs):
        workdirs.append(cwd)
        assert Path(args[0]) == cli
        assert creationflags == 0x08000000 and timeout == 90
        model, audio, output = (args[args.index(flag) + 1] for flag in ("-m", "-f", "-of"))
        assert all(name.isascii() and Path(name).name == name for name in (model, audio, output))
        assert (cwd / model).read_bytes() == b"fixture"
        assert (cwd / audio).read_bytes() == clip()
        (cwd / output).with_suffix(".txt").write_text("兩線交點", encoding="utf-8")

    monkeypatch.setattr(subprocess, "run", run)
    assert provider.transcribe(clip(), "audio/wav").text == "兩線交點"
    assert len(workdirs) == 1 and not workdirs[0].exists()
    assert provider.whisper_model.read_bytes() == b"fixture"


def test_cli_timeout_cleans_audio(desktop, monkeypatch):
    cli = desktop.desktop_cli
    cli.parent.mkdir()
    cli.touch(mode=0o700)
    desktop._local_model_ready = True
    workdirs = []

    def timeout(args, **kwargs):
        workdirs.append(kwargs["cwd"])
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(providers.ProviderUnavailable, match="逾時"):
        desktop.transcribe(clip(), "audio/wav")
    assert len(workdirs) == 1 and not workdirs[0].exists()

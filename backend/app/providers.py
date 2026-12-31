"""Optional fixed-origin OpenAI adapters and bounded, key-free system speech.

No network request is made during construction or capability checks. Local-mode cloud calls
require all three: explicit enabled flag, positive process request cap, and key.
The cap counts attempted calls, including failures, across all cloud operations.
"""

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import httpx
from PIL import Image
from pydantic import Field, FiniteFloat

from .redraw import Reading
from .schemas import Box, Capabilities, IntentReading, Model, Scene, Transcript

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SECONDS = 30
DESKTOP_SAMPLE_RATE = 16000
RESPONSE_MAX_OUTPUT_TOKENS = 2400
BASE_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
DEFAULT_WHISPER_MODEL = Path.home() / "Library/Caches/graphvoice-ai/models/ggml-base.bin"
WHISPER_MATH_PROMPT_VERSION = "zh-tw-math-context-v1"
WHISPER_MATH_PROMPT = (
    "這是繁體中文數學課的圖表問答。問句包含 x、y、線 A、線 B、交點、相交、座標軸、負數、小數與另一條線。"
)


# 語音模型偶爾輸出簡體字，問句解析與畫面都以繁體為準。只換字形、不改詞意，
# 而且只收數學問句常用、一對一的字；結果仍會顯示在可編輯逐字稿讓使用者確認。
TRADITIONAL_GLYPHS = str.maketrans(
    "线时于条轴标点两负这么里个较与图说请问吗数为长过会们对应样从后边计帮读听"
    "横纵离开间题话讲写输张绿红蓝黄颜认确实际让给现当该几还显减变动发范围处",
    "線時於條軸標點兩負這麼裡個較與圖說請問嗎數為長過會們對應樣從後邊計幫讀聽"
    "橫縱離開間題話講寫輸張綠紅藍黃顏認確實際讓給現當該幾還顯減變動發範圍處",
)


def traditional_glyphs(text: str) -> str:
    return text.translate(TRADITIONAL_GLYPHS)


def transcription_context(line_names: Sequence[str]) -> dict[str, Any]:
    """依目前圖表的線名組出轉寫提示。線名來自圖例，只取一行內的短字串。"""
    names = []
    for name in line_names[:2]:
        name = " ".join(re.sub(r"[<>\x00-\x1f\x7f]", " ", name).split())[:40]
        if name and name not in names:
            names.append(name)
    names = names or ["線 A", "線 B"]
    first, last = names[0], names[-1]
    return {
        "prompt": (
            "臺灣學生用中文詢問一張有兩條直線的座標圖，以繁體中文轉錄，數字、小數與負號照念。"
            f"兩條線的名稱是「{'」和「'.join(names)}」，字母依英文字母讀音念出。"
            f"常見問句：「{first} 在 x 等於負 2.5 時，y 是多少？」「x 等於 3 的時候，{last} 的 y 是多少？」"
            "「兩條線的交點在哪裡？」"
        ),
        "keywords[]": [*names, "x 等於", "交點"],
    }


def transcription_hints(text: str) -> list[str]:
    """Suggest review without rewriting raw ASR output or inventing confidence."""
    hints = ["請確認負號、小數與線名後再送出。"]
    if re.search(r"焦[點点]", text):
        hints.append("辨識到「焦點」；若你問的是兩線相交，請核對是否應為「交點」。")
    if re.search(r"[付附副富復复負负−-]\s*(?:[0-9０-９零〇一二三四五六七八九十])", text):
        hints.append("辨識到可能的負數或同音字，請對照原意確認負號，避免正負顛倒。")
    if re.search(r"[點点.]\s*[0-9０-９零〇一二三四五六七八九]", text):
        hints.append("辨識到小數，請確認小數點位置及每一位數字。")
    if re.search(r"(?:線|线)\s*[ABabＡＢａｂ]", text):
        hints.append("請確認線 A／線 B 是否為你要詢問的同一條線。")
    return hints


class ProviderUnavailable(Exception):
    """Safe public error; never expose upstream response bodies or credentials."""


class CandidateTick(Model):
    pixel: FiniteFloat = Field(ge=0)
    value: FiniteFloat | None
    raw_text: str | None = Field(max_length=64)


class LegendCandidate(Model):
    name: str | None = Field(max_length=64)
    color_hex: str | None = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class Candidates(Model):
    coordinate_system: Literal["original_pixels"]
    plot_box_px: Box | None
    x_scale: Literal["linear", "unknown", "unsupported"]
    y_scale: Literal["linear", "unknown", "unsupported"]
    x_ticks: list[CandidateTick] = Field(max_length=30)
    y_ticks: list[CandidateTick] = Field(max_length=30)
    legend: list[LegendCandidate] = Field(max_length=8)


class Baseline(Model):
    status: Literal["answered", "no_visible_intersection", "uncertain", "unsupported", "out_of_domain"]
    x: FiniteFloat | None
    y: FiniteFloat | None
    series_id: Literal["series_a", "series_b"] | None
    explanation: str = Field(max_length=1000)


def _strict_schema(schema: dict) -> dict:
    """Responses strict output requires every property, nullable for optional data."""
    schema = dict(schema)
    schema.pop("default", None)
    for key, value in list(schema.items()):
        if isinstance(value, dict):
            schema[key] = _strict_schema(value)
        elif isinstance(value, list):
            schema[key] = [_strict_schema(v) if isinstance(v, dict) else v for v in value]
    if schema.get("type") == "object":
        schema["additionalProperties"] = False
        schema["required"] = list(schema.get("properties", {}))
    return schema


def _desktop_wav(audio: bytes, target: Path) -> Path:
    # Only the 44-byte PCM header emitted by desktopWav is part of this protocol.
    # Derive frame count from actual bytes, never an untrusted RIFF/data length.
    byte_count = len(audio) - 44
    if byte_count <= 0 or byte_count % 2 or byte_count // 2 > DESKTOP_SAMPLE_RATE * MAX_AUDIO_SECONDS:
        raise ValueError("錄音必須是 30 秒以內的完整 PCM16 音訊。")
    clean = io.BytesIO()
    with wave.open(clean, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(DESKTOP_SAMPLE_RATE)
        wav.writeframes(audio[44:])
    normalized = clean.getvalue()
    # Checks PCM tag, rate, channels, bit depth, alignment and both size fields.
    if audio[:44] != normalized[:44]:
        raise ValueError("錄音格式必須為 16 kHz 單聲道 PCM16 WAV。")
    target.write_bytes(normalized)
    return target


def _desktop_cli() -> Path | None:
    root = getattr(sys, "_MEIPASS", None)
    if not root or not Path(root).is_absolute():
        return None
    return Path(root) / "bin" / ("whisper-cli.exe" if sys.platform == "win32" else "whisper-cli")


def _desktop_model_arg(model: Path, directory: Path) -> str:
    # Windows builds with narrow argv cannot reliably open non-ASCII paths.
    # Use a private ASCII alias, including when 8.3 names are disabled.
    model = model.absolute()
    if sys.platform != "win32" or str(model).isascii():
        return str(model)
    alias = directory / "model.bin"
    try:
        os.link(model, alias)
    except OSError:
        # Temp and application can reside on different volumes.
        shutil.copyfile(model, alias)
    return alias.name


def _run(args: list[str], timeout: int = 45, *, cwd: Path | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            args,
            check=True,
            capture_output=True,
            timeout=timeout,
            cwd=cwd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if cwd else 0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        if cwd and "--check" in sys.argv and getattr(sys, "frozen", False):
            # Only the synthetic silence check runs in this process.
            if isinstance(exc, subprocess.CalledProcessError):
                print(exc.stderr[-1600:].decode("utf-8", errors="replace"), file=sys.stderr)
            raise
        raise ProviderUnavailable("本機語音處理失敗或逾時；請改用文字輸入。") from None


class Providers:
    web = False

    def __init__(self, *, web: bool = False) -> None:
        self.web = web
        # Read configuration exactly once, never log key presence/value together.
        self._key = os.getenv("OPENAI_API_KEY", "")
        self.enabled = os.getenv("GRAPHVOICE_AI_ENABLED", "").lower() == "true"
        try:
            self.budget = max(0, min(10000, int(os.getenv("GRAPHVOICE_REQUEST_BUDGET", "0"))))
        except ValueError:
            self.budget = 0
        self.model = os.getenv("GRAPHVOICE_OPENAI_MODEL", "")
        effort = os.getenv("GRAPHVOICE_OPENAI_REASONING_EFFORT", "")
        self.effort = effort if effort in {"low", "medium", "high", "xhigh", "max"} else ""
        self.desktop = not web and os.getenv("GRAPHVOICE_DESKTOP") == "1"
        self.desktop_cli = _desktop_cli() if self.desktop else None
        self.asr_mode = "local_whisper" if self.desktop else os.getenv("GRAPHVOICE_ASR", "local_whisper")
        self.whisper_math_prompt = os.getenv("GRAPHVOICE_WHISPER_MATH_PROMPT", "true").lower() == "true"
        self.asr_model = os.getenv("GRAPHVOICE_ASR_MODEL") or "gpt-transcribe"
        self.tts_mode = "browser" if self.desktop else os.getenv("GRAPHVOICE_TTS", "system")
        self.tts_model = os.getenv("GRAPHVOICE_TTS_MODEL") or "gpt-4o-mini-tts"
        if web:
            self.model = self.model or "gpt-5.4-mini"
            self.effort = self.effort or "low"  # 不推理時，同音錯字與追問的判讀不穩定。
            self.tts_mode = self.asr_mode = "openai"
        self.whisper_model = Path(os.getenv("GRAPHVOICE_WHISPER_MODEL", str(DEFAULT_WHISPER_MODEL)))
        self._lock = threading.Lock()
        self._calls = 0
        self.usage: list[dict[str, Any]] = []
        # Only the reviewed multilingual base weights are supported by this adapter.
        self._local_model_ready = False
        if web:
            return
        try:
            if self.whisper_model.is_file() and self.whisper_model.stat().st_size == 147951465:
                with self.whisper_model.open("rb") as model_file:
                    self._local_model_ready = (
                        hashlib.file_digest(model_file, "sha256").hexdigest() == BASE_SHA256
                    )
        except OSError:
            pass

    def _cloud_ready(self) -> bool:
        return bool(self._key) and (self.web or (self.enabled and self.budget > 0))

    def capabilities(self) -> Capabilities:
        cloud = self._cloud_ready()
        local = self._local_model_ready and (
            self.desktop_cli is not None
            and self.desktop_cli.is_file()
            and os.access(self.desktop_cli, os.X_OK)
            if self.desktop
            else bool(shutil.which("whisper-cli")) and bool(shutil.which("ffmpeg"))
        )
        return Capabilities(
            local_ocr=self.desktop or bool(shutil.which("tesseract")),
            vision_provider=not self.web and cloud and bool(self.model),
            intent_provider=cloud and bool(self.model),
            transcription="openai"
            if self.asr_mode == "openai" and cloud
            else ("local_whisper" if self.asr_mode == "local_whisper" and local else "unavailable"),
            speech="openai"
            if self.tts_mode == "openai" and cloud
            else (
                "system"
                if self.tts_mode == "system" and shutil.which("say") and shutil.which("ffmpeg")
                else "browser"
            ),
            voice_tested=False,
        )

    def _request(self, path: str, *, model: str, **kwargs: Any) -> httpx.Response:
        with self._lock:
            if not self._cloud_ready() or (not self.web and self._calls >= self.budget) or not model:
                raise ProviderUnavailable("外部模型未啟用或請求額度已用完；NOT_RUN。")
            self._calls += 1
            record: dict[str, Any] = {
                "operation": path,
                "model": model,
                "call": self._calls,
                "status": "error",
                "http_status": None,
                "retryable": False,
            }
            if not self.web:
                self.usage.append(record)
        started = time.monotonic()
        try:
            with httpx.Client(timeout=45, follow_redirects=False, trust_env=False) as client:
                response = client.post(
                    "https://api.openai.com/v1/" + path,
                    headers={"Authorization": "Bearer " + self._key},
                    **kwargs,
                )
                record["http_status"] = response.status_code
                record["retryable"] = response.status_code == 429 or 500 <= response.status_code <= 599
                response.raise_for_status()
            record["status"] = "completed"
            if "json" in response.headers.get("content-type", ""):
                usage = response.json().get("usage", {})
                record["usage"] = {
                    k: v for k, v in usage.items() if k in {"input_tokens", "output_tokens", "total_tokens"}
                }
            return response
        except (httpx.HTTPError, ValueError, AttributeError, TypeError) as error:
            if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
                record["retryable"] = True
            raise ProviderUnavailable("外部模型無法使用；請保留文字／教師模式。") from None
        finally:
            record["elapsed_ms"] = round((time.monotonic() - started) * 1000)

    def _json(self, prompt: str, data: dict, output: type[Model], image: bytes | None = None) -> Model:
        content: list[dict] = [{"type": "input_text", "text": json.dumps(data, ensure_ascii=False)}]
        if image is not None:
            with Image.open(io.BytesIO(image)) as im:
                if im.format not in {"PNG", "JPEG", "WEBP"} or im.width * im.height > 16_000_000:
                    raise ValueError("unsupported image")
                mime = {"PNG": "png", "JPEG": "jpeg", "WEBP": "webp"}[im.format]
            content.append(
                {
                    "type": "input_image",
                    "detail": "high",
                    "image_url": f"data:image/{mime};base64," + base64.b64encode(image).decode(),
                }
            )
        response = self._request(
            "responses",
            model=self.model,
            json={
                "model": self.model,
                "store": False,
                **({"reasoning": {"effort": self.effort}} if self.effort else {}),
                "max_output_tokens": RESPONSE_MAX_OUTPUT_TOKENS,
                "instructions": (PROMPTS / (prompt + ".txt")).read_text(encoding="utf-8"),
                "input": [{"role": "user", "content": content}],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": prompt,
                        "strict": True,
                        "schema": _strict_schema(output.model_json_schema()),
                    }
                },
            },
        )
        try:
            body = response.json()
            if body.get("status") != "completed":
                raise ValueError("incomplete")
            texts = [
                c["text"]
                for item in body.get("output", [])
                for c in item.get("content", [])
                if c.get("type") == "output_text"
            ]
            return output.model_validate_json("".join(texts))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderUnavailable("模型回覆未通過資料契約，已拒絕使用。") from None

    def extract_candidates(self, image: bytes) -> dict:
        value = self._json("candidates", {"task": "visible evidence only"}, Candidates, image)
        result = Candidates.model_validate(value)
        with Image.open(io.BytesIO(image)) as im:
            width, height = im.size
        box = result.plot_box_px
        if box and (box.right > width or box.bottom > height):
            raise ProviderUnavailable("候選圖框超出影像範圍。")
        for ticks, limit in [(result.x_ticks, width), (result.y_ticks, height)]:
            if any(t.pixel >= limit or (t.value is not None and not t.raw_text) for t in ticks):
                raise ProviderUnavailable("候選刻度缺少原文或超出影像範圍。")
        return result.model_dump()

    def locate(self, image: bytes) -> Reading:
        """Positions only. `redraw.verify` measures everything again before any number is used."""
        return Reading.model_validate(self._json("reader", {"task": "locate only"}, Reading, image))

    def parse_intent(self, question: str, scene: Scene, context: dict | None = None) -> IntentReading:
        if not 1 <= len(question) <= 280 or scene.quality.status != "ready":
            raise ProviderUnavailable("只可對已校驗圖形解析短問題。")
        ids = [s.id for s in scene.series]
        # Never forward arbitrary context, geometry, corrections, truth, or user metadata.
        confirmed = None
        if context and context.get("scene_id") == str(scene.scene_id):
            confirmed = {
                "scene_id": str(scene.scene_id),
                "has_previous_result": context.get("has_previous_result") is True,
                "previous_query": context.get("previous_query"),
            }
        value = self._json(
            "intent",
            {
                "question": question,
                "scene": {
                    "series": [
                        {"id": s.id, "display_name": s.display_name, "color_hex": s.color_hex}
                        for s in scene.series
                    ],
                    "supported_queries": scene.supported_queries,
                },
                "confirmed_context": confirmed,
            },
            IntentReading,
        )
        intent = IntentReading.model_validate(value)
        if any(s not in ids for s in intent.series_ids):
            raise ProviderUnavailable("模型引用未確認的系列。")
        if intent.intent == "last_result_component" and not (confirmed and confirmed["has_previous_result"]):
            raise ProviderUnavailable("缺少同圖已確認的上一筆結果。")
        return intent

    def direct_baseline(self, image: bytes, question: str, scope: dict) -> dict:
        if not 1 <= len(question) <= 280:
            raise ValueError("question length")
        # The adapter's P0 scope is fixed; no evaluator labels or arbitrary scope fields travel upstream.
        result = Baseline.model_validate(
            self._json(
                "baseline",
                {"question": question, "scope": "P0 visible_only; image_only; no teacher context"},
                Baseline,
                image,
            )
        )
        if result.status != "answered" and (result.x is not None or result.y is not None):
            raise ProviderUnavailable("拒答不應包含數值答案。")
        return result.model_dump()

    def _wav(self, audio: bytes, content_type: str, directory: Path) -> Path:
        if not 0 < len(audio) <= MAX_AUDIO_BYTES:
            raise ValueError("音訊大小超過限制。")
        formats = {
            "audio/webm": "matroska",
            "audio/ogg": "ogg",
            "audio/wav": "wav",
            "audio/x-wav": "wav",
            "audio/mp4": "mov",
            "audio/mpeg": "mp3",
        }
        media_type = content_type.split(";")[0]
        if media_type not in formats:
            raise ValueError("不支援的音訊格式。")
        kind = formats[media_type]
        signatures = {
            "wav": audio[:4] == b"RIFF" and audio[8:12] == b"WAVE",
            "matroska": audio.startswith(b"\x1aE\xdf\xa3"),
            "ogg": audio.startswith(b"OggS"),
            "mov": audio[4:8] == b"ftyp",
            "mp3": audio.startswith(b"ID3") or (len(audio) > 1 and audio[0] == 255 and audio[1] & 224 == 224),
        }
        if not signatures[kind]:
            raise ValueError("音訊內容與格式不符。")
        source, target = directory / "input.audio", directory / "normalized.wav"
        if self.desktop or self.web:
            if kind != "wav":
                raise ValueError("此模式僅支援 WAV 錄音。")
            return _desktop_wav(audio, target)
        source.write_bytes(audio)
        # Fixed demuxers reject playlists; no network, and MOV external references stay disabled.
        demuxer_options = ["-enable_drefs", "0"] if kind == "mov" else []
        try:
            _run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    kind,
                    *demuxer_options,
                    "-i",
                    str(source),
                    "-t",
                    "31",
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-c:a",
                    "pcm_s16le",
                    str(target),
                ],
                timeout=15,
            )
            with wave.open(str(target)) as wav:
                duration = wav.getnframes() / wav.getframerate()
        except (ProviderUnavailable, wave.Error, OSError):
            raise ValueError("音訊無法解碼或處理逾時。") from None
        if not 0 < duration <= MAX_AUDIO_SECONDS:
            raise ValueError("錄音必須為 30 秒以內。")
        return target

    def transcribe(self, audio: bytes, content_type: str, line_names: Sequence[str] = ()) -> Transcript:
        with tempfile.TemporaryDirectory(prefix="graphvoice-audio-") as tmp:
            directory = Path(tmp)
            wav = self._wav(audio, content_type, directory)
            mode = self.capabilities().transcription
            if mode == "local_whisper":
                out = directory / "transcript"
                # Reserve a core on small machines. Avoid repeated decoding of silence.
                threads = min(4, max(1, (os.cpu_count() or 2) - 1)) if self.desktop else 4
                options = ["-l", "zh", "-t", str(threads), "-p", "1", "-otxt"]
                flags = ["-nt", "-ng"]
                if self.desktop:
                    flags.append("--no-fallback")
                if self.whisper_math_prompt:
                    flags.extend(["--prompt", WHISPER_MATH_PROMPT])
                if self.desktop:
                    if self.desktop_cli is None:
                        raise ProviderUnavailable("桌面版語音辨識不可用；請使用文字輸入。")
                    try:
                        model = _desktop_model_arg(self.whisper_model, directory)
                        args = [str(self.desktop_cli), "-m", model, "-f", wav.name]
                        _run([*args, *options, "-of", out.name, *flags], timeout=90, cwd=directory)
                        text = out.with_suffix(".txt").read_text(encoding="utf-8").strip()
                    except (OSError, UnicodeError):
                        raise ProviderUnavailable("本機轉寫失敗；請改用文字輸入。") from None
                else:
                    args = ["whisper-cli", "-m", str(self.whisper_model), "-f", str(wav)]
                    _run([*args, *options, "-of", str(out), *flags], timeout=90)
                    text = out.with_suffix(".txt").read_text().strip()
                source = "whisper.cpp/base-multilingual"
            elif mode == "openai":
                context = transcription_context(line_names)
                if self.asr_model != "gpt-transcribe":
                    del context["keywords[]"]
                response = self._request(
                    "audio/transcriptions",
                    model=self.asr_model,
                    data={
                        "model": self.asr_model,
                        **({"languages[]": "zh-tw"} if self.asr_model == "gpt-transcribe" else {"language": "zh"}),
                        **context,
                    },
                    files={"file": ("audio.wav", wav.read_bytes(), "audio/wav")},
                )
                try:
                    text = response.json().get("text", "")
                except (ValueError, AttributeError):
                    raise ProviderUnavailable() from None
                source = "openai/" + self.asr_model
            else:
                raise ProviderUnavailable("尚未設定語音辨識；請使用文字輸入。")
        if not isinstance(text, str) or not text.strip() or len(text) > 280:
            raise ProviderUnavailable("辨識文字為空或過長，請改用文字輸入。")
        text = traditional_glyphs(text.strip())
        return Transcript(text=text, confirmation_hints=transcription_hints(text), source=source)

    def speak(self, verified_text: str) -> bytes:
        if not verified_text.strip() or len(verified_text) > 1200:
            raise ValueError("朗讀文字長度不符。")
        mode = self.capabilities().speech
        if mode == "openai":
            sound = self._request(
                "audio/speech",
                model=self.tts_model,
                json={
                    "model": self.tts_model,
                    "voice": "coral",
                    "input": verified_text,
                    "response_format": "wav",
                    "instructions": "請用自然的台灣國語口吻朗讀繁體中文，清楚念出線名、負號與小數點後每一位數字。",
                },
            ).content
            if self.web and (sound[:4] != b"RIFF" or sound[8:12] != b"WAVE"):
                raise ProviderUnavailable()
            return sound
        if mode != "system":
            raise ProviderUnavailable("請使用瀏覽器或螢幕閱讀器朗讀。")
        with tempfile.TemporaryDirectory(prefix="graphvoice-speech-") as tmp:
            directory = Path(tmp)
            # Text is passed as a file, so even a leading '-' cannot become a say option.
            text_file = directory / "text.txt"
            text_file.write_text(verified_text)
            aiff, wav = directory / "speech.aiff", directory / "speech.wav"
            _run(["say", "-v", "Meijia", "-r", "170", "-f", str(text_file), "-o", str(aiff)])
            _run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(aiff),
                    "-ac",
                    "1",
                    "-ar",
                    "22050",
                    "-c:a",
                    "pcm_s16le",
                    str(wav),
                ],
                timeout=15,
            )
            return wav.read_bytes()

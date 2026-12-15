"""End-to-end voice walkthrough against a running local API (macOS).

Each phrase is synthesised with the macOS Meijia voice, sent to /v1/transcriptions, asked on the
built-in "crossing" example exactly as transcribed (no correction), and the answer is read back
through /v1/speech. Records what a user would see before correcting the transcript.
This is synthetic speech on one machine, not a human-speaker or accessibility study.

`--user-pitch` lowers Meijia's pitch and formants with ffmpeg rubberband so the simulated user does
not sound like the answer voice (the only zh-TW system voice). `--save-audio` keeps each question
and answer as WAV for the demo video; those clips are synthetic and must be labelled as such.
"""

import argparse
import json
import re
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

import httpx

PHRASES = [
    ("兩條線在哪裡相交？", "intersection"),
    ("線 A 在 x 等於負二點五時，y 是多少？", "read_y"),
    ("另一條呢？", "read_y"),
    ("x 等於 2 時，哪條線比較高？", "compare"),
    ("哪條線比較陡？", "compare_slope"),
    ("請概述這張圖。", "overview"),
]


def _plain(text: str) -> str:
    # Compare wording only; Whisper may swap ？ for ? or 。 and add spaces.
    return re.sub(r"[\s?？。，,.!！]", "", text)


def synthesize(text: str, directory: Path, pitch: float = 1.0, rate: int | None = None) -> bytes:
    aiff, wav = directory / "speech.aiff", directory / "speech.wav"
    say = ["say", "-v", "Meijia", *(["-r", str(rate)] if rate else []), "-o", str(aiff), text]
    subprocess.run(say, check=True)
    shift = ["-af", f"rubberband=pitch={pitch}"] if pitch != 1.0 else []
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(aiff), *shift, "-ac", "1", "-ar", "16000", str(wav)],
        check=True,
    )
    return wav.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8100")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--user-pitch", type=float, default=1.0, help="pitch ratio for the simulated user, e.g. 0.8")
    parser.add_argument("--user-rate", type=int, default=None, help="say words-per-minute for the simulated user")
    parser.add_argument("--save-audio", type=Path, default=None, help="directory for question/answer WAV clips")
    args = parser.parse_args()
    if args.save_audio:
        args.save_audio.mkdir(parents=True, exist_ok=True)
    session = str(uuid.uuid4())
    headers = {"X-GraphVoice-Session": session, "Origin": "http://127.0.0.1:3215"}
    client = httpx.Client(base_url=args.api, headers=headers, timeout=120)
    capabilities = client.get("/v1/capabilities").json()
    if capabilities.get("transcription") != "local_whisper" or capabilities.get("speech") != "system":
        raise SystemExit("本測試需要本機 Whisper 和系統朗讀。請啟動 Mac 展示版並指定 --api http://127.0.0.1:8101。")
    png = client.get("/v1/examples/crossing").content
    scene = client.post("/v1/scenes", files={"image": ("crossing.png", png, "image/png")}).json()["scene"]
    previous = None
    rows = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for index, (text, expected_intent) in enumerate(PHRASES, start=1):
                audio = synthesize(text, Path(tmp), args.user_pitch, args.user_rate)
                if args.save_audio:
                    # Video copy at 48 kHz from the same AIFF; the 16 kHz copy above is what Whisper heard.
                    shift = [f"rubberband=pitch={args.user_pitch},"] if args.user_pitch != 1.0 else []
                    clip = args.save_audio / f"{index:02d}-使用者-{expected_intent}.wav"
                    subprocess.run(
                        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(Path(tmp) / "speech.aiff"),
                         "-af", "".join(shift) + "aresample=48000", "-ac", "1", str(clip)],
                        check=True,
                    )
                response = client.post("/v1/transcriptions", files={"audio": ("q.wav", audio, "audio/wav")})
                heard = response.json().get("text", "").strip() if response.is_success else ""
                if not heard:
                    # Never substitute the known script for a missing transcript.
                    previous = None
                    rows.append({
                        "spoken": text, "expected_intent": expected_intent,
                        "transcript": "", "transcript_exact": False, "transcription_http": response.status_code,
                        "status": "transcription_failed", "intent": None, "display_text": None,
                        "speech_http": None, "speech_seconds": None,
                    })
                    continue
                body = {"text": heard, "previous_result_id": previous}
                result = client.post(f"/v1/scenes/{scene['scene_id']}/questions", json=body).json()
                previous = result.get("result_id")
                speech = client.post("/v1/speech", json={"scene_id": scene["scene_id"], "result_id": previous})
                seconds = None
                if speech.status_code == 200:
                    (Path(tmp) / "answer.wav").write_bytes(speech.content)
                    with wave.open(str(Path(tmp) / "answer.wav")) as answer:
                        seconds = round(answer.getnframes() / answer.getframerate(), 2)
                    if args.save_audio:
                        (args.save_audio / f"{index:02d}-系統回答-{expected_intent}.wav").write_bytes(speech.content)
                rows.append(
                    {
                        "spoken": text,
                        "expected_intent": expected_intent,
                        "transcription_http": response.status_code,
                        "transcript": heard,
                        "transcript_exact": _plain(heard) == _plain(text),
                        "status": result.get("status"),
                        "intent": (result.get("intent") or {}).get("intent"),
                        "display_text": result.get("display_text"),
                        "speech_http": speech.status_code,
                        "speech_seconds": seconds,
                    }
                )
    finally:
        client.delete(f"/v1/scenes/{scene['scene_id']}")
        client.close()
    args.output.mkdir(parents=True, exist_ok=True)
    summary = {
        "capabilities": capabilities,
        "voice": "macOS Meijia (zh-TW), synthesised; no correction applied before asking",
        "user_voice": {"pitch_ratio": args.user_pitch, "say_rate": args.user_rate},
        "phrases": len(rows),
        "transcript_exact": sum(row["transcript_exact"] for row in rows),
        "answered_as_heard": sum(row["status"] in {"answered", "no_visible_intersection"} for row in rows),
        "speech_ok": sum(bool(row["speech_seconds"]) for row in rows),
        "rows": rows,
    }
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()

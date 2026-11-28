"""Paired local synthetic ASR development experiment; never retain System Voice audio.

Run: .venv/bin/python scripts/evaluate_asr.py --output research/evidence/asr-<new-id>
The manifest/criteria are written before any synthesis or recognition. This is a
single-voice development comparison, not a holdout, real-speaker or browser test.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.providers import (
    BASE_SHA256,
    WHISPER_MATH_PROMPT,
    WHISPER_MATH_PROMPT_VERSION,
    Providers,
    ProviderUnavailable,
)

# Each check is an independently declared lexical expectation, not a generated answer.
# A value check allows Chinese or Arabic representation but never a homophone for the sign.
PHRASES = [
    ("兩條線的交點在哪裡？", {"intersection": r"交[點点]|相交"}),
    ("請問線 A 和線 B 在哪裡相交？", {"intersection": r"交[點点]|相交", "series_a": r"a", "series_b": r"b"}),
    (
        "當 x 等於負一點五時，線 A 的 y 是多少？",
        {"negative": r"[-負负]\s*(?:1|一)", "decimal": r"1[.點点]5|一[點点]五", "series_a": r"a"},
    ),
    (
        "當 x 等於負二點五時，線 B 的 y 是多少？",
        {"negative": r"[-負负]\s*(?:2|二)", "decimal": r"2[.點点]5|二[點点]五", "series_b": r"b"},
    ),
    ("x 等於零點五，線 A 的 y 是多少？", {"decimal": r"0[.點点]5|[零〇][點点]五", "series_a": r"a"}),
    ("x 等於二點七五，線 B 的 y 是多少？", {"decimal": r"2[.點点]75|二[點点]七五", "series_b": r"b"}),
    (
        "x 等於負零點二五，線 A 的 y 是多少？",
        {"negative": r"[-負负]\s*(?:0|零|〇)", "decimal": r"0[.點点]25|[零〇][點点]二五", "series_a": r"a"},
    ),
    ("x 等於三點五時，線 B 的 y 是多少？", {"decimal": r"3[.點点]5|三[點点]五", "series_b": r"b"}),
    ("x 等於負三時，線 A 的 y 是多少？", {"negative": r"[-負负]\s*(?:3|三)", "series_a": r"a"}),
    ("x 等於零時，線 B 的 y 是多少？", {"zero": r"0|零|〇", "series_b": r"b"}),
    ("另一條呢？", {"follow_up": r"另[一壹]條|另[一壹]条"}),
    ("另外一條線呢？", {"follow_up": r"另外[一壹]條|另外[一壹]条"}),
    ("請概述這張圖。", {"overview": r"概述"}),
    ("請列出兩條線。", {"list_series": r"列出|[兩两]條|[兩两]条"}),
    (
        "x 等於負四點五，請查線 B。",
        {"negative": r"[-負负]\s*(?:4|四)", "decimal": r"4[.點点]5|四[點点]五", "series_b": r"b"},
    ),
    ("x 等於一點二五，請查線 A。", {"decimal": r"1[.點点]25|一[點点]二五", "series_a": r"a"}),
    ("剛才那個交點的 x 是多少？", {"intersection": r"交[點点]", "component_x": r"x"}),
    ("剛才那個交點的 y 是多少？", {"intersection": r"交[點点]", "component_y": r"y"}),
    (
        "x 等於負零點五時，線 B 的 y 是多少？",
        {"negative": r"[-負负]\s*(?:0|零|〇)", "decimal": r"0[.點点]5|[零〇][點点]五", "series_b": r"b"},
    ),
    ("x 等於四點二五時，線 A 的 y 是多少？", {"decimal": r"4[.點点]25|四[點点]二五", "series_a": r"a"}),
]


# V2 criteria correction, declared before this run: exact numeric lexical boundaries
# prevent -3 from passing for -30; trailing decimal zeros are equivalent. Both
# "另一條" and "另外一條" preserve the same follow-up intent. x/y tokens are
# checked for read-y prompts instead of crediting a correct number alone.
def numeric_pattern(arabic: str, chinese: str) -> str:
    boundary = "0-9.零〇一二三四五六七八九十百千"
    digits = re.escape(arabic).replace(r"\.", "[.點点]")
    suffix = "0*" if "." in arabic else r"(?:[.點点]0+)?"
    return rf"(?<![{boundary}])(?:{digits}{suffix}|{chinese})(?![{boundary}])"


EXPECTED_DECIMALS = {
    3: ("1.5", "一[點点]五"),
    4: ("2.5", "二[點点]五"),
    5: ("0.5", "[零〇][點点]五"),
    6: ("2.75", "二[點点]七五"),
    7: ("0.25", "[零〇][點点]二五"),
    8: ("3.5", "三[點点]五"),
    15: ("4.5", "四[點点]五"),
    16: ("1.25", "一[點点]二五"),
    19: ("0.5", "[零〇][點点]五"),
    20: ("4.25", "四[點点]二五"),
}
for index, (phrase, checks) in enumerate(PHRASES, 1):
    if index in EXPECTED_DECIMALS:
        checks["decimal"] = numeric_pattern(*EXPECTED_DECIMALS[index])
    if "negative" in checks:
        checks["negative"] = r"[-負负]\s*(?:[0-9零〇一二三四五六七八九])"
    if index == 9:
        checks["value_three"] = numeric_pattern("3", "三")
    if index == 10:
        checks["zero"] = numeric_pattern("0", "[零〇]")
    if "x" in phrase and "的 y" in phrase:
        checks["component_y"] = r"(?<![a-z])y(?![a-z])"
        checks["input_x"] = r"(?<![a-z])x(?![a-z])"
    for name, symbol in [("series_a", "a"), ("series_b", "b")]:
        if name in checks:
            checks[name] = rf"(?<![a-z]){symbol}(?![a-z])"
    if "follow_up" in checks:
        checks["follow_up"] = r"另(?:外)?[一壹][條条]"


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("−", "-")
    return "".join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P"))


def score(text: str, checks: dict[str, str]) -> dict[str, bool]:
    # Keep punctuation, decimal points and minus signs for critical lexical scoring.
    candidate = unicodedata.normalize("NFKC", text).lower().replace("−", "-")
    return {name: bool(re.search(pattern, candidate)) for name, pattern in checks.items()}


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        nxt = [i]
        for j, right in enumerate(b, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j - 1] + (left != right)))
        row = nxt
    return row[-1]


def command(args: list[str], timeout: int = 60) -> bytes:
    result = subprocess.run(args, check=True, capture_output=True, timeout=timeout)
    return result.stdout + result.stderr


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    # Never overwrite an existing frozen evidence directory.
    args.output.mkdir(parents=True, exist_ok=False)
    providers = Providers()
    providers.asr_mode = "local_whisper"  # This experiment cannot select a cloud mode.
    if providers.capabilities().transcription != "local_whisper" or not shutil.which("say"):
        raise SystemExit("Verified local Whisper model, whisper-cli, ffmpeg and macOS say are required")
    phrases = [
        {"id": f"synth-{i:02}", "reference": text, "checks": checks}
        for i, (text, checks) in enumerate(PHRASES, 1)
    ]
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "kind": "synthetic_development_paired",
        "criteria_version": "critical-lexical-v3",
        "prior_exploration": "Earlier development runs v1/v2 are retained unchanged. V1 had prefix-number scoring/strict synonyms; v2 also required an unstated x token in a y-component follow-up. V3 corrects these lexical criteria before running and is the final report.",
        "phrase_count": len(phrases),
        "voice": "Meijia",
        "voice_locale": "zh_TW",
        "rate": 170,
        "os": platform.platform(),
        "python": platform.python_version(),
        "whisper_version": command(["whisper-cli", "--version"]).decode().strip(),
        "model": "whisper.cpp/base-multilingual",
        "model_sha256": BASE_SHA256,
        "prompt_version": WHISPER_MATH_PROMPT_VERSION,
        "prompt": WHISPER_MATH_PROMPT,
        "prompt_sha256": hashlib.sha256(WHISPER_MATH_PROMPT.encode()).hexdigest(),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "conditions": ["no_prompt", "math_prompt"],
        "threads": 4,
        "language": "zh",
        "gpu": False,
        "criteria": {
            "primary": "A phrase passes only if every predeclared critical lexical check passes.",
            "key_error_rate": "failed critical checks / all critical checks; not word error rate.",
            "secondary": "character edit distance / normalized reference characters; no simplified/traditional conversion.",
            "default_policy": "Enable only if more phrases pass, total failed checks decreases, and no phrase regresses.",
            "limitations": "One Mac synthetic voice, 20 development phrases, direct WAV input; no browser, real speaker, noise or BLV validation.",
        },
        "audio_policy": "All synthesized audio is temporary local technical input, deleted; no distributable System Voice audio.",
        "phrases": phrases,
    }
    (args.output / "evaluate_asr.py").write_bytes(Path(__file__).read_bytes())
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    (args.output / "manifest.json").write_bytes(manifest_bytes)
    (args.output / "manifest.sha256").write_text(hashlib.sha256(manifest_bytes).hexdigest() + "\n")
    records = []
    with (
        (args.output / "predictions.jsonl").open("x") as log,
        tempfile.TemporaryDirectory(prefix="graphvoice-asr-paired-") as tmp,
    ):
        root = Path(tmp)
        for item in phrases:
            directory = root / item["id"]
            directory.mkdir()
            text_file, aiff, wav = directory / "input.txt", directory / "input.aiff", directory / "input.wav"
            text_file.write_text(item["reference"])
            command(["say", "-v", "Meijia", "-r", "170", "-f", str(text_file), "-o", str(aiff)])
            command(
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
                    "16000",
                    "-c:a",
                    "pcm_s16le",
                    str(wav),
                ]
            )
            audio = wav.read_bytes()
            # Alternate order deterministically to reduce systematic warm/cache ordering bias.
            conditions = [False, True] if int(item["id"][-2:]) % 2 else [True, False]
            for enabled in conditions:
                providers.whisper_math_prompt = enabled
                started = time.monotonic()
                record = {
                    "id": item["id"],
                    "condition": "math_prompt" if enabled else "no_prompt",
                    "audio_sha256": hashlib.sha256(audio).hexdigest(),
                    "audio_bytes": len(audio),
                }
                try:
                    result = providers.transcribe(audio, "audio/wav")
                    critical = score(result.text, item["checks"])
                    ref = normalized(item["reference"])
                    record.update(
                        status="completed",
                        raw_text=result.text,
                        hints=result.confirmation_hints,
                        checks=critical,
                        passed=all(critical.values()),
                        char_errors=distance(ref, normalized(result.text)),
                        reference_chars=len(ref),
                    )
                except (ProviderUnavailable, ValueError, OSError) as exc:
                    record.update(
                        status="error",
                        error_type=type(exc).__name__,
                        raw_text=None,
                        checks={key: False for key in item["checks"]},
                        passed=False,
                    )
                record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
                records.append(record)
                log.write(json.dumps(record, ensure_ascii=False) + "\n")
                log.flush()
                print(item["id"], record["condition"], record["passed"], record["raw_text"], flush=True)
            # Delete each fixture immediately once both conditions complete.
            shutil.rmtree(directory)
    summary = {"phrase_count": len(phrases), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest()}
    for condition in ["no_prompt", "math_prompt"]:
        rows = [r for r in records if r["condition"] == condition]
        checks = sum(len(r["checks"]) for r in rows)
        failed = sum(not v for r in rows for v in r["checks"].values())
        chars = sum(r.get("reference_chars", 0) for r in rows)
        summary[condition] = {
            "completed": sum(r["status"] == "completed" for r in rows),
            "passed_phrases": sum(r["passed"] for r in rows),
            "failed_checks": failed,
            "total_checks": checks,
            "key_error_rate": failed / checks,
            "character_error_rate": sum(r.get("char_errors", 0) for r in rows) / chars if chars else None,
        }
    pairs = {item["id"]: {r["condition"]: r for r in records if r["id"] == item["id"]} for item in phrases}
    summary["improved"] = [
        key
        for key, pair in pairs.items()
        if not pair["no_prompt"]["passed"] and pair["math_prompt"]["passed"]
    ]
    summary["regressed"] = [
        key
        for key, pair in pairs.items()
        if pair["no_prompt"]["passed"] and not pair["math_prompt"]["passed"]
    ]
    before, after = summary["no_prompt"], summary["math_prompt"]
    summary["enable_by_predeclared_policy"] = (
        after["passed_phrases"] > before["passed_phrases"]
        and after["failed_checks"] < before["failed_checks"]
        and not summary["regressed"]
    )
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    lines = [
        "# 本機 ASR 配對開發實測",
        "",
        "單一 Meijia zh_TW 合成聲音；非真人、非瀏覽器、非封存 holdout。音訊已刪除。",
        "",
        "| 條件 | 完成 | 全關鍵檢查通過句 | 關鍵檢查錯誤 |",
        "|---|---:|---:|---:|",
    ]
    for name in ["no_prompt", "math_prompt"]:
        row = summary[name]
        lines.append(
            f"| {name} | {row['completed']}/20 | {row['passed_phrases']}/20 | {row['failed_checks']}/{row['total_checks']} |"
        )
    lines += [
        "",
        f"依預宣告政策可預設啟用：{summary['enable_by_predeclared_policy']}。",
        f"改善句：{summary['improved']}；退步句：{summary['regressed']}。",
        "",
        "這是關鍵詞彙檢查錯誤率，並非 WER 或完整語意正確率；不保證實際錄音或視障學生表現。",
        "同音字不自動改寫；任何逐字稿仍需使用者確認。",
        "",
        "## 逐句原始結果",
        "",
        "| ID | 參考句 | 無提示 | 數學提示 |",
        "|---|---|---|---|",
    ]
    for item in phrases:
        pair = pairs[item["id"]]
        lines.append(
            f"| {item['id']} | {item['reference']} | {pair['no_prompt']['raw_text']} | {pair['math_prompt']['raw_text']} |"
        )
    (args.output / "report.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

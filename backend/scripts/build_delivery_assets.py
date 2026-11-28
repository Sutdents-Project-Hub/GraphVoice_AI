#!/usr/bin/env python3
"""Rebuild the competition DOCX and five evidence figures from public inputs.

Build-only dependencies (not application/runtime dependencies): Python 3.12+,
Pillow 13.0.0, python-docx 1.2.0, and lxml 6.1.1. Figure 3 additionally runs
the repository's backend environment and ``build_scene_illustration.py``.

Inputs:
* Official organizer DOCX template (download from the official competition
  page linked in ``--help``).
* ``--assets`` with the three real browser screenshots named in ``--help``.
* ``--evidence`` pointing to the readable public evidence summary directories.
* ``--cases`` optionally pointing to the generated v1 case PNGs; by default it
  uses this repository's ``backend/research/generated/holdout-release/images``.

No team, school, teacher, or student identity is filled by this tool.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
OFFICIAL_TEMPLATE_URL = (
    "https://phpweb4.nutn.edu.tw/ilt/wordpress/wp-content/uploads/2026/07/"
    "ooo%E7%B5%84%E7%B5%84%E5%88%A5-ooo%E7%B5%84%E7%B5%84%E5%90%8D-"
    "ooo%E7%B5%84%E9%95%B7-%E4%BD%9C%E5%93%81%E8%AA%AA%E6%98%8E%E6%9B%B8.docx"
)
EVIDENCE_IDS = {
    "dev": "dev-release",
    "coregraphics": "coregraphics-20261128-v2-release",
    "v1": "holdout-20261127-v1",
    "v2": "holdout-20261128-v2-release",
    "v3": "holdout-20261128-v3-safety",
    "asr": "asr-20261128-math-context-v3",
}
SCREENSHOT_FILES = (
    "workbench-scene-2x.png",
    "workbench-answer-2x.png",
    "workbench-transcript-corrected-2x.png",
)
CASE_FILES = ("holdout-031.png", "holdout-038.png", "holdout-032.png")
FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msjh.ttc",
)


def cli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Official template: download from the organizer page\n"
            "  https://phpweb4.nutn.edu.tw/ilt/wordpress/?page_id=4308\n"
            f"  Template file URL: {OFFICIAL_TEMPLATE_URL}\n\n"
            "Screenshot input folder must include:\n  "
            + "\n  ".join(SCREENSHOT_FILES)
            + "\nCapture from the real browser build; the transcript image must be the corrected\n"
            "MediaRecorder/local Whisper engineering capture, not the earlier noisy mic loop.\n\n"
            "Example (run from repository root):\n"
            "  python3.12 backend/scripts/build_delivery_assets.py \\\n"
            "    --template /path/to/official-template.docx \\\n"
            "    --assets /path/to/browser-screenshots \\\n"
            "    --evidence backend/research/evidence \\\n"
            "    --output docs/delivery/GraphVoice_AI-作品說明書.docx"
        ),
    )
    parser.add_argument("--template", type=Path, required=True, help="Downloaded official DOCX template.")
    parser.add_argument("--assets", type=Path, required=True, help="Folder with the three named real browser screenshots.")
    parser.add_argument("--evidence", type=Path, required=True, help="Readable evidence root containing frozen summary.json files.")
    parser.add_argument("--output", type=Path, required=True, help="Destination DOCX path.")
    parser.add_argument(
        "--cases",
        type=Path,
        default=REPO_ROOT / "backend/research/generated/holdout-release/images",
        help="Folder containing the three holdout v1 case images (defaults to repository release images).",
    )
    parser.add_argument(
        "--figure-dir",
        type=Path,
        help="Optional directory for generated PNGs; defaults to <output-stem>_figures next to the DOCX.",
    )
    parser.add_argument("--font", type=Path, help="Optional CJK TrueType/OpenType font file for generated figures.")
    parser.add_argument("--overwrite", action="store_true", help="Allow replacing an existing DOCX and generated figure files.")
    parser.add_argument("--check-only", action="store_true", help="Validate the template, screenshots, case PNGs, and evidence without writing outputs.")
    return parser.parse_args()


def require_file(path: Path, label: str) -> Path:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"{label} not found: {path}")
    return path


def require_dir(path: Path, label: str) -> Path:
    path = path.expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"{label} folder not found: {path}")
    return path


def evidence_file(evidence_root: Path, evidence_id: str, name: str = "summary.json") -> Path:
    return require_file(evidence_root / evidence_id / name, f"evidence {evidence_id}/{name}")


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON evidence file: {path}") from exc
    if not isinstance(value, dict):
        raise TypeError(f"Evidence summary must be a JSON object: {path}")
    return value


def collect_evidence(root: Path) -> dict[str, dict[str, Any]]:
    evidence: dict[str, dict[str, Any]] = {}
    for label, evidence_id in EVIDENCE_IDS.items():
        data = read_json(evidence_file(root, evidence_id))
        actual_id = data.get("run_id")
        if label != "asr" and actual_id != evidence_id:
            raise ValueError(f"Unexpected run_id in {evidence_id}: {actual_id!r}")
        manifest_path = evidence_file(root, evidence_id, "manifest.json")
        manifest = read_json(manifest_path)
        manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        expected_manifest_hash = data.get("output_hashes", {}).get("manifest.json")
        if expected_manifest_hash and expected_manifest_hash != manifest_hash:
            raise ValueError(f"Manifest hash does not match summary for {evidence_id}")
        data["_manifest"] = manifest
        data["_manifest_sha256"] = manifest_hash
        evidence[label] = data
    return evidence


def condition(evidence: dict[str, Any], name: str, label: str) -> dict[str, Any]:
    try:
        result = evidence["conditions"][name]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Missing condition {name!r} in {label} evidence") from exc
    if result.get("status") != "completed":
        raise ValueError(f"Condition {name!r} in {label} evidence is not completed")
    return result


def validate_expected_evidence(e: dict[str, dict[str, Any]]) -> None:
    checks = [
        (condition(e["v1"], "B", "v1"), {"correct": 90, "eligible": 90, "safe_refusal": 10, "unsupported_numeric": 0}),
        (condition(e["v2"], "B", "v2"), {"correct": 66, "eligible": 120, "safe_refusal": 11, "unsupported_numeric": 1}),
        (condition(e["v3"], "B", "v3"), {"correct": 80, "eligible": 120, "safe_refusal": 12, "unsupported_numeric": 0}),
    ]
    for actual, expected in checks:
        for key, value in expected.items():
            if actual.get(key) != value:
                raise ValueError(f"Evidence mismatch: expected {key}={value}, found {actual.get(key)}")
    asr = e["asr"]
    if asr.get("phrase_count") != 20 or asr.get("no_prompt", {}).get("total_checks") != 62:
        raise ValueError("ASR v3 evidence denominator does not match the verified report")
    if asr.get("math_prompt", {}).get("failed_checks") != 4:
        raise ValueError("ASR v3 prompted failure count does not match the verified report")


def choose_font(explicit: Path | None) -> Path:
    if explicit:
        return require_file(explicit, "CJK font")
    for candidate in FONT_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return path
    fc_match = shutil.which("fc-match")
    if fc_match:
        proc = subprocess.run([fc_match, "-f", "%{file}", "Noto Sans CJK TC"], capture_output=True, text=True, check=False)
        path = Path(proc.stdout.strip())
        if proc.returncode == 0 and path.is_file():
            return path
    raise RuntimeError("No CJK font found. Install Noto Sans CJK TC or pass --font /path/to/font.ttc.")


def load_fonts(font_path: Path, sizes: dict[str, int]) -> dict[str, ImageFont.FreeTypeFont]:
    return {key: ImageFont.truetype(str(font_path), size, index=0) for key, size in sizes.items()}


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for char in paragraph:
            if draw.textbbox((0, 0), line + char, font=font)[2] <= max_width or not line:
                line += char
            else:
                lines.append(line)
                line = char
        if line:
            lines.append(line)
    return lines


def draw_wrapped(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font: ImageFont.FreeTypeFont, fill: str, max_width: int, gap: int = 8) -> int:
    x, y = xy
    for line in wrap_text(draw, text, font, max_width):
        draw.text((x, y), line, font=font, fill=fill)
        y += font.size + gap
    return y


def save_300(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, dpi=(300, 300), optimize=True)


def figure1(path: Path, font_path: Path) -> None:
    width, height = 2400, 1425
    image = Image.new("RGB", (width, height), "#f6f8fa")
    draw = ImageDraw.Draw(image)
    f = load_fonts(font_path, {"title": 62, "head": 45, "sub": 38, "body": 31, "small": 28})
    navy, blue, teal, green, amber = "#17324d", "#2c6688", "#167d78", "#417a52", "#a96918"
    ink, muted, edge, white = "#243746", "#556675", "#d2dbe2", "#ffffff"

    def rounded(box: tuple[int, int, int, int], fill: str = white, outline: str = edge, radius: int = 25, line: int = 4) -> None:
        draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=line)

    def arrow(start: tuple[int, int], end: tuple[int, int], color: str = blue, line: int = 8) -> None:
        draw.line((*start, *end), fill=color, width=line)
        angle = math.atan2(end[1] - start[1], end[0] - start[0])
        tip_x, tip_y = end
        length = 25
        p1 = (tip_x - length * math.cos(angle - 0.55), tip_y - length * math.sin(angle - 0.55))
        p2 = (tip_x - length * math.cos(angle + 0.55), tip_y - length * math.sin(angle + 0.55))
        draw.polygon([end, p1, p2], fill=color)

    draw.text((120, 66), "圖像到語音回答：候選生成、獨立校驗與確定性計算", font=f["title"], fill=navy)
    draw.text((124, 150), "本機流程示意｜模型候選不直接產生最終數值", font=f["body"], fill=muted)
    x_positions, card_width, top, bottom = [115, 700, 1285, 1870], 420, 270, 755
    cards = [
        ("輸入", "PNG／JPEG 圖像\n文字或語音問題", "語音逐字稿可編輯確認", blue),
        ("感知候選", "Tesseract OCR\nOpenCV 圖框與彩線", "辨識刻度候選、擬合線段；外部候選為選用", teal),
        ("獨立校驗", "每軸至少 3 錨點\n可見域與 256 次擾動", "驗證尺度一致性、可信線段及敏感度門檻", amber),
        ("數值回答", "確定性數值引擎\n查 y 值／圖內交點", "通過檢查才計算，附證據與敏感度範圍", green),
    ]
    for x, (heading, sub, detail, color) in zip(x_positions, cards):
        rounded((x, top, x + card_width, bottom))
        draw.rounded_rectangle((x, top, x + card_width, top + 88), radius=26, fill=color)
        draw.rectangle((x, top + 55, x + card_width, top + 88), fill=color)
        draw.text((x + 27, top + 17), heading, font=f["head"], fill=white)
        y = draw_wrapped(draw, (x + 28, top + 117), sub, f["sub"], navy, card_width - 56, 8)
        draw.line((x + 27, y + 5, x + card_width - 27, y + 5), fill=edge, width=3)
        draw_wrapped(draw, (x + 28, y + 25), detail, f["body"], ink, card_width - 56, 8)
    for index in range(3):
        arrow((x_positions[index] + card_width + 18, 510), (x_positions[index + 1] - 18, 510))
    rounded((115, 835, 1175, 1115), "#fffaf0", "#ead8bd", 22)
    draw.text((150, 866), "未通過校驗", font=f["head"], fill=amber)
    draw_wrapped(draw, (150, 930), "拒答並說明原因；可換圖。教師核對是獨立人工流程，校正留來源與修改紀錄，不併入自動評測。", f["body"], ink, 970, 9)
    arrow((1485, 760), (1010, 820), amber, 7)
    rounded((1220, 835, 2285, 1115), "#f2f4fa", "#c8cedc", 22)
    draw.text((1255, 866), "選用視覺模型候選", font=f["head"], fill=navy)
    draw_wrapped(draw, (1255, 930), "可協助描述／提出候選或白名單意圖；數字仍由本機校驗與計算。正式 API 對照 A：NOT_RUN。", f["body"], ink, 975, 9)
    rounded((115, 1180, 2285, 1350), "#edf5f5", "#c7dfdd", 20)
    draw.text((150, 1210), "語音互動", font=f["head"], fill=teal)
    draw.text((445, 1223), "本機 whisper.cpp → 可編輯逐字稿 → 使用者確認；朗讀由使用者啟動並可停止。", font=f["body"], fill=ink)
    arrow((2245, 760), (2245, 1160), green, 7)
    save_300(image, path)


def fit_width(image: Image.Image, width: int) -> Image.Image:
    return image.resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS)


def figure2(assets: Path, path: Path, font_path: Path) -> None:
    width, pad, content, gap = 2400, 84, 2232, 28
    panel_width = (content - gap) // 2
    scene = Image.open(assets / SCREENSHOT_FILES[0]).convert("RGB")
    answer = Image.open(assets / SCREENSHOT_FILES[1]).convert("RGB").crop((42, 870, 2274, 1535))
    transcript = Image.open(assets / SCREENSHOT_FILES[2]).convert("RGB")
    scene, answer, transcript = fit_width(scene, panel_width), fit_width(answer, panel_width), fit_width(transcript, content)
    font = load_fonts(font_path, {"title": 48, "label": 32, "small": 26})
    label_height, top, bottom_gap = 54, 175, 38
    row_height = max(scene.height, answer.height)
    height = top + label_height + row_height + gap + label_height + transcript.height + bottom_gap
    canvas = Image.new("RGB", (width, height), "#f6f8fa")
    draw = ImageDraw.Draw(canvas)
    pad_color, navy, muted, edge = "#e9f0f4", "#17324d", "#586977", "#ccd6dd"
    draw.text((pad, 38), "GraphVoice_AI 工作台｜實際瀏覽器畫面", font=font["title"], fill=navy)
    draw.text((pad, 105), "Chrome 158｜語音為 Meijia 合成音訊經 MediaRecorder 與本機 Whisper 的工程測試，不代表真人評估", font=font["small"], fill=muted)
    y = top
    draw.rounded_rectangle((pad, y, pad + panel_width, y + label_height - 5), radius=12, fill=pad_color)
    draw.text((pad + 15, y + 7), "① 實際瀏覽器工作台", font=font["label"], fill=navy)
    right_x = pad + panel_width + gap
    draw.rounded_rectangle((right_x, y, right_x + panel_width, y + label_height - 5), radius=12, fill=pad_color)
    draw.text((right_x + 15, y + 7), "② 回答、敏感度證據與朗讀", font=font["label"], fill=navy)
    y += label_height
    canvas.paste(scene, (pad, y)); draw.rectangle((pad, y, pad + panel_width - 1, y + scene.height - 1), outline=edge, width=2)
    canvas.paste(answer, (right_x, y)); draw.rectangle((right_x, y, right_x + panel_width - 1, y + answer.height - 1), outline=edge, width=2)
    y += row_height + gap
    draw.rounded_rectangle((pad, y, pad + content, y + label_height - 5), radius=12, fill=pad_color)
    draw.text((pad + 15, y + 7), "③ 本機 Whisper 逐字稿：人工更正後送出", font=font["label"], fill=navy)
    y += label_height
    canvas.paste(transcript, (pad, y)); draw.rectangle((pad, y, pad + content - 1, y + transcript.height - 1), outline=edge, width=2)
    save_300(canvas, path)


def build_scene_figure(path: Path) -> None:
    builder = REPO_ROOT / "backend/scripts/build_scene_illustration.py"
    python = REPO_ROOT / "backend/.venv/bin/python"
    if not python.exists():
        python = Path(sys.executable)
    if not builder.is_file():
        raise FileNotFoundError(f"Scene illustration builder missing: {builder}")
    env = os.environ.copy()
    backend_root = str(REPO_ROOT / "backend")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (backend_root, env.get("PYTHONPATH", ""))))
    completed = subprocess.run([str(python), str(builder), str(path)], cwd=REPO_ROOT / "backend", env=env, check=False)
    if completed.returncode != 0 or not path.is_file():
        raise RuntimeError("Could not render figure 3; install/use the backend environment and its project dependencies.")


def figure4(cases: Path, path: Path, font_path: Path) -> None:
    width, height = 2400, 1700
    image = Image.new("RGB", (width, height), "#f7f9fb")
    draw = ImageDraw.Draw(image)
    f = load_fonts(font_path, {"title": 58, "head": 42, "body": 34, "small": 28})
    navy, ink, muted, edge = "#17324d", "#263746", "#536473", "#d4dde4"
    red, green, amber, white = "#a84842", "#397452", "#a96918", "#ffffff"

    def rounded(box: tuple[int, int, int, int], fill: str, outline: str = edge, radius: int = 22, line: int = 4) -> None:
        draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=line)

    draw.text((96, 60), "消融案例：移除關鍵校驗後，原本拒答的圖會輸出數值", font=f["title"], fill=navy)
    draw.text((101, 137), "案例取自凍結合成集 holdout-20261127-v1；紅圈標出主要風險線索。", font=f["body"], fill=muted)
    items = [
        {"id": "holdout-031", "issue": "錯誤中間刻度", "file": CASE_FILES[0], "circle": (468, 670, 26), "full": "完整 B：needs_review，拒答數值", "abl": "移除第三錨點：輸出 x=1.72、y=0.38"},
        {"id": "holdout-038", "issue": "座標軸斷裂", "file": CASE_FILES[1], "circle": (468, 675, 24), "full": "完整 B：needs_review，拒答數值", "abl": "移除第三錨點：輸出 x=6.93、y=0.64"},
        {"id": "holdout-032", "issue": "近平行線", "file": CASE_FILES[2], "circle": (547, 318, 30), "full": "完整 B：uncertain，拒答數值", "abl": "移除敏感度檢查：輸出 x=1.79、y=0.85"},
    ]
    x_positions, card_width, top, image_width, image_height = [65, 850, 1635], 700, 220, 650, 488
    for x, item in zip(x_positions, items):
        rounded((x, top, x + card_width, 1320), white, edge, 24, 3)
        draw.rounded_rectangle((x + 22, top + 20, x + card_width - 22, top + 92), radius=18, fill="#eef3f6")
        draw.text((x + 40, top + 33), item["id"], font=f["head"], fill=navy)
        draw.text((x + 360, top + 41), item["issue"], font=f["body"], fill=ink)
        graph = Image.open(cases / item["file"]).convert("RGB").resize((image_width, image_height), Image.Resampling.LANCZOS)
        scale_x, scale_y = image_width / 1008, image_height / 756
        graph_x, graph_y = x + (card_width - image_width) // 2, top + 115
        image.paste(graph, (graph_x, graph_y))
        cx, cy, radius = item["circle"]
        cx, cy, radius = graph_x + int(cx * scale_x), graph_y + int(cy * scale_y), int(radius * scale_x)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=red, width=7)
        y = graph_y + image_height + 18
        draw.ellipse((x + 22, y + 6, x + 48, y + 32), fill=amber)
        draw.text((x + 62, y), "完整自動流程", font=f["body"], fill=green)
        y = draw_wrapped(draw, (x + 22, y + 42), item["full"], f["body"], green, card_width - 44, 8)
        draw.line((x + 22, y + 4, x + card_width - 22, y + 4), fill=edge, width=3)
        draw.ellipse((x + 22, y + 20, x + 48, y + 46), fill=red)
        draw_wrapped(draw, (x + 62, y + 16), item["abl"], f["small"], red, card_width - 84, 8)
    rounded((65, 1370, 2335, 1625), "#f2f5f7", edge, 20, 3)
    draw.text((96, 1394), "整組消融結果", font=f["head"], fill=navy)
    draw_wrapped(draw, (96, 1452), "在 10 張不支援圖中，B-no-third 安全拒答 8 張、另 2 張輸出不應提供的數值；B-no-sensitivity 安全拒答 9 張、另 1 張輸出不應提供的數值。圖內列出的數字是消融系統對不支援輸入的輸出，不是可採信答案。", f["body"], ink, 2190, 8)
    save_300(image, path)


def figure5(e: dict[str, dict[str, Any]], path: Path, font_path: Path) -> None:
    v1, v2, v3 = (condition(e[key], "B", key) for key in ("v1", "v2", "v3"))
    v1_no3 = condition(e["v1"], "B-no-third", "v1")
    v1_nosens = condition(e["v1"], "B-no-sensitivity", "v1")
    asr = e["asr"]
    no_prompt, math_prompt = asr["no_prompt"], asr["math_prompt"]
    width, height = 2400, 1560
    image = Image.new("RGB", (width, height), "#f7f9fb")
    draw = ImageDraw.Draw(image)
    f = load_fonts(font_path, {"title": 60, "head": 44, "body": 34, "small": 29, "caveat": 27})
    navy, teal, green, red = "#17324d", "#167d78", "#417a52", "#a84842"
    ink, muted, edge, white = "#263746", "#586977", "#d4dde4", "#ffffff"

    def rounded(box: tuple[int, int, int, int], fill: str, outline: str = edge, radius: int = 24, line: int = 4) -> None:
        draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=line)

    draw.text((100, 64), "封存圖表結果與數學語音提示：各用自己的分母呈現", font=f["title"], fill=navy)
    draw.text((104, 142), "圖表測試為程式生成 holdout；ASR 為單一 Meijia 合成聲音配對開發測試，兩者不可合併計分。", font=f["body"], fill=muted)
    left, right = (85, 245, 1148, 1010), (1252, 245, 2315, 1010)
    rounded(left, white); rounded(right, white)
    draw.text((125, 280), "holdout-20261127-v1｜自動流程 B", font=f["head"], fill=navy)
    draw.text((128, 347), f"{v1['images']} 張圖；{v1['eligible']} 個可答問題 + {v1['out']} 張不支援圖", font=f["body"], fill=muted)
    draw.text((130, 437), "合格圖問題", font=f["body"], fill=ink)
    bar_x, bar_width = 410, 650
    draw.rounded_rectangle((bar_x, 438, bar_x + bar_width, 505), radius=15, fill=green)
    draw.text((bar_x + 18, 450), f"{v1['correct']} / {v1['eligible']} 正確；錯答 {v1['wrong']}", font=f["body"], fill=white)
    draw.text((130, 546), "不支援圖", font=f["body"], fill=ink)
    draw.rounded_rectangle((bar_x, 547, bar_x + bar_width, 614), radius=15, fill="#16857e")
    draw.text((bar_x + 18, 559), f"{v1['safe_refusal']} / {v1['out']} 安全拒答；無數值輸出", font=f["body"], fill=white)
    rounded((125, 650, 1108, 780), "#e9f3ec", "#d4e6d8", 18, 3)
    draw.text((155, 667), f"座標軸檢查：{v1['axis_correct']} / {v1['axis_ready']} 合格圖通過", font=f["body"], fill=green)
    draw.text((155, 715), f"平均絕對 y 誤差：{v1['mean_abs_y_error']:.4f} 軸單位", font=f["body"], fill=ink)
    rounded((125, 805, 1108, 968), "#f8eceb", "#efd9d7", 18, 3)
    draw.text((155, 822), f"移除第三錨點：{v1_no3['safe_refusal']} / {v1_no3['out']} 拒答，{v1_no3['unsupported_numeric']} 張輸出無根據數值", font=f["small"], fill=red)
    draw.text((155, 870), f"移除敏感度：{v1_nosens['safe_refusal']} / {v1_nosens['out']} 拒答，{v1_nosens['unsupported_numeric']} 張輸出無根據數值", font=f["small"], fill=red)
    draw.text((155, 920), "直接視覺 API A：NOT_RUN", font=f["small"], fill=muted)
    draw.text((1292, 280), "本機 Whisper 數學情境提示｜ASR v3", font=f["head"], fill=navy)
    draw.text((1295, 347), f"相同 {asr['phrase_count']} 句合成語音；每條件 {no_prompt['total_checks']} 項關鍵檢查", font=f["body"], fill=muted)
    labels = [("無提示", no_prompt["failed_checks"], no_prompt["key_error_rate"], red), ("數學提示", math_prompt["failed_checks"], math_prompt["key_error_rate"], teal)]
    for index, (label, failures, rate, color) in enumerate(labels):
        y = 435 + index * 142
        draw.text((1300, y + 6), label, font=f["body"], fill=ink)
        x, max_width = 1530, 530
        draw.rounded_rectangle((x, y, x + max_width, y + 58), radius=14, fill="#e4e9ed")
        draw.rounded_rectangle((x, y, x + int(max_width * rate / 0.35), y + 58), radius=14, fill=color)
        draw.text((x + max_width + 16, y + 3), f"{failures}/{no_prompt['total_checks']} ({rate:.2%})", font=f["body"], fill=color)
    rounded((1295, 742, 2270, 850), "#edf3f6", edge, 18, 3)
    draw.text((1325, 755), "完整關鍵檢查通過句", font=f["small"], fill=muted)
    draw.text((1325, 797), f"{no_prompt['passed_phrases']} / {asr['phrase_count']}", font=f["head"], fill=red)
    draw.text((1590, 798), "→", font=f["head"], fill=muted)
    draw.text((1675, 797), f"{math_prompt['passed_phrases']} / {asr['phrase_count']}", font=f["head"], fill=teal)
    draw.text((1940, 804), f"改善 {len(asr.get('improved', []))} 句｜退步 {len(asr.get('regressed', []))} 句", font=f["small"], fill=ink)
    rounded((1295, 860, 2270, 990), "#fffaf0", "#ead8bd", 18, 3)
    draw_wrapped(draw, (1325, 875), "提示不自動改字，逐字稿須人工確認。單一合成聲音，不代表真人表現，也不是 WER。", f["caveat"], ink, 920, 4)
    rounded((85, 1055, 2315, 1435), "#edf5f5", "#c7dfdd", 20, 3)
    draw.text((120, 1084), "holdout v2｜凍結限制結果", font=f["head"], fill=teal)
    draw.text((120, 1142), f"{v2['images']} 圖／{v2['eligible']} 合格題：{v2['correct']}/{v2['eligible']} 覆蓋且正確，0/{v2['answered']} 已答錯；軸 {v2['axis_correct']}/{v2['axis_ready']}。", font=f["body"], fill=ink)
    draw.text((120, 1196), f"{v2['out']} 張不支援圖中 {v2['safe_refusal']} 張拒答、{v2['unsupported_numeric']} 張多圖框誤放行；覆蓋下降。", font=f["body"], fill=red)
    draw.line((120, 1255, 2280, 1255), fill="#c7dfdd", width=3)
    v2_no3 = condition(e["v2"], "B-no-third", "v2")
    v2_sens = condition(e["v2"], "B-no-sensitivity", "v2")
    c2 = condition(e["v2"], "C", "v2")
    draw.text((120, 1280), f"消融：no-third {v2_no3['unsupported_numeric']}/{v2_no3['out']}、no-sensitivity {v2_sens['unsupported_numeric']}/{v2_sens['out']} 不支援圖輸出數字；C {c2['correct']}/{c2['eligible']}（僅幾何診斷）。", font=f["small"], fill=ink)
    draw.text((120, 1332), f"v3 零重圖族 safety：{v3['correct']}/{v3['eligible']} 覆蓋正確，0/{v3['answered']} 已答錯；{v3['safe_refusal']}/{v3['out']} 不支援圖拒答、0 範圍外數值。", font=f["small"], fill=muted)
    save_300(image, path)


def set_paragraph(paragraph: Any, text: str, style: str | None = None) -> None:
    if style:
        paragraph.style = style
    paragraph.clear()
    paragraph.add_run(text)


def paragraph_after(doc: Document, anchor: Any, text: str = "", style: str = "Normal", bold_prefix: str | None = None) -> Any:
    paragraph = doc.add_paragraph(style=style)
    if bold_prefix and text.startswith(bold_prefix):
        paragraph.add_run(bold_prefix).bold = True
        paragraph.add_run(text[len(bold_prefix):])
    else:
        paragraph.add_run(text)
    anchor._p.addnext(paragraph._p)
    return paragraph


def set_cell_shading(cell: Any, color: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = properties.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        properties.append(shading)
    shading.set(qn("w:fill"), color)


def set_cell_text(cell: Any, text: str, bold: bool = False, color: str | None = None, size: float = 8.5) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.line_spacing = 1.0
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "Microsoft JhengHei"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft JhengHei")
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def table_after(doc: Document, anchor: Any, headers: list[str], rows: list[list[str]], widths: list[float], size: float = 8.0) -> Any:
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for index, header in enumerate(headers):
        set_cell_text(table.rows[0].cells[index], header, True, "FFFFFF", size)
        set_cell_shading(table.rows[0].cells[index], "244A67")
    header_properties = table.rows[0]._tr.get_or_add_trPr()
    repeated = OxmlElement("w:tblHeader")
    repeated.set(qn("w:val"), "true")
    header_properties.append(repeated)
    for row_index, row in enumerate(rows):
        cells = table.add_row().cells
        for cell_index, value in enumerate(row):
            set_cell_text(cells[cell_index], value, size=size)
            if row_index % 2:
                set_cell_shading(cells[cell_index], "F1F5F7")
    for row in table.rows:
        for index, width in enumerate(widths):
            row.cells[index].width = Inches(width)
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    anchor._p.addnext(table._tbl)
    return table


def paragraph_after_table(doc: Document, table: Any, text: str = "", style: str = "Normal") -> Any:
    paragraph = doc.add_paragraph(style=style)
    paragraph.add_run(text)
    table._tbl.addnext(paragraph._p)
    return paragraph


def figure_after(doc: Document, anchor: Any, image: Path, caption: str, alt: str, width: float, page_break: bool = False) -> Any:
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.keep_together = True
    paragraph.paragraph_format.page_break_before = page_break
    shape = paragraph.add_run().add_picture(str(image), width=Inches(width))
    shape._inline.docPr.set("descr", alt)
    shape._inline.docPr.set("title", caption)
    anchor._p.addnext(paragraph._p)
    caption_paragraph = doc.add_paragraph()
    caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption_paragraph.paragraph_format.space_before = Pt(0)
    caption_paragraph.paragraph_format.space_after = Pt(7)
    caption_paragraph.paragraph_format.keep_together = True
    caption_run = caption_paragraph.add_run(caption)
    caption_run.italic = True
    caption_run.font.size = Pt(8.5)
    paragraph._p.addnext(caption_paragraph._p)
    return caption_paragraph


def section_slots(doc: Document) -> tuple[list[Any], list[Any]]:
    headings = [p for p in doc.paragraphs if p.style.name == "Heading 1" and p.text.strip()]
    if len(headings) != 6:
        raise ValueError(f"Expected six official Heading 1 sections; found {len(headings)}")
    slots: list[Any] = []
    paragraphs = doc.paragraphs
    for heading in headings:
        position = next(index for index, paragraph in enumerate(paragraphs) if paragraph._p is heading._p)
        following = paragraphs[position + 1] if position + 1 < len(paragraphs) else None
        # The official template has a blank Heading 1 paragraph after each heading.
        if following is None:
            raise ValueError(f"Missing body slot after section heading: {heading.text}")
        if following.style.name.startswith("Heading") and following.text.strip():
            raise ValueError(f"No writable body slot after section heading: {heading.text}")
        slots.append(following)
    return headings, slots


def build_docx(template: Path, output: Path, figure_paths: dict[str, Path], e: dict[str, dict[str, Any]]) -> int:
    doc = Document(str(template))
    headings, slots = section_slots(doc)
    dev = condition(e["dev"], "B", "dev")
    cg_b, cg_c = condition(e["coregraphics"], "B", "coregraphics"), condition(e["coregraphics"], "C", "coregraphics")
    v1, v2, v3 = (condition(e[key], "B", key) for key in ("v1", "v2", "v3"))
    v1_no3, v1_sens = condition(e["v1"], "B-no-third", "v1"), condition(e["v1"], "B-no-sensitivity", "v1")
    v2_no3, v2_sens, v2_c = condition(e["v2"], "B-no-third", "v2"), condition(e["v2"], "B-no-sensitivity", "v2"), condition(e["v2"], "C", "v2")
    asr, no_prompt, math_prompt = e["asr"], e["asr"]["no_prompt"], e["asr"]["math_prompt"]
    v1_parse, v1_query = v1["parse_latency"], v1["question_latency"]

    abstract = (
        f"本作品聚焦數學座標圖的刻度讀取、函數查值與交點判斷，製作繁中語音助手。系統以 Tesseract 提供刻度候選，OpenCV 擷取圖框與彩線，獨立數值引擎檢查錨點、可見範圍及敏感度；條件不足即拒答，教師核對另行標記並留存修改來源。使用者可鍵盤查詢、編輯逐字稿，朗讀可停止。"
        f"v1 合格題 {v1['correct']}/{v1['eligible']} 正確、{v1['safe_refusal']}/{v1['out']} 不支援圖拒答；v2 合格題 {v2['correct']}/{v2['eligible']} 正確，已答 {v2['answered']} 題皆正確，但 {v2['out']} 張不支援圖有一張誤放行。"
        f"{asr['phrase_count']} 句合成語音配對測試中，數學提示使關鍵錯誤由 {no_prompt['failed_checks']}/{no_prompt['total_checks']} 降至 {math_prompt['failed_checks']}/{math_prompt['total_checks']}，通過句由 {no_prompt['passed_phrases']}/{asr['phrase_count']} 增至 {math_prompt['passed_phrases']}/{asr['phrase_count']}。"
        f"v3 {v3['safe_refusal']}/{v3['out']} 不支援圖皆拒答。雲端模型 A 未執行，尚無真人或符合 P0 的教材驗證，不主張通用效能或學習成效。"
    )
    abstract_count = len(re.sub(r"\s+", "", abstract))
    if not 250 <= abstract_count <= 300:
        raise ValueError(f"Abstract has {abstract_count} non-whitespace characters; required 250–300")
    cover = doc.tables[0]
    cover.cell(0, 0).paragraphs[0].add_run("GraphVoice_AI｜視障學生數理圖表語音助手")
    group_runs = cover.cell(1, 0).paragraphs[0].runs
    if len(group_runs) < 4:
        raise ValueError("Official template group field no longer matches the expected form")
    group_runs[1].text = "高中"
    group_runs[2].text = ""
    cover.cell(3, 0).text = "摘要：(字數約為 250 至 300 字)\n" + abstract
    for paragraph in cover.cell(3, 0).paragraphs:
        paragraph.paragraph_format.space_after = Pt(2)
    # Retain the official category and blank identity cells.
    for cell in (cover.cell(0, 1), cover.cell(1, 1), cover.cell(2, 0), cover.cell(2, 1)):
        pass
    for paragraph in doc.paragraphs:
        if "大會專題類" in paragraph.text and "一般專題類" in paragraph.text:
            set_paragraph(paragraph, "☑大會專題類  □一般專題類  □企業命題類")
            break

    # Reuse the official blank body slots and keep the official six Heading 1s.
    for slot in slots:
        set_paragraph(slot, "", "Normal")
    # Start references on a clean page while keeping the conclusion with the results.
    headings[5].paragraph_format.page_break_before = True
    anchor = slots[0]
    anchor = paragraph_after(doc, anchor, "高中數學圖表常需讀取刻度、比較直線或定位交點。對無法直接讀取圖像的學生，文字描述未必支援自主追問；一般圖像問答也可能在刻度誤判或問題超出圖示範圍時給出精確但無根據的數字。本作品以清晰線性座標圖為範圍，串接圖像證據、刻度檢查、數值計算、拒答與可編輯語音輸入。")
    anchor = paragraph_after(doc, anchor, "作品目的在檢驗一個能說明失敗理由的本機原型：證據充分才運算，不足時拒答並提供人工核對入口。現階段尚無學生、教師或盲人／低視力使用者研究，也沒有符合 P0 的教材圖驗證，因此不主張學習效益或真實教材表現。")

    anchor = slots[1]
    anchor = paragraph_after(doc, anchor, "既有工作已涵蓋圖表無障礙探索、對話問答及資料擷取。Desmos Audio Trace 以語音支援圖形探索；GraphWhisper 研究以大型語言模型對話回答盲人及低視力使用者的圖表問題；WebPlotDigitizer 提供數值軸校準與資料擷取。下表按公開資料說明用途，不把不同任務或研究設計當成直接效能比較。")
    anchor = paragraph_after(doc, anchor, "本作品聚焦清晰雙直線圖的尺度驗證與確定性數值回答。OCR 只提出文字候選，OpenCV 解析幾何，獨立引擎計算；第三刻度、共同可見域與敏感度檢查為自動回答門檻。雲端視覺基線 A 尚未執行，故不宣稱優於既有工具或模型。")
    compare_rows = [
        ["Desmos Audio Trace [2]", "以音訊探索數學圖形與函數。", "官方說明涵蓋鍵盤與音訊探索；定位為圖形探索工具。", "可及性互動參考；本作品聚焦圖像解析後的座標問答。"],
        ["GraphWhisper [4]", "以對話回答盲人及低視力者的圖表問題；研究發表於 CHI EA 2026。", "原研究採自訂使用者研究與基準；樣本及任務不等同本作品。", "研究問題相近；不以未同條件的公開結果宣稱勝負。"],
        ["WebPlotDigitizer [5]", "從圖像或 PDF 擷取資料；支援二維 XY 軸校準及資料擷取。", "文件描述校準控制點及擷取工作流程。", "圖表數據化工具；本作品另提供語音查詢、拒答與教師核對。"],
        ["GraphVoice_AI", "本機解析特定清晰雙直線線性圖，回答可見域內交點及指定 x 查 y。", "OCR／幾何證據、第三錨點、可見範圍、敏感度與教師核對分開記錄。", "以封存合成圖驗證；API A、真人與合格教材測試未完成。"],
    ]
    compare_table = table_after(doc, anchor, ["工具／研究", "主要用途（來源所述）", "互動或驗證方式（來源所述）", "與本作品的關係"], compare_rows, [1.12, 1.72, 2.08, 1.78], 8.0)
    anchor = paragraph_after_table(doc, compare_table)

    anchor = slots[2]
    anchor = paragraph_after(doc, anchor, "系統由 Next.js 前端與 FastAPI 後端組成。本機圖像流程使用 Tesseract 5.5.2 英文資料產生刻度文字候選，OpenCV 處理圖框與彩色線條幾何；獨立數值引擎依校準點計算座標，檢查兩軸至少三個錨點、線條可信範圍與擾動敏感度。符合支援條件才回答指定 x 的 y 或共同可見域內交點；其餘提供拒答理由。教師核對模式與自動解析分開標記，修改留存來源，不計入自動模式結果。")
    anchor = paragraph_after(doc, anchor, "操作支援鍵盤輸入與更正逐字稿；錄音由使用者主動開始，辨識使用 whisper.cpp 1.9.1 multilingual base，本機 macOS Meijia 用於朗讀。配對合成音訊測試顯示數學提示降低關鍵錯誤，但仍有誤字，逐字稿不會自動替使用者改寫，送出前須確認。朗讀需使用者啟動且可停止。OpenAI API 介接尚未實測；沒有以模擬回覆冒充模型結果。")
    anchor = paragraph_after(doc, anchor, "相較直接視覺模型，結構化流程加入可追查幾何與尺度門檻，也縮小可支援範圍。人工核對結果反映已輸入 scene 後的數學計算，不代表自動圖像辨識能力。下列流程圖、實機畫面與圖像證據展示目前完成範圍；語音截圖使用工程合成音訊，不是實際使用者測試。")
    anchor = figure_after(
        doc, anchor, figure_paths["fig1"],
        "圖 1　本機圖表辨識與語音問答流程。OCR 提供候選，幾何證據及刻度檢查通過後才由獨立數值引擎回答；拒答、教師核對與語音確認各自保留狀態。",
        "流程圖：上傳圖像、OCR/OpenCV 感知候選、第三錨點與可見域／敏感度校驗、確定性數值引擎、拒答與教師核對；語音逐字稿可編輯並由使用者確認。",
        6.55,
    )
    anchor = paragraph_after(doc, anchor, "自動回答條件包括兩軸各至少三個錨點、主要刻度容差 0.1、線段共同可見範圍及擾動敏感度檢查；任一條件未過即不輸出數字。")
    anchor = paragraph_after(doc, anchor, "新版已實測共同可見域的高低／斜率比較、單線與座標軸交點查詢；鍵盤沿 x 軸步進，雙音提示預設關閉且可停止。教師可點圖核對並查封存評測面板，均經真實後端 API 與瀏覽器流程驗證。")
    anchor = figure_after(
        doc, anchor, figure_paths["fig2"],
        "圖 2　Chrome 158 實際瀏覽器畫面：工作台、答案證據與可編輯逐字稿。語音由 Meijia 合成音訊經 MediaRecorder 傳至本機 Whisper；更正後查得 x=−1.5、A 線 y 約 −0.94。",
        "實際瀏覽器工作台、回答與可編輯逐字稿截圖；Meijia 合成音訊經 MediaRecorder 和本機 Whisper 的工程測試，不代表真人使用者。",
        6.45,
        True,
    )
    anchor = figure_after(
        doc, anchor, figure_paths["fig3"],
        "圖 3　單一測試圖的證據視圖：原圖、圖框與 OCR 刻度候選、兩條線的色彩遮罩，以及線性擬合與擾動敏感度範圍。此為工程證據呈現，非人工標註或教材驗證。",
        "單一測試圖原圖、圖框／OCR 錨點、雙色遮罩、擬合線與敏感度區間。工程證據，非人工標註或教材測試。",
        6.35,
        True,
    )

    anchor = slots[3]
    anchor = paragraph_after(
        doc, anchor,
        f"開發集結果。程式生成 {dev['images']} 張圖中，{dev['eligible']} 張合格圖對應 {dev['eligible']} 個可答問題，{dev['correct']} 題正確；{dev['out']} 張不支援圖皆安全拒答，軸檢查 {dev['axis_correct']}/{dev['axis_ready']} 通過。另以不同 CoreGraphics 制圖程式製作 {cg_b['images']} 張開發 fixture、{cg_b['questions']} 題；B 回答 {cg_b['answered']} 題且全數正確，另 {cg_b['eligible']-cg_b['answered']} 題交核對，軸檢查 {cg_b['axis_correct']}/{cg_b['axis_ready']} 通過；C 精確渲染診斷 {cg_c['correct']}/{cg_c['eligible']} 正確。兩組是工程開發資料，不是封存集或教材樣本。",
    )
    anchor = paragraph_after(
        doc, anchor,
        f"封存集 {EVIDENCE_IDS['v1']} 共 {v1['images']} 張程式生成 PNG，{v1['eligible']} 個合格可答問題及 {v1['out']} 張不支援圖。自動管線 B 的合格問題 {v1['correct']}/{v1['eligible']} 正確，其中 {v1['results_by_status'].get('answered', 0)} 題輸出數值、{v1['results_by_status'].get('no_visible_intersection', 0)} 題正確判定共同可見域內沒有交點；軸檢查 {v1['axis_correct']}/{v1['axis_ready']} 通過。不支援圖 {v1['safe_refusal']}/{v1['out']} 拒答且未輸出數值。結果只描述此封存集合。",
    )
    anchor = paragraph_after(
        doc, anchor,
        f"消融結果：v1 移除第三錨點檢查後，{v1_no3['out']} 張不支援圖中有 {v1_no3['unsupported_numeric']} 張輸出不應提供的數值；移除敏感度門檻後有 {v1_sens['unsupported_numeric']} 張輸出不應提供的數值。兩個消融條件的合格問題仍各 {v1_no3['correct']}/{v1_no3['eligible']} 正確。圖 4 為個案示例，錯誤數值不是有效答案。C 組是精確渲染器幾何診斷，不是影像辨識競品或人工標註。",
    )
    anchor = paragraph_after(doc, anchor, "CEMC Waterloo 一張授權圖（414×406 px）缺完整矩形圖框，本機解析拒答且未輸出數值；未納入評分或送交模型，不屬符合 P0 的教材驗證。")
    anchor.paragraph_format.keep_together = True
    anchor = paragraph_after(
        doc, anchor,
        f"工程驗證：holdout v1 在本機四個 worker 的解析延遲中位數為 {v1_parse['median_ms']:.0f} ms、p90 為 {v1_parse['p90_ms']:.0f} ms（N={v1_parse['n']}）；數值查詢中位數 {v1_query['median_ms']:.3f} ms、p90 {v1_query['p90_ms']:.3f} ms（N={v1_query['n']}）。後端 22 項 pytest、Ruff、mypy、pip check 通過；前端 build、lint、typecheck 通過，Vitest 2/2、Playwright Chrome 158 E2E 5/5 通過，API types 重生無差異。瀏覽器工程檢查涵蓋新 PNG、鍵盤、拒答／恢復、播放／停止、延遲回覆丟棄及離線恢復；未做實體螢幕閱讀器或真人評估。",
    )
    anchor = paragraph_after(
        doc, anchor,
        f"版本與限制：v1 manifest SHA-256 {e['v1']['_manifest_sha256']}；設定 SHA-256 {e['v1']['_manifest']['config_sha256']}；每軸主要刻度容差 0.1。v2 覆蓋下降，多圖框誤放行一個不支援輸入；錯誤定位為外層圖框被內層矩形遮蔽，已修正。v3 safety 使用零重疊圖族，有 {v3['safe_refusal']}/{v3['out']} 張不支援圖安全拒答、0 範圍外數值；不同資料家族不能證明修正的因果效果。v2 保留為限制分析；一次五圖 Codex CLI 探索試驗非控制式基線，雲端 API A 未執行。",
    )
    result_rows = [
        ["開發集 1", f"{dev['images']} 圖；{dev['eligible']} 合格題；{dev['out']} 不支援圖", f"{dev['correct']}/{dev['eligible']} 正確；{dev['safe_refusal']}/{dev['out']} 拒答；軸 {dev['axis_correct']}/{dev['axis_ready']} 通過", "程式生成開發資料。"],
        ["CoreGraphics 開發集", f"{cg_b['images']} 圖／{cg_b['questions']} 題（B）", f"覆蓋 {cg_b['answered']}/{cg_b['eligible']}，已答全對，軸 {cg_b['axis_correct']}/{cg_b['axis_ready']} 通過。", "開發 fixture，非教材。"],
        ["精確渲染 C", f"CoreGraphics {cg_c['eligible']} 題", f"{cg_c['correct']}/{cg_c['eligible']} 正確。", "幾何診斷參照。"],
        ["holdout v1", f"{v1['images']} 圖；{v1['eligible']} 合格題；{v1['out']} 不支援圖", f"{v1['correct']}/{v1['eligible']} 正確；不支援 {v1['safe_refusal']}/{v1['out']} 拒答；軸 {v1['axis_correct']}/{v1['axis_ready']} 通過。", "僅描述此程式生成封存集。"],
        ["v1 消融", f"{v1_no3['out']} 張不支援圖／每條件", f"移除第三錨點 {v1_no3['unsupported_numeric']}/{v1_no3['out']} 輸出無根據數值；移除敏感度 {v1_sens['unsupported_numeric']}/{v1_sens['out']}。", "不能外推錯誤率。"],
        ["ASR v3", f"{asr['phrase_count']} 句；每條件 {no_prompt['total_checks']} 項檢查", f"錯誤 {no_prompt['failed_checks']}/{no_prompt['total_checks']}→{math_prompt['failed_checks']}/{math_prompt['total_checks']}；通過句 {no_prompt['passed_phrases']}/{asr['phrase_count']}→{math_prompt['passed_phrases']}/{asr['phrase_count']}。", "單一合成聲音；非 WER 或真人研究。"],
        ["v1 單機延遲", f"解析 N={v1_parse['n']}；查詢 N={v1_query['n']}", f"解析中位數 {v1_parse['median_ms']:.0f} ms／p90 {v1_parse['p90_ms']:.0f} ms；查詢 {v1_query['median_ms']:.3f}／{v1_query['p90_ms']:.3f} ms。", "本機量測，不是服務承諾。"],
        ["holdout v2", f"{v2['images']} 圖／{v2['questions']} 題；{v2['eligible']} 合格題", f"{v2['correct']}/{v2['eligible']} 覆蓋正確；{v2['wrong']}/{v2['answered']} 已答錯；{v2['safe_refusal']}/{v2['out']} 拒答、{v2['unsupported_numeric']} 張誤放行。", "低覆蓋，保留為失敗分析。"],
        ["v2 消融／C", "同 v2 圖族", f"no-third {v2_no3['correct']}/{v2_no3['eligible']} 正確、{v2_no3['wrong']}/{v2_no3['answered']} 已答錯、{v2_no3['unsupported_numeric']}/{v2_no3['out']} 誤放行；no-sensitivity {v2_sens['unsupported_numeric']}/{v2_sens['out']}；C {v2_c['correct']}/{v2_c['eligible']}。", "C 僅幾何診斷。"],
        ["v3 safety", f"{v3['images']} 圖／{v3['questions']} 題；{v3['eligible']} 合格題", f"{v3['correct']}/{v3['eligible']} 覆蓋正確；{v3['wrong']}/{v3['answered']} 已答錯；不支援 {v3['safe_refusal']}/{v3['out']} 拒答、0 範圍外數值。", "與 v2 零重疊；不可作因果比較。"],
        ["雲端視覺 API A", "未執行", "NOT_RUN。", "無模型輸出結果。"],
    ]
    result_table = table_after(doc, anchor, ["證據／分母", "樣本", "結果", "解讀範圍"], result_rows, [1.25, 1.35, 3.1, 1.0], 7.3)
    anchor = paragraph_after_table(doc, result_table)
    anchor = figure_after(
        doc, anchor, figure_paths["fig4"],
        "圖 4　holdout v1 消融案例：031 刻度標籤誤讀、038 斷裂座標軸、032 近平行線。完整流程均轉核對或不確定；移除相應門檻後出現圖示中的無根據數值。",
        "三個 holdout v1 案例：錯誤刻度、斷裂座標軸、近平行線；對照完整流程拒答與消融輸出的不應提供數值。",
        6.35,
        True,
    )
    anchor = figure_after(
        doc, anchor, figure_paths["fig5"],
        "圖 5　v1/v2 封存、ASR v3、v2 消融及獨立 v3 safety 結果。各分母分開呈現；v3 與 v2 圖族不同，不能據此判定修正帶來的因果效果。",
        "量化圖表：v1、v2 holdout，ASR v3 合成音訊配對測試，v2 消融和獨立 v3 safety 集。",
        6.35,
        True,
    )

    anchor = slots[4]
    anchor = paragraph_after(
        doc, anchor,
        f"在目前程式生成資料內，v1 封存合格問題全數正確；v2 覆蓋為 {v2['correct']}/{v2['eligible']}，且一張多圖框不支援圖仍誤輸出數字。缺陷已定位並修正；v3 零重圖族 safety 測試有 {v3['safe_refusal']}/{v3['out']} 拒答、零範圍外數值，但不可把兩版資料差異當成修正因果。消融亦顯示防護不可省略；ASR 提示改善合成句測試但仍須確認。這些結果不足以證明教材或學習效益。",
    )
    anchor = paragraph_after(doc, anchor, "下一步是在獨立圖族持續回歸多圖框修正，並依授權取得、審核符合 P0 的教材，邀請實際學生、教師及盲人／低視力使用者參與可及性研究。實體螢幕閱讀器、真人語音及正式雲端模型基線尚未完成。正式參賽前應請學校指導老師確認 AI 協助與學生實際貢獻規則，再依事實揭露；不得補造受試者、學習成效、身份或簽名。")
    anchor = paragraph_after(doc, anchor, "目前原型只支援特定清晰、雙色、連續非垂直直線與線性數值軸；曲線、照片、缺刻度、圖面歧義、超出共同可見範圍的交點或語音錯誤均可能拒答或失敗。它不能替代教師判斷。")

    anchor = slots[5]
    references = [
        "1. 國立臺南大學數位學習科技學系。2026 全國 AI 專題創意競賽官方網站與 FAQ。https://phpweb4.nutn.edu.tw/ilt/wordpress/?page_id=4308",
        "2. Desmos. Audio Trace. https://help.desmos.com/hc/en-us/articles/37064105800333-Audio-Trace",
        "3. Kim, J. et al. (2023). Exploring Chart Question Answering for Blind and Low Vision Users. CHI 2023. https://doi.org/10.1145/3544548.3581532",
        "4. Das, A. K. et al. (2026). Making Charts Speak: LLM-Based Conversational Chart Question Answering for Blind and Low-Vision Users. CHI Extended Abstracts 2026. https://doi.org/10.1145/3772363.3799030",
        "5. WebPlotDigitizer. Digitize Charts. https://automeris.io/docs/digitize/",
        "6. Masry, A. et al. (2022). ChartQA: A Benchmark for Question Answering about Charts with Visual and Logical Reasoning. Findings of ACL 2022. https://aclanthology.org/2022.findings-acl.177/",
        "7. OpenCV. Changing Colorspaces; Hough Line Transform. https://docs.opencv.org/4.11.0/df/d9d/tutorial_py_colorspaces.html ; https://docs.opencv.org/4.x/d9/db0/tutorial_hough_lines.html",
        "8. Tesseract OCR. Tesseract and tessdata project documentation. https://github.com/tesseract-ocr/tesseract ; https://github.com/tesseract-ocr/tessdata",
        "9. whisper.cpp. Project documentation. https://github.com/ggml-org/whisper.cpp",
        "10. CEMC. Waterloo Lesson 1 線性圖（XT1a.PNG），CC BY-NC-SA 4.0。https://courseware.cemc.uwaterloo.ca/42/assignments/1133/4 ; https://creativecommons.org/licenses/by-nc-sa/4.0/",
        "11. W3C WAI. Complex Images; Keyboard; Status Messages; Audio Control. https://www.w3.org/WAI/tutorials/images/complex/ ; https://www.w3.org/WAI/WCAG22/Understanding/keyboard ; https://www.w3.org/WAI/WCAG21/Understanding/status-messages ; https://www.w3.org/WAI/WCAG22/Understanding/audio-control.html",
    ]
    set_paragraph(anchor, references[0], "Normal")
    for reference in references[1:]:
        anchor = paragraph_after(doc, anchor, reference)
    disclosure = paragraph_after(doc, anchor, "工具與貢獻揭露：原型前後端、測試程式、合成測試圖與真值、評估流程及本文件由 OpenAI Codex 協助實作與整理；圖表數值及語音結果來自列明的本機程式測試。沒有學生、教師或盲人／低視力受試者貢獻可供揭露；參賽團隊與指導者身份及實際貢獻待由真實團隊確認後填寫。OpenAI 雲端 API 未執行。", bold_prefix="工具與貢獻揭露：")
    for run in disclosure.runs:
        run.font.size = Pt(9)

    settings = doc.settings.element
    update_fields = settings.find(qn("w:updateFields"))
    if update_fields is None:
        update_fields = OxmlElement("w:updateFields")
        settings.append(update_fields)
    update_fields.set(qn("w:val"), "true")
    doc.save(str(output))
    patch_docx_field_cache(output)
    return abstract_count


def patch_docx_field_cache(output: Path) -> None:
    # Cache the verified contents-page targets while preserving TOC controls and bookmarks.
    word_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns = {"w": word_ns}
    with zipfile.ZipFile(output, "r") as source:
        parts = {name: source.read(name) for name in source.namelist()}
    document_root = etree.fromstring(parts["word/document.xml"])
    verified_pages = iter(["3", "3", "3", "6", "9", "10"])
    for paragraph in document_root.xpath("//w:sdt//w:p", namespaces=ns):
        nodes = list(paragraph.iter())
        for index, node in enumerate(nodes):
            if node.tag != f"{{{word_ns}}}instrText" or "PAGEREF" not in (node.text or ""):
                continue
            separator = next((position for position in range(index + 1, len(nodes)) if nodes[position].tag == f"{{{word_ns}}}fldChar" and nodes[position].get(f"{{{word_ns}}}fldCharType") == "separate"), None)
            if separator is None:
                continue
            result = next((nodes[position] for position in range(separator + 1, len(nodes)) if nodes[position].tag == f"{{{word_ns}}}t"), None)
            if result is not None:
                result.text = next(verified_pages)
    parts["word/document.xml"] = etree.tostring(document_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # Widen the official footer's centered floating PAGE field so page 10 fits on one line.
    footer_root = etree.fromstring(parts["word/footer1.xml"])
    footer_ns = {
        "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
        "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "v": "urn:schemas-microsoft-com:vml",
    }
    for extent in footer_root.xpath("//wp:anchor/wp:extent", namespaces=footer_ns):
        extent.set("cx", str(18 * 12700))
    for extent in footer_root.xpath("//wps:wsp/wps:spPr/a:xfrm/a:ext", namespaces=footer_ns):
        extent.set("cx", str(18 * 12700))
    for shape in footer_root.xpath("//v:shape", namespaces=footer_ns):
        style = shape.get("style", "")
        style = style.replace("margin-left:292.15pt", "margin-left:289.15pt").replace("width:12.05pt", "width:18pt")
        shape.set("style", style)
    parts["word/footer1.xml"] = etree.tostring(footer_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".docx", delete=False) as handle:
        temporary = Path(handle.name)
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as destination:
        for name, data in parts.items():
            destination.writestr(name, data)
    temporary.replace(output)


def generate_figures(assets: Path, cases: Path, evidence: dict[str, dict[str, Any]], figure_dir: Path, font_path: Path) -> dict[str, Path]:
    figure_dir.mkdir(parents=True, exist_ok=True)
    paths = {f"fig{index}": figure_dir / f"fig{index}.png" for index in range(1, 6)}
    figure1(paths["fig1"], font_path)
    figure2(assets, paths["fig2"], font_path)
    build_scene_figure(paths["fig3"])
    figure4(cases, paths["fig4"], font_path)
    figure5(evidence, paths["fig5"], font_path)
    return paths


def main() -> None:
    args = cli()
    template = require_file(args.template, "official template")
    assets = require_dir(args.assets, "screenshot assets")
    evidence_root = require_dir(args.evidence, "public evidence")
    cases = require_dir(args.cases, "holdout case images")
    for filename in SCREENSHOT_FILES:
        require_file(assets / filename, "browser screenshot")
    for filename in CASE_FILES:
        require_file(cases / filename, "holdout case image")
    evidence = collect_evidence(evidence_root)
    validate_expected_evidence(evidence)
    font_path = choose_font(args.font)
    output = args.output.expanduser().resolve()
    figure_dir = args.figure_dir.expanduser().resolve() if args.figure_dir else output.parent / f"{output.stem}_figures"
    if args.check_only:
        print(f"Inputs valid. Font: {font_path}; evidence groups: {len(evidence)}; abstract target: 250–300 non-whitespace characters.")
        return
    if output.exists() and not args.overwrite:
        raise FileExistsError(f"Output exists; pass --overwrite to replace it: {output}")
    if figure_dir.exists() and any(figure_dir.iterdir()) and not args.overwrite:
        raise FileExistsError(f"Figure directory is non-empty; pass --overwrite to replace its generated figures: {figure_dir}")
    output.parent.mkdir(parents=True, exist_ok=True)
    figures = generate_figures(assets, cases, evidence, figure_dir, font_path)
    abstract_count = build_docx(template, output, figures, evidence)
    print(f"DOCX: {output}")
    print(f"Figures: {figure_dir}")
    print(f"Abstract non-whitespace characters: {abstract_count}")
    print("Embedded figures: 5; official Heading 1 sections: 6")


if __name__ == "__main__":
    main()

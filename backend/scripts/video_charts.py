"""Render the two summary charts in docs/delivery/video-kit/ with the web palette.

Numbers are copied from docs/research-evaluation.md (archived evidence); this script only draws them.
Font: macOS Arial Unicode. Usage: .venv/bin/python -m scripts.video_charts
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

OUT = Path(__file__).resolve().parents[2] / "docs" / "delivery" / "video-kit"
FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
INK, NEUTRAL, TEXT, MUTED = "#2443B8", "#B7BDCB", "#141A2E", "#5B6378"


def _setup() -> None:
    font_manager.fontManager.addfont(FONT)
    plt.rcParams.update(
        {
            "font.family": font_manager.FontProperties(fname=FONT).get_name(),
            "text.color": TEXT,
            "axes.labelcolor": TEXT,
            "axes.edgecolor": MUTED,
            "xtick.color": TEXT,
            "ytick.color": MUTED,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )


def vlm_vs_graphvoice() -> None:
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.8, 6.4), dpi=150)
    labels = ["直接問 VLM", "GraphVoice"]
    left.bar(labels, [120, 80], color=[NEUTRAL, INK], width=0.6)
    left.set_ylim(0, 130)
    left.set_title("可答題答對數（共 120 題）", fontsize=16, pad=12)
    for x, v in enumerate([120, 80]):
        left.text(x, v + 3, f"{v}/120", ha="center", fontsize=14)
    right.bar(labels, [4, 0], color=[NEUTRAL, INK], width=0.6)
    right.set_ylim(0, 12.5)
    right.set_title("不該作答的圖仍給出數字（共 12 張）", fontsize=16, pad=12)
    for x, v in enumerate([4, 0]):
        right.text(x, v + 0.3, f"{v}/12", ha="center", fontsize=14)
    fig.suptitle("同一批 52 張 v3 程式繪製封存圖：VLM 比較會答，但不知道何時不該答", fontsize=17)
    fig.text(
        0.5,
        0.01,
        "直接 VLM：gpt-6.2-sol（Codex CLI，2026-11-30）；GraphVoice：本機 OCR + 校驗 + 確定性計算。兩者可答題錯答皆為 0。",
        ha="center",
        fontsize=11,
        color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(OUT / "chart-vlm-vs-graphvoice.png", facecolor="white")


def holdouts() -> None:
    names = ["v1", "v3 回歸", "v4", "v5（十字軸）"]
    correct, total = [90, 92, 70, 68], [90, 120, 120, 120]
    rates = [c / t * 100 for c, t in zip(correct, total, strict=True)]
    fig, ax = plt.subplots(figsize=(12.8, 6.4), dpi=150)
    ax.bar(names, rates, color=INK, width=0.6)
    ax.set_ylim(0, 115)
    ax.set_ylabel("可答題答對率（%）", fontsize=13)
    for x, (r, c, t) in enumerate(zip(rates, correct, total, strict=True)):
        ax.text(x, r + 2, f"{c}/{t}\n錯答 0", ha="center", fontsize=13)
    ax.set_title("四批獨立封存：答得出來的全對，答不出來就轉教師核對", fontsize=17, pad=14)
    ax.tick_params(axis="x", labelsize=13)
    fig.tight_layout()
    fig.savefig(OUT / "chart-holdouts.png", facecolor="white")


if __name__ == "__main__":
    _setup()
    vlm_vs_graphvoice()
    holdouts()
    print("charts written to", OUT)

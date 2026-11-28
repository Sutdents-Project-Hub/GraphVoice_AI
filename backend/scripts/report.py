"""Produce a compact Markdown report and SVG from an existing research run."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def report(run: Path) -> None:
    data = json.loads((run / "summary.json").read_text())
    rows = [
        "# " + data["run_id"],
        "",
        f"Split `{data['split']}`。",
        "",
        "| 條件 | 影像 | 答對／可答 | 已回答／可答 | 錯答／已回答 | 正確拒答／範圍外 | 範圍外數字 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    completed = {}
    for label, stats in data["conditions"].items():
        if stats["status"] != "completed":
            rows.append(f"| {label} | NOT_RUN | — | — | — | — | — |")
            continue
        completed[label] = stats
        rows.append(
            f"| {label} | {stats['images']} | {stats['correct']}/{stats['eligible']} | "
            f"{stats['answered']}/{stats['eligible']} | {stats['wrong']}/{stats['answered']} | "
            f"{stats['safe_refusal']}/{stats['out']} | {stats['unsupported_numeric']} |"
        )
    rows += ["", "C 使用繪圖真值場景，只做診斷。逐題判分、條件差異與實測耗時見同目錄。", ""]
    cloud = data.get("cloud_plan", {})
    if cloud.get("requests"):
        rows.append(
            f"雲端配對規劃型號 `{cloud['model']}`。含重試的試算 "
            f"USD {cloud['estimated_usd_with_retries']:.3f}，實際計費依提供者帳務紀錄。"
        )
        rows.append("")
    (run / "report.md").write_text("\n".join(rows))
    figure, ax = plt.subplots(figsize=(7.4, 3.9), layout="constrained")
    x = np.arange(len(completed))
    for offset, name, label, color in [
        (-0.22, "success", "Correct / eligible", "#244b75"),
        (0.0, "coverage", "Answered / eligible", "#13775f"),
        (0.22, "answered_error", "Wrong / answered", "#b4523d"),
    ]:
        ax.bar(
            x + offset, [row[name] or 0 for row in completed.values()], width=0.21, label=label, color=color
        )
    ax.set(
        xticks=x,
        xticklabels=list(completed),
        ylim=(0, 1.08),
        ylabel="Fraction",
        title="GraphVoice_AI • frozen chart evaluation",
    )
    ax.legend(loc="lower left", fontsize=8)
    ax.grid(axis="y", alpha=0.17)
    figure.savefig(run / "metrics.svg", metadata={"Date": None})
    plt.close(figure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--runs", type=Path, default=Path("research/runs"))
    args = parser.parse_args()
    report(args.runs / args.run_id)

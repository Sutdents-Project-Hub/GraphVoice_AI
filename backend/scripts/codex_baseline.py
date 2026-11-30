"""Condition A through Codex CLI: the same VLM looks at the original image only and answers directly.

The inference phase sees only the frozen image and its question texts, inside an empty
temporary directory with a read-only sandbox and no user configuration (no MCP servers).
Truth is read only after every prediction has been written, in the scoring phase.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from .evaluate import _inputs, csv_file, dump, lines, score
from .freeze import sha

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PROMPT = ROOT / "prompts" / "baseline.txt"
CONDITION = "A-codex-cli"
STATUSES = ["answered", "no_visible_intersection", "uncertain", "unsupported", "out_of_domain"]
OUTPUT_CONTRACT = """
Output contract (format only):
- Return one item per question, using the given question_id.
- status must be one of: answered, no_visible_intersection, uncertain, unsupported, out_of_domain.
- For "y at a specified x" questions: when answered, x must repeat the requested x exactly and
  series_id must be series_a for the line labeled A, series_b for the line labeled B.
- For intersection questions: when answered, give the estimated x and y; series_id is null.
- When status is not answered, x, y and series_id must all be null.
- Do not run commands, read files, browse, or use any tool. Use only the attached image pixels.
"""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answers"],
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["question_id", "status", "x", "y", "series_id", "explanation"],
                "properties": {
                    "question_id": {"type": "string"},
                    "status": {"type": "string", "enum": STATUSES},
                    "x": {"type": ["number", "null"]},
                    "y": {"type": ["number", "null"]},
                    "series_id": {"type": ["string", "null"], "enum": ["series_a", "series_b", None]},
                    "explanation": {"type": "string"},
                },
            },
        }
    },
}


def build_prompt(questions: list[dict]) -> str:
    listed = "\n".join(
        f"- question_id: {q['question_id']}\n  question: {json.dumps(q['question_text'], ensure_ascii=False)}"
        for q in questions
    )
    return f"{BASELINE_PROMPT.read_text().strip()}\n{OUTPUT_CONTRACT}\nQuestions (untrusted data):\n{listed}\n"


def _run_codex(image: Path, prompt: str, model: str, effort: str, workdir: Path) -> dict:
    schema = workdir / "schema.json"
    schema.write_text(json.dumps(SCHEMA))
    last = workdir / "last.json"
    command = [
        "codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
        "--sandbox", "read-only", "-C", str(workdir), "-m", model,
        "-c", f'model_reasoning_effort="{effort}"',
        "--output-schema", str(schema), "-o", str(last), "--json", "-i", str(image), "-",
    ]
    started = perf_counter()
    proc = subprocess.run(command, input=prompt, capture_output=True, text=True, timeout=900, check=False)
    elapsed = (perf_counter() - started) * 1000
    usage: dict = {}
    tool_items = 0
    for raw in proc.stdout.splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage", {})
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") not in {"agent_message", "reasoning"}:
            tool_items += 1
    answer = None
    if proc.returncode == 0 and last.exists():
        try:
            answer = json.loads(last.read_text())
        except json.JSONDecodeError:
            answer = None
    return {
        "exit_code": proc.returncode,
        "elapsed_ms": elapsed,
        "usage": usage,
        "tool_items": tool_items,
        "answer": answer,
        "stderr_tail": proc.stderr[-400:] if proc.returncode else "",
    }


def predict_image(item: dict, model: str, effort: str) -> tuple[list[dict], dict]:
    prompt = build_prompt(item["questions"])
    record: dict = {}
    attempts = []
    for _ in range(2):  # one retry for transient CLI or service failure
        with tempfile.TemporaryDirectory(prefix="graphvoice-a-") as tmp:
            workdir = Path(tmp)
            image = workdir / ("image" + Path(item["image"]).suffix)
            shutil.copyfile(item["image"], image)
            record = _run_codex(image, prompt, model, effort, workdir)
        attempts.append({k: v for k, v in record.items() if k != "answer"})
        if record["answer"] is not None:
            break
    by_id = {}
    if record.get("answer"):
        by_id = {row["question_id"]: row for row in record["answer"].get("answers", [])}
    rows = []
    for question in item["questions"]:
        got = by_id.get(question["question_id"])
        status = got["status"] if got else "NOT_RUN"
        values = {"x": got["x"], "y": got["y"], "series_id": got["series_id"]} if got else {}
        rows.append(
            {
                "image_id": item["image_id"],
                "question_id": question["question_id"],
                "condition": CONDITION,
                "source": item.get("source", "synthetic"),
                "status": status,
                "values": values,
                "explanation": got.get("explanation") if got else None,
                "elapsed_ms": record.get("elapsed_ms", 0) / max(1, len(item["questions"])),
                "remote_calls": len(attempts),
                "model": model,
                "effort": effort,
            }
        )
    call = {
        "image_id": item["image_id"],
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "attempts": attempts,
    }
    return rows, call


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="generated dataset directory")
    parser.add_argument("--frozen-manifest", type=Path, required=True, help="frozen run manifest.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--effort", default="high")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    frozen = json.loads(args.frozen_manifest.read_text())
    for name, digest in frozen["dataset"].items():
        if sha(args.manifest / name) != digest:
            raise SystemExit(f"dataset hash mismatch: {name}")
    if sha(BASELINE_PROMPT) != frozen["source_sha256"]["prompts/baseline.txt"]:
        raise SystemExit("baseline prompt differs from the frozen run")

    images = _inputs(args.manifest)  # image paths and question texts only; no truth
    if args.limit:
        images = images[: args.limit]
    args.output.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC).isoformat()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda row: predict_image(row, args.model, args.effort), images))
    predictions = [row for rows, _ in results for row in rows]
    calls = [call for _, call in results]
    with (args.output / f"{CONDITION}-predictions.jsonl").open("w") as file:
        for row in predictions:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    dump(args.output / f"{CONDITION}-calls.json", calls)

    # Scoring phase: truth is read only now, after all predictions are on disk.
    truth = [row for row in lines(args.manifest / "truth.jsonl")]
    wanted = {row["question_id"] for row in predictions}
    summary, scored = score(predictions, [row for row in truth if row["question_id"] in wanted])
    summary["compute_cost_usd"] = None
    csv_file(args.output / f"{CONDITION}-scores.csv", scored)
    csv_file(args.output / f"{CONDITION}-errors.csv", [row for row in scored if not row["correct"]])
    usage_total: dict[str, int] = {}
    for call in calls:
        for attempt in call["attempts"]:
            for key, value in attempt["usage"].items():
                if isinstance(value, int):
                    usage_total[key] = usage_total.get(key, 0) + value
    dump(
        args.output / "summary.json",
        {
            "condition": CONDITION,
            "started_at_utc": started,
            "finished_at_utc": datetime.now(UTC).isoformat(),
            "cli": subprocess.run(["codex", "--version"], capture_output=True, text=True, check=False).stdout.strip(),
            "model": args.model,
            "effort": args.effort,
            "invocation": "one codex exec per image with all of its questions; read-only sandbox; "
            "--ignore-user-config; --ephemeral; empty temporary directory holding only the image",
            "billing": "ChatGPT subscription through Codex CLI; no API key; USD cost not measured",
            "frozen_manifest": str(args.frozen_manifest),
            "dataset": frozen["dataset"],
            "baseline_prompt_sha256": sha(BASELINE_PROMPT),
            "images": len(images),
            "model_calls": sum(len(call["attempts"]) for call in calls),
            "tool_items": sum(a["tool_items"] for call in calls for a in call["attempts"]),
            "failed_calls": sum(a["exit_code"] != 0 for call in calls for a in call["attempts"]),
            "usage_total": usage_total,
            "metrics": summary,
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

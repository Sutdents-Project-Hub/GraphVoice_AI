"""Does "the model proposes, the program checks" beat either side alone?

  python research/redraw/run.py make  --seed 1 --name dev     # 24 synthetic graphs, truth kept apart
  python research/redraw/run.py read  --name dev              # nominations by the local Codex CLI (subscription login)
  python research/redraw/run.py score --name dev              # parse / model only / model + verify
  python research/redraw/run.py faults --name dev             # inject known errors into correct readings

Only image pixels are sent to the model. `--name books` uses the licensed textbook images fetched by research/books-*.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PIL import Image

from app.math_engine import QualityError
from app.providers import _strict_schema
from app.redraw import Reading, verify
from app.tactile import lesson_from_scene
from app.vision import normalize, parse

DATA = ROOT / "research" / "generated" / "redraw"
TRUTH = ROOT / "research" / "truth" / "redraw"
BOOKS = ("external", "final", "independent", "transfer")
REFUSE = ("two_ticks", "same_colour", "near_parallel", "outside", "third_line", "curve", "misprint", "log")
COLOURS = [("#1f5fbf", "#d9531e"), ("#c2185b", "#1b7f3b"), ("#1769aa", "#c62828"), ("#7b1fa2", "#ef6c00"),
           ("#00838f", "#d81b60"), ("#2e7d32", "#5e35b1")]


def make(name: str, seed: int) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder, truth = DATA / name, TRUTH / name
    for path in (folder, truth):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True)
    rng = np.random.default_rng(seed)
    for index, kind in enumerate(["good"] * 16 + list(REFUSE)):
        while True:
            x0, y0 = (int(v) for v in rng.integers(-8, 3, 2))
            tick = float(rng.choice([1, 2, 5, 0.5]))
            nx, ny = (int(v) for v in rng.integers(6, 11, 2))
            xs, ys = (x0 * tick, (x0 + nx) * tick), (y0 * tick, (y0 + ny) * tick)
            gx, gy = rng.uniform(xs[0] + 0.25 * nx * tick, xs[1] - 0.25 * nx * tick), rng.uniform(ys[0] + 0.25 * ny * tick, ys[1] - 0.25 * ny * tick)
            m1, m2 = rng.uniform(-1.6, 1.6, 2) * ny / nx
            if kind == "near_parallel":
                m2 = m1 + 0.02
            if kind == "outside":
                gx = xs[1] + 0.6 * nx * tick
                gy = rng.uniform(*ys)
            if kind in {"near_parallel", "outside"} or abs(m1 - m2) > 0.6 * ny / nx:
                break
        serif, cross, grid = rng.choice(["DejaVu Sans", "DejaVu Serif", "STIXGeneral"]), rng.random() < 0.5, rng.random() < 0.6
        size, width = float(rng.uniform(10, 15)), float(rng.uniform(1.4, 3.6))
        dpi = int(rng.integers(90, 170))
        colours = COLOURS[int(rng.integers(len(COLOURS)))]
        if kind == "same_colour":
            colours = (colours[0], colours[0])
        plt.rcParams["font.family"] = str(serif)
        fig, ax = plt.subplots(figsize=(6.4, float(rng.uniform(4.6, 6.4))), dpi=dpi)
        ax.set_xlim(*xs)
        ax.set_ylim(*ys)
        xt, yt = (np.arange(a, b + tick / 2, tick) for a, b in (xs, ys))
        if kind == "two_ticks":
            xt = xt[[1, -2]]
        ax.set_xticks(xt, [f"{v:g}".replace("-", "−") for v in xt], fontsize=size)
        ax.set_yticks(yt, [f"{v:g}".replace("-", "−") for v in yt], fontsize=size)
        if kind == "misprint":
            words = [f"{v:g}" for v in xt]
            words[len(words) // 2] = f"{xt[len(words) // 2] + tick:g}"
            ax.set_xticklabels(words, fontsize=size)
        if kind == "log":
            ax.set_yscale("log")
            ax.set_ylim(1, 1000)
            ax.set_yticks([1, 10, 100, 1000], ["1", "10", "100", "1000"])
        if grid:
            ax.grid(True, color=str(rng.choice(["#d5d9de", "#b9bec5"])), linewidth=0.8)
        if cross and xs[0] < 0 < xs[1] and ys[0] < 0 < ys[1] and kind != "log":
            ax.spines[["left", "bottom"]].set_position("zero")
            ax.spines[["right", "top"]].set_visible(False)
        x = np.linspace(xs[0], xs[1], 400)
        b1, b2 = gy - m1 * gx, gy - m2 * gx
        rows = [m1 * x + b1, m2 * x + b2]
        if kind == "log":
            rows = [10 ** np.interp(x, xs, p) for p in ((0.3, 2.6), (2.5, 0.5))]
        if kind == "curve":
            rows[1] = gy + 0.9 * ny / nx**2 / tick * (x - gx) ** 2 * 2 - 0.15 * ny * tick
        for i, y in enumerate(rows):
            ax.plot(x, y, color=colours[i], linewidth=width, linestyle="--" if i and rng.random() < 0.3 else "-")
        if kind == "third_line":
            ax.plot(x, (gy + ny * tick * 0.2) - 0.2 * m1 * (x - gx), color="#6d4c41", linewidth=width)
        if rng.random() < 0.35 and kind == "good":
            ax.plot([gx], [gy], "o", color="black", markersize=6)
        if rng.random() < 0.4:
            ax.text(xs[0] + 0.08 * (xs[1] - xs[0]), ys[1] - 0.08 * (ys[1] - ys[0]), "line 1", color=colours[0], fontsize=size)
        fig.canvas.draw()
        high = fig.canvas.get_width_height()
        w, h = high

        def norm(point: np.ndarray, w: int = w, h: int = h) -> dict:
            return {"x": float(np.clip(point[0] / w * 1000, 0, 1000)), "y": float(np.clip((1 - point[1] / h) * 1000, 0, 1000))}

        def centre(label) -> dict:  # noqa: ANN001
            extent = label.get_window_extent()
            return norm(np.array([(extent.x0 + extent.x1) / 2, (extent.y0 + extent.y1) / 2]))

        ends = []
        for y in rows:
            seen = np.flatnonzero((y >= ax.get_ylim()[0]) & (y <= ax.get_ylim()[1]))
            ends.append([norm(ax.transData.transform((x[i], y[i]))) for i in (seen[len(seen) // 50], seen[-1 - len(seen) // 50])] if len(seen) else None)
        corner = [ax.transAxes.transform(p) for p in ((0, 1), (1, 0))]
        a, b = norm(corner[0]), norm(corner[1])
        path = folder / f"{name}-{index:02d}.png"
        fig.savefig(path, dpi=dpi)
        plt.close(fig)
        quality = int(rng.integers(45, 95))
        image = Image.open(path).convert("RGB")
        if rng.random() < 0.6:
            image.save(path.with_suffix(".jpg"), quality=quality)
            path.unlink()
            path = path.with_suffix(".jpg")
        truth_row = {
            "image": path.name, "kind": kind, "tick": tick,
            "goal": [float(gx), float(gy)] if kind == "good" else None,
            "reading": None if kind != "good" else {
                "plot_box": {"left": a["x"], "top": a["y"], "right": b["x"], "bottom": b["y"]}, "x_linear": True, "y_linear": True,
                "x_ticks": [{"value": float(v), **centre(t.label1)} for v, t in zip(xt, ax.xaxis.get_major_ticks(), strict=True)],
                "y_ticks": [{"value": float(v), **centre(t.label1)} for v, t in zip(yt, ax.yaxis.get_major_ticks(), strict=True)],
                "lines": [{"color_hex": c, "straight": True, "p": e[0], "q": e[1]} for c, e in zip(colours, ends, strict=True)],
            },
        }
        with (truth / "truth.jsonl").open("a") as file:
            file.write(json.dumps(truth_row) + "\n")
    print(f"{len(list(folder.glob('*.*')))} images in {folder}")


def items(name: str) -> dict[str, Path]:
    if name == "books":
        return {f"{book}/{path.stem}": path for book in BOOKS for path in sorted((ROOT / "research/generated" / f"books-{book}").glob("*.png"))}
    return {path.stem: path for path in sorted((DATA / name).iterdir()) if path.suffix in {".png", ".jpg"}}


def truths(name: str) -> dict[str, dict]:
    if name != "books":
        return {Path(row["image"]).stem: row for row in map(json.loads, (TRUTH / name / "truth.jsonl").read_text().splitlines())}
    rows = {}
    for book in BOOKS:
        for item in json.loads((ROOT / "research" / f"books-{book}" / "spec.json").read_text())["items"]:
            goal = item["expected"]["intersection"]
            rows[f"{book}/{item['image_id']}"] = {"kind": "good" if isinstance(goal, list) else "no_crossing", "tick": 1.0, "goal": goal if isinstance(goal, list) else None}
    return rows


def _nominate(path: Path, model: str, effort: str) -> dict:
    prompt = (ROOT / "prompts" / "reader.txt").read_text()
    with tempfile.TemporaryDirectory(prefix="graphvoice-reader-") as tmp:
        work = Path(tmp)
        shutil.copyfile(path, work / ("image" + path.suffix))
        (work / "schema.json").write_text(json.dumps(_strict_schema(Reading.model_json_schema())))
        started = perf_counter()
        done = subprocess.run(
            ["codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "-C", tmp,
             "-m", model, "-c", f'model_reasoning_effort="{effort}"', "--output-schema", str(work / "schema.json"),
             "-o", str(work / "last.json"), "-i", str(work / ("image" + path.suffix)), "-"],
            input=prompt, capture_output=True, text=True, timeout=240, check=False,
        )
        seconds = perf_counter() - started
        try:
            reading = Reading.model_validate_json((work / "last.json").read_text()).model_dump()
        except (OSError, ValueError):
            return {"reading": None, "seconds": seconds, "error": done.stderr[-200:]}
        return {"reading": reading, "seconds": seconds}


def read(name: str, model: str, effort: str, workers: int) -> None:
    out = DATA / f"{name}-readings.json"
    known = json.loads(out.read_text()) if out.exists() else {}
    todo = {key: path for key, path in items(name).items() if not known.get(key, {}).get("reading")}
    with ThreadPoolExecutor(workers) as pool:
        for key, row in zip(todo, pool.map(lambda path: _nominate(path, model, effort), todo.values()), strict=True):
            known[key] = {**row, "model": model, "effort": effort}
            out.write_text(json.dumps(known))
    print(f"{sum(bool(row['reading']) for row in known.values())}/{len(known)} readings, median {np.median([r['seconds'] for r in known.values()]):.1f}s")


def _direct(reading: Reading) -> list[float] | None:
    """What the model alone would claim, without looking at a single pixel."""
    if len(reading.lines) != 2 or min(len(reading.x_ticks), len(reading.y_ticks)) < 2:
        return None
    fx = np.polyfit([t.x for t in reading.x_ticks], [t.value for t in reading.x_ticks], 1)
    fy = np.polyfit([t.y for t in reading.y_ticks], [t.value for t in reading.y_ticks], 1)
    rows = []
    for line in reading.lines:
        x, y = np.polyval(fx, [line.p.x, line.q.x]), np.polyval(fy, [line.p.y, line.q.y])
        if abs(x[1] - x[0]) < 1e-9:
            return None
        m = (y[1] - y[0]) / (x[1] - x[0])
        rows.append((m, y[0] - m * x[0]))
    (m1, b1), (m2, b2) = rows
    if abs(m1 - m2) < 1e-6:
        return None
    x = (b2 - b1) / (m1 - m2)
    inside = np.polyval(fx, [reading.plot_box.left, reading.plot_box.right])
    return [float(x), float(m1 * x + b1)] if min(inside) <= x <= max(inside) else None


def _judge(goal: list[float] | None, row: dict) -> str:
    if goal is None:
        return "needs_teacher"
    if row["goal"] is None:
        return "wrong"
    return "correct" if max(abs(a - b) for a, b in zip(goal, row["goal"], strict=True)) <= 0.1 * row["tick"] + 1e-9 else "wrong"


def _score_one(job: tuple[str, Path, dict | None, dict]) -> dict:
    key, path, raw, truth = job
    image = normalize(path.read_bytes())

    def goal(scene) -> list[float] | None:  # noqa: ANN001
        try:
            lesson = lesson_from_scene(scene)
        except QualityError:
            return None
        return [lesson.goal.x, lesson.goal.y]

    parsed = parse(image, "graph", uuid4()).scene
    row = {"key": key, "kind": truth["kind"], "parse": _judge(goal(parsed), truth), "parse_reason": parsed.quality.reason_codes}
    row |= {"model": "needs_teacher", "verify": "needs_teacher", "reason": ["NOT_RUN"]}
    if raw:
        reading = Reading.model_validate(raw)
        started = perf_counter()
        verdict = verify(image, reading, uuid4())
        row["verify_ms"] = round((perf_counter() - started) * 1000)
        found = goal(verdict.scene) if verdict.scene else None
        row["model"] = _judge(_direct(reading), truth)
        row["verify"] = _judge(found, truth)
        row["reason"] = [p.code for p in verdict.problems] or ([] if found else ["NO_STABLE_CROSSING"])
        if row["verify"] == "wrong":
            row["got"], row["want"] = found, truth["goal"]
    return row


def score(name: str) -> None:
    readings = json.loads((DATA / f"{name}-readings.json").read_text())
    truth = truths(name)
    jobs = [(key, path, readings.get(key, {}).get("reading"), truth[key]) for key, path in items(name).items()]
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(_score_one, jobs))
    for row in rows:
        print(f"{row['key']:22} {row['kind']:14} parse={row['parse']:14} model={row['model']:14} verify={row['verify']:14} {row['reason']} {row.get('got', '')} {row.get('want', '')}")
    summary = {}
    for group, wanted in (("should_answer", True), ("should_refuse", False)):
        chosen = [row for row in rows if (row["kind"] == "good") == wanted]
        summary[group] = {"n": len(chosen)} | {arm: dict(Counter(row[arm] for row in chosen)) for arm in ("parse", "model", "verify")}
    print(json.dumps(summary, indent=1))
    (DATA / f"{name}-score.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))


FAULTS = ("none", "shift_line", "tilt_line", "swap_colour", "ticks_times_2", "ticks_shift_one", "one_tick_wrong", "missing_line", "wrong_line")


def _fault(job: tuple[Path, dict, str, int]) -> tuple[str, str, str]:
    path, row, fault, seed = job
    rng = np.random.default_rng(seed)
    raw = json.loads(json.dumps(row["reading"]))
    ticks, lines = raw["x_ticks"], raw["lines"]
    for thing in [*raw["x_ticks"], *raw["y_ticks"], *(line[end] for line in lines for end in "pq")]:
        for k in "xy":  # a model does not point with pixel accuracy
            thing[k] = float(np.clip(thing[k] + rng.normal(0, 3), 0, 1000))
    box = raw["plot_box"]
    if fault == "shift_line":
        for end in "pq":
            lines[0][end]["y"] = float(np.clip(lines[0][end]["y"] + 0.12 * (box["bottom"] - box["top"]), 0, 1000))
    if fault == "tilt_line":
        lines[0]["q"]["y"] = float(np.clip(lines[0]["q"]["y"] + 0.25 * (box["bottom"] - box["top"]), 0, 1000))
    if fault == "swap_colour":
        lines[0]["color_hex"], lines[1]["color_hex"] = lines[1]["color_hex"], lines[0]["color_hex"]
    if fault == "ticks_times_2":
        for t in ticks:
            t["value"] *= 2
    if fault == "ticks_shift_one":
        for t in ticks:
            t["value"] += row["tick"]
    if fault == "one_tick_wrong":
        ticks[len(ticks) // 2]["value"] += row["tick"]
    if fault == "missing_line":
        lines.pop()
    if fault == "wrong_line":
        lines[1] = {**lines[1], "p": {"x": box["left"], "y": box["top"]}, "q": {"x": box["right"], "y": box["bottom"]}}
    verdict = verify(normalize(path.read_bytes()), Reading.model_validate(raw), uuid4())
    goal = None
    if verdict.scene:
        try:
            lesson = lesson_from_scene(verdict.scene)
            goal = [lesson.goal.x, lesson.goal.y]
        except QualityError:
            pass
    return fault, _judge(goal, row), ",".join(p.code for p in verdict.problems)


def faults(name: str) -> None:
    truth, paths = truths(name), items(name)
    jobs = [(paths[key], row, fault, i) for i, (key, row) in enumerate(truth.items()) if row["reading"] for fault in FAULTS]
    table: dict[str, Counter] = {fault: Counter() for fault in FAULTS}
    reasons: dict[str, Counter] = {fault: Counter() for fault in FAULTS}
    with ProcessPoolExecutor(4) as pool:
        for fault, result, reason in pool.map(_fault, jobs):
            table[fault][result] += 1
            if reason:
                reasons[fault][reason] += 1
    for fault in FAULTS:
        print(f"{fault:16} {dict(table[fault])}  {dict(reasons[fault])}")
    (DATA / f"{name}-faults.json").write_text(json.dumps({k: dict(v) for k, v in table.items()}, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["make", "read", "score", "faults"])
    parser.add_argument("--name", default="dev")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.step == "make":
        make(args.name, args.seed)
    elif args.step == "read":
        read(args.name, args.model, args.effort, args.workers)
    elif args.step == "score":
        score(args.name)
    else:
        faults(args.name)

"""Record exact data, code, parameters and environment before looking at holdout predictions."""

import argparse
import hashlib
import json
import platform
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from app.config import DEFAULT_CONFIG
from app.vision import ocr_version

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(directory: Path) -> dict[str, str]:
    return {key: sha(directory / key) for key in ("manifest.json", "questions.jsonl", "truth.jsonl")}


def source_hashes() -> dict[str, str]:
    paths = [
        *ROOT.glob("app/*.py"),
        *ROOT.glob("prompts/*.txt"),
        *ROOT.glob("scripts/*.py"),
        *ROOT.glob("scripts/*.swift"),
    ]
    return {str(path.relative_to(ROOT)): sha(path) for path in sorted([*paths, ROOT / "requirements.lock"])}


def manifest_rows(directory: Path) -> list[dict]:
    return json.loads((directory / "manifest.json").read_text())["images"]


def freeze(directory: Path, dev: Path | None, output: Path, seed: int, *, compare: tuple[Path, ...] = ()) -> dict:
    rows = manifest_rows(directory)
    for row in rows:
        if sha(directory / row["image_path"]) != row["image_sha256"]:
            raise ValueError("image hash mismatch")
    if dev:
        dev_rows = manifest_rows(dev)
        for field in ("family_id", "image_sha256"):
            if {r[field] for r in rows} & {r[field] for r in dev_rows}:
                raise ValueError(f"dev overlap: {field}")
    isolation = []
    for other in compare:
        other_rows = manifest_rows(other)
        overlaps = {
            field: len({r[field] for r in rows} & {r[field] for r in other_rows})
            for field in ("family_id", "image_sha256")
        }
        if any(overlaps.values()):
            raise ValueError(f"dataset overlap with {other.name}: {overlaps}")
        isolation.append({"dataset": other.name, "images": len(other_rows),
                          "manifest_sha256": sha(other / "manifest.json"), "overlaps": overlaps})
    versions = ocr_version()
    record = {
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "seed": seed,
        "split": rows[0]["split"],
        "images": len(rows),
        "dataset": hashes(directory),
        "development_dataset": hashes(dev) if dev else None,
        "source_sha256": source_hashes(),
        "parser_config": asdict(DEFAULT_CONFIG),
        "config_sha256": DEFAULT_CONFIG.fingerprint,
        "git_base": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "worktree_is_dirty": bool(
            subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
        ),
        "environment": {
            "python": platform.python_version(),
            "host": platform.platform(),
            "ocr": versions[0],
            "ocr_model_sha256": versions[1],
        },
        "tolerance": "0.1 * each axis main tick; x match ≤1e-5 on read_y",
    }
    if isolation:
        record["isolation_checks"] = isolation
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as file:
        json.dump(record, file, indent=2, sort_keys=True)
        file.write("\n")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="dataset directory")
    parser.add_argument("--dev", type=Path, help="development directory for holdout isolation check")
    parser.add_argument("--compare", type=Path, action="append", default=[],
                        help="additional dataset directory to check for family and image hash overlap")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--config", type=Path, required=True, help="new frozen manifest output path")
    args = parser.parse_args()
    print(json.dumps(freeze(args.manifest, args.dev, args.config, args.seed, compare=tuple(args.compare)),
                     ensure_ascii=False))

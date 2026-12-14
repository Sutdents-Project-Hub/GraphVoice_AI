"""Freeze and predict all five images before scoring. Run from backend with PYTHONPATH=."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from app.config import DEFAULT_CONFIG
from app.vision import ocr_version
from scripts.freeze import sha, source_hashes
from scripts.predict import execute

HERE = Path(__file__).resolve().parent
X_VALUES = (4, -3, -1, 1, -4)


def questions(x: int) -> list[str]:
    return ["A 線和 B 線的交點座標是多少？", f"線 A 在 x={x} 時，y 是多少？", f"線 B 在 x={x} 時，y 是多少？"]


def main(images: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    tasks = []
    digests = {}
    for index, x in enumerate(X_VALUES, 1):
        name = f"book-{index:03d}"
        path = images / f"{name}.png"
        digests[path.name] = sha(path)
        tasks.append({
            "image_id": name, "image": str(path), "source": "textbook",
            "questions": [{"question_id": f"{name}-{i}", "question_text": q}
                          for i, q in enumerate(questions(x))],
        })
    frozen = {
        "time_utc": datetime.now(UTC).isoformat(), "images": digests, "source_sha256": source_hashes(),
        "ocr": ocr_version(), "config": DEFAULT_CONFIG.fingerprint,
        "protocol": {name: sha(HERE / name) for name in ["spec.json", "README.md", "fetch.py", "run.py"]},
        "questions": [item["questions"] for item in tasks],
    }
    (output / "freeze.json").write_text(json.dumps(frozen, ensure_ascii=False, indent=2) + "\n")
    data = output / "input.json"
    data.write_text(json.dumps(tasks, ensure_ascii=False))
    execute(data, output / "predictions.jsonl", "B", 2, False)
    if frozen["source_sha256"] != source_hashes() or any(sha(images / f) != h for f, h in digests.items()):
        raise ValueError("Inputs changed during inference")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.images, args.output)

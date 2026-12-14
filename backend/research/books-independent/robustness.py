"""Same-source sensitivity check. These derivatives never count as unseen books."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from scripts.evaluate_open_materials import LOCK, SPEC, _sha, score_item
from scripts.predict import predict


def run(source: Path, additional: bool = False) -> list[dict]:
    spec = json.loads(SPEC.read_text())
    lock = json.loads(LOCK.read_text())
    if _sha(SPEC) != lock["spec_sha256"]:
        raise ValueError("Changed spec")
    report = []
    with TemporaryDirectory() as tmp:
        for entry, item in zip(lock["images"][:2], spec["items"][:2], strict=True):
            path = source / (entry["image_id"] + ".png")
            if _sha(path) != entry["input_sha256"]:
                raise ValueError("Changed input")
            questions = [{"question_id": q["id"], "question_text": q["text"]} for q in item["questions"]]
            with Image.open(path) as image:
                settings = (80, 95, 105, 120, "jpeg85", "jpeg90") if additional else (90, 110, "jpeg95")
                for size in settings:
                    dest = Path(tmp) / "image"
                    if isinstance(size, str):
                        image.save(dest, "JPEG", quality=int(size[4:]))
                    else:
                        shape = tuple(round(n * size / 100) for n in image.size)
                        image.resize(shape, Image.Resampling.LANCZOS).save(dest, "PNG")
                    results = predict({"image": str(dest), "image_id": "chart", "questions": questions}, "B")
                    report.append({"source": entry["image_id"], "variant": size, "input_sha256": _sha(dest),
                                   "scores": score_item(item, results, spec["tolerance"])})
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("images", type=Path)
    cli.add_argument("--additional", action="store_true")
    args = cli.parse_args()
    results = run(args.images, args.additional)
    totals = Counter(q["outcome"] for result in results for q in result["scores"])
    print(json.dumps({"counts": totals, "results": results}, ensure_ascii=False, indent=2))

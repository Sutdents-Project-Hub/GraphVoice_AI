"""Measure resampling and JPEG separately on every known OpenStax chart."""

import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from score_books import score

from scripts.freeze import sha, source_hashes
from scripts.predict import execute

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "evidence" / "ocr-26-20261213"


def save(path: Path, value: object) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def run(images: Path, output: Path, *, replay: bool = False) -> None:
    output.mkdir(parents=True, exist_ok=False)
    batches = []
    frozen = {"code": source_hashes(), "experiment": sha(Path(__file__)), "variants": {}}
    reference = ARCHIVE / "variants" / "variants.json"
    if replay:
        frozen["reference_sha256"] = sha(reference)
    with TemporaryDirectory() as temp:
        for group in ("independent", "transfer", "external"):
            original = ARCHIVE / f"final-{group}" / "freeze.json"
            source = json.loads(original.read_text())
            if not replay and source["source_sha256"] != frozen["code"]:
                raise ValueError("Application changed since original predictions")
            modes = ("original", "scale90", "jpeg95") if replay else ("scale90", "jpeg95")
            for mode in modes:
                name = f"{group}-{mode}"
                dest = output / name
                dest.mkdir()
                tasks = []
                hashes = {}
                for filename, questions in zip(source["images"], source["questions"], strict=True):
                    src = images / f"books-{group}" / filename
                    if sha(src) != source["images"][filename]:
                        raise ValueError("Original image changed")
                    path = Path(temp) / f"{name}-{filename}"
                    with Image.open(src) as image:
                        if mode == "original":
                            path = src
                        elif mode == "scale90":
                            size = tuple(round(n * 0.90) for n in image.size)
                            image.resize(size, Image.Resampling.LANCZOS).save(path, "PNG")
                        else:
                            path = path.with_suffix(".jpg")
                            image.save(path, "JPEG", quality=95)
                    hashes[filename] = sha(path)
                    tasks.append({"image_id": src.stem, "source": "textbook", "image": str(path),
                                  "questions": questions})
                frozen["variants"][name] = {"original_freeze": sha(original), "inputs": hashes}
                inputs = Path(temp) / f"{name}.json"
                save(inputs, tasks)
                batches.append((group, dest, source, inputs))
        if replay:
            expected = json.loads(reference.read_text())["variants"]
            transformed = {k: v for k, v in frozen["variants"].items() if not k.endswith("-original")}
            if transformed != expected or frozen["reference_sha256"] != sha(reference):
                raise ValueError("Replay inputs or parent freezes differ from original experiment")
        save(output / "variants.json", frozen)
        for _, dest, _, inputs in batches:
            execute(inputs, dest / "predictions.jsonl", "B", 3, False)
    if frozen["code"] != source_hashes():
        raise ValueError("Program changed")
    # Keep the reference image IDs in the scoring protocol. The separate
    # variants manifest binds each transformed input to its parent image.
    for group, dest, source, _ in batches:
        save(dest / "freeze.json", {"images": source["images"], "questions": source["questions"],
                                    "protocol": source["protocol"], "variant": dest.name,
                                    "variant_manifest_sha256": sha(output / "variants.json")})
        report = score(dest, HERE / f"books-{group}" / "spec.json")
        save(dest / "summary.json", report)
        data = dest / "predictions.jsonl"
        data.with_suffix(".jsonl.gz").write_bytes(gzip.compress(data.read_bytes(), mtime=0))
        data.unlink()
        print(dest.name, report["intersection_correct"], report["pair_correct"], report["images"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("images", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--replay", action="store_true",
                     help="Compare current code on identical archived inputs, including originals")
    args = cli.parse_args()
    run(args.images, args.output, replay=args.replay)

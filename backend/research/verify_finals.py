"""Recount the supplemental finals evaluation offline, without importing the application."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from score_books import score
from verify_ocr_26 import DATA, HERE, check, compare

FINAL = HERE / "evidence" / "finals-20261215"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_books(path: Path, group: str) -> dict:
    result = score(path, HERE / f"books-{group}" / "spec.json")
    check(result == json.loads((path / "summary.json").read_text()), f"{path.name} 計分不符")
    return result


def main() -> None:
    compare("old", "now", FINAL)
    for version in ("old", "now"):
        with (FINAL / version / "B-scores.csv").open(newline="") as f:
            outside = [r for r in csv.DictReader(f) if r["eligible"] == "False"]
        safe = sum(r["correct"] == "True" and r["answered"] == "False" for r in outside)
        print(f"{version} 範圍外拒答 {safe}/{len(outside)}")

    books = FINAL / "books-final"
    new = json.loads((books / "freeze.json").read_text())
    for name, expected in new["protocol"].items():
        check(digest(HERE / "books-final" / name) == expected, name)
    fresh = verify_books(books, "final")
    print("新教材", fresh["images"], "張", Counter(s for r in fresh["results"] for s in r["status"]))

    path = FINAL / "variants" / "variants.json"
    replay = json.loads(path.read_text())
    baseline = DATA / "variants" / "variants.json"
    check(replay["reference_sha256"] == digest(baseline), "舊版變體指紋不符")
    source = json.loads((FINAL / "now" / "manifest.json").read_text())["source_sha256"]
    check(replay["code"] == new["source_sha256"] == source, "跨批程式版本不同")
    expected = json.loads(baseline.read_text())["variants"]
    for mode in ("original", "scale90", "jpeg95"):
        totals: Counter[str] = Counter()
        for group in ("independent", "transfer", "external"):
            run = path.parent / f"{group}-{mode}"
            parent = DATA / f"final-{group}" / "freeze.json"
            original = json.loads(parent.read_text())
            meta = json.loads((run / "freeze.json").read_text())
            check(meta["variant"] == run.name and meta["variant_manifest_sha256"] == digest(path), run.name)
            check(all(meta[k] == original[k] for k in ("protocol", "questions", "images")), group)
            reference = {"original_freeze": digest(parent), "inputs": original["images"]}
            check(replay["variants"][run.name] == (reference if mode == "original" else expected[run.name]),
                  f"{run.name} 輸入不符")
            report = verify_books(run, group)
            for key in ("images", "intersection_correct", "pair_correct"):
                totals[key] += report[key]
        n = totals["images"]
        print(f"{mode} 交點 {totals['intersection_correct']}/{n}，查值配對 {totals['pair_correct']}/{n}")


if __name__ == "__main__":
    main()

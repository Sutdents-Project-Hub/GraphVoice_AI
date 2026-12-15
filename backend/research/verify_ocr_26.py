"""Recount stored predictions offline. Requires Python 3.10+, no OCR or cloud."""

import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

from score_books import score

HERE = Path(__file__).resolve().parent
DATA = HERE / "evidence" / "ocr-26-20261213"


def check(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def rows(name: str, root: Path = DATA) -> dict[str, bool]:
    run = root / name
    summary = json.loads((run / "summary.json").read_text())
    for filename, expected in summary["output_hashes"].items():
        path = run / filename
        raw = gzip.decompress((run / (filename + ".gz")).read_bytes()) if filename.endswith(".jsonl") else path.read_bytes()
        check(hashlib.sha256(raw).hexdigest() == expected, f"{name}/{filename} 已變動")
    with (run / "B-scores.csv").open(newline="") as file:
        records = list(csv.DictReader(file))
    eligible = [r for r in records if r["eligible"] == "True"]
    correct = {r["question_id"]: r["correct"] == "True" for r in eligible}
    check(len(correct) == len(eligible), f"{name} 題號重複")
    wrong = sum(r["answered"] == "True" and r["correct"] == "False" for r in eligible)
    counts = summary["conditions"]["B"]
    check((len(correct), sum(correct.values()), wrong) == (counts["eligible"], counts["correct"], counts["wrong"]),
          f"{name} 數量與摘要不符")
    print(f"{name} 答對 {sum(correct.values())}/{len(correct)}，錯答 {wrong}")
    return correct


def compare(before: str, after: str, root: Path = DATA) -> None:
    old, new = rows(before, root), rows(after, root)
    a, b = [json.loads((root / name / "manifest.json").read_text()) for name in (before, after)]
    check(old.keys() == new.keys() and a["dataset"] == b["dataset"], "不同題組不可配對")
    pairs = Counter((old[q], new[q]) for q in old)
    print(f"新增答對 {pairs[False, True]}，原本答對而本次沒答對 {pairs[True, False]}")


def main() -> None:
    compare("holdout-before", "holdout-after")
    compare("holdout-before", "holdout-patch")
    compare("fresh-before", "fresh-patch")
    for stage in ("test", "final"):
        for group in ("independent", "transfer", "external"):
            name = f"{stage}-{group}"
            result = score(DATA / name, HERE / f"books-{group}" / "spec.json")
            check(result == json.loads((DATA / name / "summary.json").read_text()), f"{name} 計分不符")
            n = result["images"]
            print(f"{name} 交點判斷 {result['intersection_correct']}/{n}，兩線查值 {result['pair_correct']}/{n}")
        for test in ("stress", "additional"):
            data = json.loads((DATA / f"{stage}-open" / f"{test}.json").read_text())
            counts = Counter(q["outcome"] for case in data["results"] for q in case["scores"])
            check(counts == data["counts"], f"{stage} {test} 變體數量不符")
            print(f"{stage} {test} 同圖變體答對 {counts['correct']}/{counts.total()}")

    variants = DATA / "variants"
    digest = hashlib.sha256((variants / "variants.json").read_bytes()).hexdigest()
    for mode in ("scale90", "jpeg95"):
        totals: Counter[str] = Counter()
        for group in ("independent", "transfer", "external"):
            path = variants / f"{group}-{mode}"
            meta = json.loads((path / "freeze.json").read_text())
            check(meta["variant"] == path.name and meta["variant_manifest_sha256"] == digest, "變體清單不符")
            report = score(path, HERE / f"books-{group}" / "spec.json")
            check(report == json.loads((path / "summary.json").read_text()), f"{path.name} 計分不符")
            for key in ("images", "intersection_correct", "pair_correct"):
                totals[key] += report[key]
        n = totals["images"]
        print(f"{mode} 交點判斷 {totals['intersection_correct']}/{n}，兩線查值 {totals['pair_correct']}/{n}")


if __name__ == "__main__":
    main()

"""Third-party open-licence chart check (Wikimedia Commons, Matematica C3 open textbook).

`fetch` downloads the images listed in research/open-materials/spec.json at a fixed width,
composites transparency on white, and records licence and SHA-256 in sources.lock.json.
`evaluate` runs condition B (local OCR + CV + deterministic math) and scores it against the
answers that were written into spec.json from the source equations before any run.
Images are not committed; the lock file lets anyone re-download and verify the same bytes.
"""

import argparse
import hashlib
import io
import json
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path

import certifi
from PIL import Image

from .predict import predict

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "research" / "open-materials" / "spec.json"
LOCK = ROOT / "research" / "open-materials" / "sources.lock.json"
USER_AGENT = "GraphVoiceResearch/1.0 (student research project)"
REFUSED = {"uncertain", "unsupported", "needs_review", "out_of_domain"}


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            context = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(request, timeout=60, context=context) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch(output: Path) -> None:
    spec = json.loads(SPEC.read_text())
    output.mkdir(parents=True, exist_ok=True)
    titles = [item["title"] for item in spec["items"]]
    query = urllib.parse.urlencode(
        {
            "action": "query",
            "titles": "|".join(titles),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata|sha1",
            "iiurlwidth": str(spec["render_width_px"]),
            "format": "json",
        }
    )
    pages = json.loads(_get("https://commons.wikimedia.org/w/api.php?" + query))["query"]["pages"]
    info = {page["title"]: page["imageinfo"][0] for page in pages.values()}
    lock = []
    for index, title in enumerate(titles):
        meta = info[title]
        ext = meta.get("extmetadata", {})
        raw = _get(meta["thumburl"])
        with Image.open(io.BytesIO(raw)) as image:
            rgba = image.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        canvas.alpha_composite(rgba)
        path = output / f"open-{index + 1:03d}.png"
        canvas.convert("RGB").save(path, optimize=False)
        lock.append(
            {
                "image_id": path.stem,
                "title": title,
                "description_url": meta["descriptionurl"],
                "rendered_url": meta["thumburl"],
                "source_sha1": meta["sha1"],
                "license": ext.get("LicenseShortName", {}).get("value"),
                "license_url": ext.get("LicenseUrl", {}).get("value"),
                "artist_html": ext.get("Artist", {}).get("value"),
                "rendered_sha256": hashlib.sha256(raw).hexdigest(),
                "input_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
        time.sleep(1)
    LOCK.write_text(json.dumps({"spec_sha256": _sha(SPEC), "images": lock}, ensure_ascii=False, indent=1) + "\n")
    print(f"fetched {len(lock)} images")


def demo(output: Path) -> None:
    """Recreate the two licensed demo inputs without changing any locks."""
    lock = json.loads(LOCK.read_text())
    images = {}
    for entry in lock["images"][:2]:
        url = entry["rendered_url"]
        name = entry["image_id"]
        if (not url.startswith("https://thumb.wikimedia.org/") or name not in ("open-001", "open-002")
                or entry["license"] != "CC BY 3.0"):
            raise ValueError("Unexpected demo metadata")
        data = _get(url)
        if hashlib.sha256(data).hexdigest() != entry["rendered_sha256"]:
            print(f"{name}: rendered bytes changed. Checking the exact normalized PNG before saving.")
        with Image.open(io.BytesIO(data)) as source:
            canvas = Image.new("RGBA", source.size, "white")
            canvas.alpha_composite(source.convert("RGBA"))
        buf = io.BytesIO()
        canvas.convert("RGB").save(buf, "PNG", optimize=False)
        if hashlib.sha256(buf.getvalue()).hexdigest() != entry["input_sha256"]:
            raise ValueError(f"Input changed: {name}")
        images[name] = buf.getvalue()
        print(name, entry["artist_html"], entry["description_url"], entry["license_url"])
    output.mkdir(parents=True, exist_ok=False)
    for name, image in images.items():
        with (output / f"{name}.png").open("xb") as stream:
            stream.write(image)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _nearest_color(hex_color: str) -> str:
    r, _g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return "red" if r - b > 0 else "blue"


def score_item(item: dict, rows: list[dict], tolerance: float) -> list[dict]:
    scored = []
    for question, row in zip(item["questions"], rows, strict=True):
        values = row["values"] or {}
        has_numbers = any(values.get(key) is not None for key in ("x", "y"))
        status = row["status"]
        if not item["eligible"]:
            outcome = "safe_refusal" if status in REFUSED and not has_numbers else "unsupported_numeric"
        elif status in REFUSED and not has_numbers:
            outcome = "not_answered"
        elif question["kind"] == "intersection":
            gold = item["expected"]["intersection"]
            if gold == "no_visible_intersection":
                ok = status == "no_visible_intersection" and not has_numbers
            else:
                ok = (
                    status == "answered"
                    and abs(values["x"] - gold[0]) <= tolerance
                    and abs(values["y"] - gold[1]) <= tolerance
                )
            outcome = "correct" if ok else "wrong"
        else:
            series = {line["id"]: line for line in row["scene"]["series"]}
            chosen = series.get(values.get("series_id"))
            line = item["lines"].get(_nearest_color(chosen["color_hex"])) if chosen else None
            ok = (
                status == "answered"
                and line is not None
                and abs(values["x"] - question["x"]) <= 1e-6
                and abs(values["y"] - (line["m"] * question["x"] + line["b"])) <= tolerance
            )
            outcome = "correct" if ok else "wrong"
        scored.append(
            {
                "question_id": question["id"],
                "status": status,
                "values": values,
                "outcome": outcome,
                "reason_codes": row.get("reason_codes", []),
            }
        )
    return scored


def evaluate(images: Path, output: Path, *, matched_only: bool = False) -> None:
    spec = json.loads(SPEC.read_text())
    lock = json.loads(LOCK.read_text())
    if lock["spec_sha256"] != _sha(SPEC):
        raise SystemExit("spec.json changed after the images were locked")
    results = []
    excluded = []
    for item, source in zip(spec["items"], lock["images"], strict=True):
        path = images / f"{source['image_id']}.png"
        actual = _sha(path)
        if actual != source["input_sha256"]:
            if not matched_only:
                raise SystemExit(f"image hash mismatch: {path}")
            excluded.append({"image_id": source["image_id"], "actual_sha256": actual,
                             "expected_sha256": source["input_sha256"]})
            print(f"EXCLUDED (hash mismatch): {source['image_id']}")
            continue
        questions = [
            {"question_id": f"{source['image_id']}-{q['id']}", "question_text": q["text"]} for q in item["questions"]
        ]
        rows = predict({"image_id": source["image_id"], "image": str(path), "questions": questions}, "B")
        results.append(
            {
                "image_id": source["image_id"],
                "title": item["title"],
                "license": source["license"],
                "eligible": item["eligible"],
                "scored": item["scored"],
                "note": item["note"],
                "quality": rows[0]["scene"]["quality"]["status"],
                "quality_reasons": rows[0]["scene"]["quality"]["reason_codes"],
                "questions": score_item(item, rows, spec["tolerance"]),
            }
        )
    if not results:
        raise SystemExit("no locked images to evaluate")
    counts: dict[str, int] = {}
    for result in results:
        if not result["scored"]:
            continue
        for question in result["questions"]:
            key = ("eligible_" if result["eligible"] else "out_") + question["outcome"]
            counts[key] = counts.get(key, 0) + 1
    output.mkdir(parents=True, exist_ok=True)
    summary = {
        "spec_sha256": _sha(SPEC),
        "lock_sha256": _sha(LOCK),
        "images": len(results),
        "locked_images": len(lock["images"]),
        "excluded": excluded,
        "scored_images": sum(r["scored"] for r in results),
        "counts": counts,
        "results": results,
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(counts, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo").add_argument("--output", type=Path, required=True)
    fetch_cmd = sub.add_parser("fetch")
    fetch_cmd.add_argument("--output", type=Path, required=True)
    eval_cmd = sub.add_parser("evaluate")
    eval_cmd.add_argument("--images", type=Path, required=True)
    eval_cmd.add_argument("--output", type=Path, required=True)
    eval_cmd.add_argument("--matched-only", action="store_true",
                          help="Report and exclude changed images without changing the lock or scoring new bytes.")
    args = parser.parse_args()
    if args.command == "demo":
        demo(args.output)
    elif args.command == "fetch":
        fetch(args.output)
    else:
        evaluate(args.images, args.output, matched_only=args.matched_only)


if __name__ == "__main__":
    main()

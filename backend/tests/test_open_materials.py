import json

import pytest

from scripts import evaluate_open_materials as materials
from scripts.evaluate_open_materials import score_item

LINES = {"red": {"m": -1, "b": 6, "domain": [-0.5, 7.2]}, "blue": {"m": -4, "b": 12, "domain": [1.3, 3.4]}}
SCENE = {"series": [{"id": "series_a", "color_hex": "#ff0000"}, {"id": "series_b", "color_hex": "#0000ff"}]}


def row(status, **values):
    return {"status": status, "values": values, "scene": SCENE, "reason_codes": []}


def test_scores_intersection_read_y_by_colour_and_refusals():
    item = {
        "eligible": True,
        "lines": LINES,
        "expected": {"intersection": [2, 4]},
        "questions": [
            {"id": "intersection", "kind": "intersection"},
            {"id": "read_y_a", "kind": "read_y", "x": 1.5},
            {"id": "read_y_b", "kind": "read_y", "x": 3},
        ],
    }
    rows = [
        row("answered", x=2.03, y=3.95),
        row("answered", x=1.5, y=6.02, series_id="series_b"),  # blue line: 12 - 4 * 1.5 = 6
        row("needs_review"),
    ]
    assert [q["outcome"] for q in score_item(item, rows, 0.1)] == ["correct", "correct", "not_answered"]
    rows[1] = row("answered", x=1.5, y=4.5, series_id="series_b")  # red value reported for the blue line
    assert score_item(item, rows, 0.1)[1]["outcome"] == "wrong"


def test_out_of_scope_numbers_are_counted_as_unsupported():
    item = {"eligible": False, "lines": {}, "expected": {}, "questions": [{"id": "intersection", "kind": "intersection"}]}
    assert score_item(item, [row("uncertain")], 0.1)[0]["outcome"] == "safe_refusal"
    assert score_item(item, [row("answered", x=1, y=2)], 0.1)[0]["outcome"] == "unsupported_numeric"


def test_changed_image_is_never_scored_or_relocked(tmp_path, monkeypatch):
    spec, lock = tmp_path / "spec.json", tmp_path / "lock.json"
    item = {"title": "chart", "note": "", "eligible": False, "scored": True,
            "questions": [{"id": "q", "text": "交點？"}]}
    spec.write_text(json.dumps({"items": [item, item], "tolerance": 0.1}))
    for name in ("a", "b"):
        (tmp_path / f"{name}.png").write_bytes(name.encode())
    original = json.dumps({"spec_sha256": materials._sha(spec), "images": [
        {"image_id": name, "license": "test", "input_sha256": materials._sha(tmp_path / "b.png")}
        for name in ("a", "b")
    ]})
    lock.write_text(original)
    monkeypatch.setattr(materials, "SPEC", spec)
    monkeypatch.setattr(materials, "LOCK", lock)

    def predict(entry, condition):
        assert entry["image_id"] == "b" and condition == "B"
        return [{"status": "unsupported", "values": {}, "scene": {
            "quality": {"status": "rejected", "reason_codes": ["UNSUPPORTED_GRAPH"]}}}]

    monkeypatch.setattr(materials, "predict", predict)
    with pytest.raises(SystemExit, match="image hash mismatch"):
        materials.evaluate(tmp_path, tmp_path)
    materials.evaluate(tmp_path, tmp_path, matched_only=True)
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["images"] == 1 and summary["locked_images"] == 2
    assert summary["excluded"][0]["image_id"] == "a"
    assert summary["counts"] == {"out_safe_refusal": 1}
    assert lock.read_text() == original

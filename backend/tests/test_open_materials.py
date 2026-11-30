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

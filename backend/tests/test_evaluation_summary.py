import hashlib
import json

from fastapi.testclient import TestClient

from app import evaluation_summary
from app.main import app


def test_evaluation_summary_uses_real_public_aggregates():
    with TestClient(app) as client:
        response = client.get("/v1/evaluation-summary")
    assert response.status_code == 200
    payload = response.json()
    assert [run["run_id"] for run in payload["runs"]] == list(evaluation_summary.CHART_ARCHIVES)
    for run in payload["runs"]:
        root = evaluation_summary.EVIDENCE_ROOT / run["run_id"]
        if run["run_id"] in ("fresh-before", "fresh-patch"):
            root = evaluation_summary.EVIDENCE_ROOT / "ocr-26-20261213" / run["run_id"]
        summary = (root / "summary.json").read_bytes()
        assert run["summary_sha256"] == hashlib.sha256(summary).hexdigest()
        assert run["manifest_sha256"] == hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
        data = json.loads(summary)
        for row in run["conditions"]:
            if row["id"] == "A-codex-cli":
                continue
            assert row["status"] == data["conditions"][row["id"]]["status"]
            for field in evaluation_summary.COUNT_FIELDS:
                assert row[field] == data["conditions"][row["id"]].get(field)
    v3 = next(run for run in payload["runs"] if run["run_id"] == "holdout-20261128-v3-safety")
    codex = next(row for row in v3["conditions"] if row["id"] == "A-codex-cli")
    archived = json.loads((evaluation_summary.EVIDENCE_ROOT / "codex-a-20261130-v3" / "summary.json").read_text())
    for field in evaluation_summary.COUNT_FIELDS:
        assert codex[field] == archived["metrics"][field]
    assert payload["asr"]["checks"] == 62
    assert [source["status"] for source in payload["model_sources"]] == ["measured", "measured", "measured"]
    assert "inference-input" not in response.text and "truth.jsonl" not in response.text


def test_missing_or_unreadable_archive_does_not_read_truth(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation_summary, "EVIDENCE_ROOT", tmp_path)
    broken = tmp_path / evaluation_summary.CHART_ARCHIVES[0]
    broken.mkdir()
    (broken / "manifest.json").write_text("{}")
    (broken / "summary.json").write_text("[")
    (broken / "truth.jsonl").write_text("evaluator-only fixture")
    with TestClient(app) as client:
        response = client.get("/v1/evaluation-summary")
    assert response.status_code == 200
    assert response.json()["runs"] == [] and response.json()["asr"] is None
    assert "evaluator-only fixture" not in response.text


def test_supplementary_condition_requires_matching_frozen_dataset(tmp_path, monkeypatch):
    real = evaluation_summary.EVIDENCE_ROOT
    archive_id, target = evaluation_summary.SUPPLEMENTARY_CONDITIONS[0]
    for name in (archive_id, target):
        (tmp_path / name).mkdir()
        for file in ("summary.json", "manifest.json"):
            if (real / name / file).exists():
                (tmp_path / name / file).write_bytes((real / name / file).read_bytes())
    extra = json.loads((tmp_path / archive_id / "summary.json").read_text())
    extra["dataset"] = {"manifest.json": "0" * 64}
    (tmp_path / archive_id / "summary.json").write_text(json.dumps(extra))
    monkeypatch.setattr(evaluation_summary, "EVIDENCE_ROOT", tmp_path)
    monkeypatch.setattr(evaluation_summary, "CHART_ARCHIVES", (target,))
    with TestClient(app) as client:
        payload = client.get("/v1/evaluation-summary").json()
    assert [row["id"] for row in payload["runs"][0]["conditions"]] == ["B"]


def test_changed_fresh_data_cannot_be_compared(tmp_path, monkeypatch):
    for name in evaluation_summary.FRESH_PAIR:
        target = tmp_path / "ocr-26-20261213" / name
        target.mkdir(parents=True)
        source = evaluation_summary.EVIDENCE_ROOT / "ocr-26-20261213" / name
        for file in ("summary.json", "manifest.json"):
            (target / file).write_bytes((source / file).read_bytes())
    monkeypatch.setattr(evaluation_summary, "EVIDENCE_ROOT", tmp_path)
    assert [r.run_id for r in evaluation_summary.load_summary().runs] == ["fresh-before", "fresh-patch"]
    patch = tmp_path / "ocr-26-20261213" / "fresh-patch"
    manifest = json.loads((patch / "manifest.json").read_text())
    manifest["dataset"]["questions.jsonl"] = "0" * 64
    encoded = json.dumps(manifest).encode()
    (patch / "manifest.json").write_bytes(encoded)
    report = json.loads((patch / "summary.json").read_text())
    report["output_hashes"]["manifest.json"] = hashlib.sha256(encoded).hexdigest()
    (patch / "summary.json").write_text(json.dumps(report))
    assert [r.run_id for r in evaluation_summary.load_summary().runs] == ["fresh-before"]

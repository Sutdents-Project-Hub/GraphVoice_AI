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
        summary = (root / "summary.json").read_bytes()
        assert run["summary_sha256"] == hashlib.sha256(summary).hexdigest()
        assert run["manifest_sha256"] == hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
        data = json.loads(summary)
        for row in run["conditions"]:
            assert row["status"] == data["conditions"][row["id"]]["status"]
            for field in evaluation_summary.COUNT_FIELDS:
                assert row[field] == data["conditions"][row["id"]].get(field)
    assert payload["asr"]["checks"] == 62
    assert [source["status"] for source in payload["model_sources"]] == ["measured", "measured", "NOT_RUN"]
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

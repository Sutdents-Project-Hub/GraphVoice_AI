import json
from pathlib import Path

import pytest

from app.examples import example_png
from app.providers import Providers, ProviderUnavailable
from scripts import evaluate as evaluation
from scripts.freeze import hashes, sha
from scripts.predict import predict


def dataset(tmp_path: Path) -> tuple[Path, Path]:
    data = tmp_path / "data"
    data.mkdir()
    images = []
    questions = []
    for index in range(5):
        image = data / f"{index}.png"
        image.write_bytes(bytes([index]))
        images.append({"image_id": str(index), "image_path": image.name, "image_sha256": sha(image)})
        for number in range(index + 1):
            questions.append(
                {"image_id": str(index), "question_id": f"{index}-{number}", "question_text": "交點在哪裡？"}
            )
    (data / "manifest.json").write_text(json.dumps({"images": images}))
    (data / "questions.jsonl").write_text("\n".join(map(json.dumps, questions)))
    (data / "truth.jsonl").write_text("the planner only verifies this file's hash")
    freeze = tmp_path / "freeze.json"
    freeze.write_text(
        json.dumps(
            {
                "split": "holdout",
                "dataset": hashes(data),
                "source_sha256": evaluation.source_hashes(),
                "environment": {"ocr_model_sha256": evaluation.ocr_version()[1]},
            }
        )
    )
    return data, freeze


def test_cloud_dry_run_uses_same_sample_without_calls_or_truth(tmp_path, monkeypatch):
    data, freeze = dataset(tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("dry run cannot initialize or call a provider")

    monkeypatch.setattr(evaluation, "Providers", forbidden)
    result = evaluation.evaluate(
        data, freeze, tmp_path / "dry-run", ["A", "B+VLM", "B"], 1, False, limit=3, dry_run=True
    )
    plan = result["cloud_plan"]
    assert plan["images"] == ["0", "2", "4"]
    assert plan["requests"] == {"A": 9, "B+VLM": 3}
    assert plan["maximum_attempts"] == {"A": 18, "B+VLM": 6}
    assert plan["estimated_usd_with_retries"] == pytest.approx(0.969216)
    assert all(row["status"] == "NOT_RUN" for row in result["conditions"].values())
    assert not list((tmp_path / "dry-run").glob("*predictions*"))


def test_cloud_requires_combined_retry_budget(tmp_path, monkeypatch):
    data, freeze = dataset(tmp_path)
    monkeypatch.setenv("GRAPHVOICE_AI_ENABLED", "true")
    monkeypatch.setenv("GRAPHVOICE_OPENAI_MODEL", evaluation.PRICED_MODEL)
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-for-local-preflight")
    monkeypatch.setenv("GRAPHVOICE_REQUEST_BUDGET", "3")
    with pytest.raises(ValueError, match="paired maximum attempts"):
        evaluation.evaluate(data, freeze, tmp_path / "blocked", ["A", "B+VLM"], 1, True, limit=1)
    monkeypatch.setenv("GRAPHVOICE_REQUEST_BUDGET", "4")
    with pytest.raises(ValueError, match="explicit --max-estimated-cost"):
        evaluation.evaluate(data, freeze, tmp_path / "blocked", ["A", "B+VLM"], 1, True, limit=1)
    assert not (tmp_path / "blocked").exists()


def test_missing_candidates_do_not_count_local_answer_as_a_cloud_result(tmp_path, monkeypatch):
    path = tmp_path / "crossing.png"
    path.write_bytes(example_png("crossing"))
    item = {
        "image_id": "probe",
        "image": str(path),
        "questions": [{"question_id": "crossing", "question_text": "兩條線在哪裡相交？"}],
    }
    provider = Providers()

    def unavailable(image):
        raise ProviderUnavailable("no qualified model configured")

    monkeypatch.setattr(provider, "extract_candidates", unavailable)
    assert predict(item, "B")[0]["status"] == "answered"
    cloud = predict(item, "B+VLM", provider)[0]
    assert cloud["status"] == "NOT_RUN"
    assert cloud["values"] == {}
    assert cloud["remote_calls"] == 0

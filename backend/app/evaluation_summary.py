"""Read public aggregates from reviewed research archives."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import NonNegativeInt

from .schemas import Model

EVIDENCE_ROOT = Path(__file__).resolve().parents[1] / "research" / "evidence"
FRESH_PAIR = ("fresh-before", "fresh-patch")
CHART_ARCHIVES = (
    "holdout-20261127-v1",
    "holdout-20261128-v2-release",
    "holdout-20261128-v3-safety",
    "coregraphics-20261128-v2-release",
    "holdout-20261201-v4",
    "holdout-20261204-v5",
    "finals-20261213-before",
    "finals-20261213-after",
    *FRESH_PAIR,
)
ASR_ARCHIVE = "asr-20261128-math-context-v3"
# Supplementary condition runs evaluated later on an already frozen archive: (evidence dir, chart run id).
SUPPLEMENTARY_CONDITIONS = (("codex-a-20261130-v3", "holdout-20261128-v3-safety"),)
COUNT_FIELDS = (
    "images",
    "questions",
    "eligible",
    "answered",
    "correct",
    "wrong",
    "out",
    "safe_refusal",
    "unsupported_numeric",
)


class EvaluationCondition(Model):
    id: str
    status: Literal["completed", "NOT_RUN"]
    images: NonNegativeInt | None = None
    questions: NonNegativeInt | None = None
    eligible: NonNegativeInt | None = None
    answered: NonNegativeInt | None = None
    correct: NonNegativeInt | None = None
    wrong: NonNegativeInt | None = None
    out: NonNegativeInt | None = None
    safe_refusal: NonNegativeInt | None = None
    unsupported_numeric: NonNegativeInt | None = None
    reason: str | None = None


class ChartEvaluation(Model):
    run_id: str
    split: str
    images: NonNegativeInt
    config_sha256: str
    summary_sha256: str
    manifest_sha256: str
    conditions: list[EvaluationCondition]


class SpeechEvaluation(Model):
    run_id: str
    phrase_count: NonNegativeInt
    checks: NonNegativeInt
    no_prompt_errors: NonNegativeInt
    math_prompt_errors: NonNegativeInt
    manifest_sha256: str


class EvaluatedModelSource(Model):
    name: str
    kind: Literal["ocr", "asr", "vision_api"]
    source_url: str
    status: Literal["measured", "NOT_RUN"]
    sha256: str | None = None


class EvaluationSummary(Model):
    runs: list[ChartEvaluation]
    model_sources: list[EvaluatedModelSource]
    asr: SpeechEvaluation | None = None


def _read(path: Path) -> tuple[dict[str, Any], str]:
    contents = path.read_bytes()
    data = json.loads(contents)
    if not isinstance(data, dict):
        raise TypeError("archive must contain a JSON object")
    return data, hashlib.sha256(contents).hexdigest()


def load_summary() -> EvaluationSummary:
    runs = []
    ocr_hash = None
    baseline_dataset = None
    for run_id in CHART_ARCHIVES:
        archive = EVIDENCE_ROOT / run_id
        if run_id in FRESH_PAIR:
            archive = EVIDENCE_ROOT / "ocr-26-20261213" / run_id
        try:
            summary, summary_hash = _read(archive / "summary.json")
            manifest, manifest_hash = _read(archive / "manifest.json")
            if summary["run_id"] != run_id or summary["split"] != manifest["split"]:
                continue
            if run_id in FRESH_PAIR:
                if summary["output_hashes"]["manifest.json"] != manifest_hash or not manifest["dataset"]:
                    continue
                if run_id == FRESH_PAIR[0]:
                    baseline_dataset = manifest["dataset"]
                elif manifest["dataset"] != baseline_dataset:
                    continue
            conditions = []
            for label, result in summary["conditions"].items():
                status = result["status"]
                counts = {field: result[field] for field in COUNT_FIELDS} if status == "completed" else {}
                conditions.append(
                    EvaluationCondition.model_validate(
                        {
                            "id": label,
                            "status": status,
                            "reason": result.get("reason"),
                            **counts,
                        }
                    )
                )
            runs.append(
                ChartEvaluation(
                    run_id=run_id,
                    split=manifest["split"],
                    images=manifest["images"],
                    config_sha256=manifest["config_sha256"],
                    summary_sha256=summary_hash,
                    manifest_sha256=manifest_hash,
                    conditions=conditions,
                )
            )
            ocr_hash = manifest.get("environment", {}).get("ocr_model_sha256") or ocr_hash
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue

    for archive_id, target in SUPPLEMENTARY_CONDITIONS:
        try:
            extra, _ = _read(EVIDENCE_ROOT / archive_id / "summary.json")
            frozen, _ = _read(EVIDENCE_ROOT / target / "manifest.json")
            run = next((item for item in runs if item.run_id == target), None)
            if run is None or extra["dataset"] != frozen["dataset"]:
                continue
            metrics = extra["metrics"]
            run.conditions.append(
                EvaluationCondition.model_validate(
                    {
                        "id": extra["condition"],
                        "status": "completed",
                        "reason": (
                            f"{archive_id}：{extra['model']}（{extra['effort']}）經 Codex CLI 直接看圖作答，"
                            "同一凍結資料集補跑；訂閱額度執行，未量測美元成本。"
                        ),
                        **{field: metrics[field] for field in COUNT_FIELDS},
                    }
                )
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue

    speech = EVIDENCE_ROOT / ASR_ARCHIVE
    asr = None
    whisper_hash = None
    try:
        summary, _ = _read(speech / "summary.json")
        manifest, digest = _read(speech / "manifest.json")
        before, after = summary["no_prompt"], summary["math_prompt"]
        if summary["manifest_sha256"] == digest and before["total_checks"] == after["total_checks"]:
            asr = SpeechEvaluation(
                run_id=ASR_ARCHIVE,
                phrase_count=summary["phrase_count"],
                checks=before["total_checks"],
                no_prompt_errors=before["failed_checks"],
                math_prompt_errors=after["failed_checks"],
                manifest_sha256=digest,
            )
            whisper_hash = manifest["model_sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        pass

    vision_measured = any(
        condition.id in {"A", "A-codex-cli", "B+VLM"} and condition.status == "completed"
        for run in runs
        for condition in run.conditions
    )
    sources = [
        EvaluatedModelSource(
            name="Tesseract eng",
            kind="ocr",
            source_url="https://github.com/tesseract-ocr/tessdata",
            sha256=ocr_hash,
            status="measured" if ocr_hash else "NOT_RUN",
        ),
        EvaluatedModelSource(
            name="Whisper base multilingual",
            kind="asr",
            source_url="https://github.com/openai/whisper",
            sha256=whisper_hash,
            status="measured" if whisper_hash else "NOT_RUN",
        ),
        EvaluatedModelSource(
            name="OpenAI GPT-6.2 Sol",
            kind="vision_api",
            status="measured" if vision_measured else "NOT_RUN",
            source_url="https://developers.openai.com/api/docs/models/gpt-6.2-sol",
        ),
    ]
    return EvaluationSummary(runs=runs, model_sources=sources, asr=asr)

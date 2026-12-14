"""Speak the locked questions with Meijia. Score the uncorrected transcript, no text fallback."""

import argparse
import json
import tempfile
import uuid
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from scripts.evaluate_open_materials import LOCK, SPEC, _sha
from scripts.voice_walkthrough import _plain, synthesize


def run(client: TestClient, tmp: Path, short: bool) -> list[dict]:
    spec = json.loads(SPEC.read_text())
    lock = json.loads(LOCK.read_text())
    if _sha(SPEC) != lock["spec_sha256"]:
        raise ValueError("Changed spec")
    output = []
    for entry, item in zip(lock["images"][:2], spec["items"][:2], strict=True):
        path = Path("research/generated/textbook-demo") / (entry["image_id"] + ".png")
        if _sha(path) != entry["input_sha256"]:
            raise ValueError("Changed input")
        image = {"image": ("graph.png", path.read_bytes(), "image/png")}
        scene = client.post("/v1/scenes", files=image).raise_for_status().json()["scene"]
        url = "/v1/scenes/" + scene["scene_id"]
        try:
            for q in item["questions"]:
                spoken = q["text"]
                if short:
                    if q["kind"] == "intersection":
                        spoken = "兩條線在哪裡相交？"
                    else:
                        name = "A" if q["id"] == "read_y_a" else "B"
                        number = {0: "零", 1.5: "一點五", 3: "三"}[q["x"]]
                        spoken = f"線 {name}，x 等於{number}，y 是多少？"
                wav = synthesize(spoken, tmp)
                resp = client.post("/v1/transcriptions", files={"audio": ("q.wav", wav, "audio/wav")})
                heard = resp.raise_for_status().json()["text"]
                row = {
                    "image": entry["image_id"],
                    "question": spoken,
                    "heard": heard,
                    "exact": _plain(heard) == _plain(spoken),
                    "correct": False,
                }
                output.append(row)
                if not heard.strip():
                    continue
                result = client.post(url + "/questions", json={"text": heard}).raise_for_status().json()
                if result["source_mode"] != "image_only":
                    raise ValueError("Manual data")
                if q["kind"] == "intersection":
                    gold = item["expected"]["intersection"]
                else:
                    line = item["lines"]["red" if q["id"] == "read_y_a" else "blue"]
                    gold = [q["x"], line["m"] * q["x"] + line["b"]]
                values = [result["values"][k] for k in ("x", "y")]
                if gold == "no_visible_intersection":
                    ok = result["status"] == gold and values == [None, None]
                else:
                    ok = result["status"] == "answered" and all(
                        abs(v - g) <= spec["tolerance"] for v, g in zip(values, gold, strict=True)
                    )
                body = {"scene_id": scene["scene_id"], "result_id": result["result_id"]}
                speech = client.post("/v1/speech", json=body).raise_for_status()
                audio = tmp / "answer.wav"
                audio.write_bytes(speech.content)
                with wave.open(str(audio)) as clip:
                    seconds = round(clip.getnframes() / clip.getframerate(), 2)
                row.update(
                    correct=ok,
                    status=result["status"],
                    answer=result["display_text"],
                    values=values,
                    seconds=seconds,
                )
        finally:
            client.delete(url).raise_for_status()
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--short", action="store_true")
    args = parser.parse_args()
    with (
        TestClient(app, headers={"X-GraphVoice-Session": str(uuid.uuid4())}) as client,
        tempfile.TemporaryDirectory() as tmp,
    ):
        print(json.dumps(run(client, Path(tmp), args.short), ensure_ascii=False, indent=2))

"""Build a fake-camera clip: a photographed pointing hand moves over a rendered raised-line sheet.

Checks the page's whole camera flow without a person. It is a composite, not a user trial.
Hand photo: https://storage.googleapis.com/mediapipe-assets/pointing_up.jpg (Google MediaPipe test asset).

    python research/finger_video/make_video.py pointing_up.jpg out.mjpeg truth.json [scene]

Scenes: plain (default), helper (the learner lifts off while someone else points in from the side),
moved (the paper is pushed half way), dim (a dark, noisy room).
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.tactile import Lesson, sheet_png, to_sheet

FPS, WIDTH, HEIGHT = 30, 1280, 720
SHEET_PX = 4.0
# The pad of the index finger, not the nail edge, is what rests on the line.
TIP = (172.0, 72.0)
HAND_PX_PER_MM = 1.4
START = (28.0, 184.0)

LESSON = Lesson.model_validate({
    "id": "cross", "title": "一條往上，一條往下",
    "x": {"min": 0, "max": 6, "tick": 1}, "y": {"min": 0, "max": 4, "tick": 1},
    "lines": [{"id": "a", "name": "線 A", "m": 0.5, "b": 0.5, "from": 0, "to": 6},
              {"id": "b", "name": "線 B", "m": -0.5, "b": 3.5, "from": 0, "to": 6}],
    "goal": {"x": 3, "y": 2},
})


def on_a(x: float) -> tuple[float, float]:
    return to_sheet(LESSON, x, 0.5 * x + 0.5)


Stops = list[tuple[float, tuple[float, float] | None]]
# When the helper points at the sheet and where, in seconds and millimetres.
HELPER, HELPER_AT = (8.0, 11.0), (150.0, 128.0)
PUSHED_AT, PUSH_PX = 8.5, (46.0, 14.0)


def stops_for(scene: str) -> Stops:
    off = (on_a(2)[0], on_a(2)[1] + 28)
    end: Stops = [(1.8, on_a(3)), (6.0, on_a(3)), (0.4, None)]
    lead: Stops = [(1.0, None), (2.5, START), (1.2, on_a(0)), (2.5, on_a(1.6))]
    if scene == "helper":
        return [*lead, (0.4, on_a(1.6)), (3.6, None), (1.4, on_a(1.6)), *end]
    if scene == "moved":
        return [*lead, (0.3, on_a(1.6)), (3.5, None), (2.5, START), (1.2, on_a(0)), (2.5, on_a(1.6)), *end]
    return [*lead, (0.6, off), (4.2, off), (0.8, on_a(2)), *end]


def path(scene: str = "plain") -> list[tuple[float, float] | None]:
    """Fingertip in sheet millimetres for every frame; None while the hand is away."""
    stops = stops_for(scene)
    frames: list[tuple[float, float] | None] = []
    here: tuple[float, float] | None = None
    for seconds, target in stops:
        count = round(seconds * FPS)
        for i in range(count):
            if target is None or here is None:
                frames.append(target)
                continue
            u = (i + 1) / count
            u = u * u * (3 - 2 * u)
            frames.append((here[0] + (target[0] - here[0]) * u, here[1] + (target[1] - here[1]) * u))
        here = target
    return frames


def cut_out(photo: np.ndarray) -> np.ndarray:
    """Alpha mask of the hand. The wall is grey, so skin separates by colour first."""
    a, b = cv2.split(cv2.cvtColor(cv2.GaussianBlur(photo, (5, 5), 0), cv2.COLOR_BGR2LAB))[1:]
    skin = (a.astype(int) - 128 + b.astype(int) - 128) > 16
    mask = np.where(skin, cv2.GC_PR_FGD, cv2.GC_BGD).astype(np.uint8)
    mask[cv2.erode(skin.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0] = cv2.GC_FGD
    ring = cv2.dilate(skin.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    mask[ring & ~skin] = cv2.GC_PR_BGD
    cv2.grabCut(photo, mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
    solid = np.isin(mask, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(solid)
    solid = (labels == 1 + int(np.argmax(stats[1:, 4]))).astype(np.uint8)
    solid = cv2.erode(solid, np.ones((2, 2), np.uint8))
    return cv2.GaussianBlur(solid.astype(np.float32), (3, 3), 0)


def main(photo_path: str, video_path: str, truth_path: str, scene_name: str = "plain") -> None:
    photo = cv2.imread(photo_path)
    alpha = cut_out(photo)
    sheet = cv2.imdecode(np.frombuffer(sheet_png(LESSON, round(SHEET_PX * 25.4)), np.uint8), cv2.IMREAD_COLOR)
    height, width = sheet.shape[:2]
    size = (WIDTH, HEIGHT)
    # A phone on a stand is never perfectly square to the paper. The room below the sheet matters:
    # with a finger on the start ring, the palm lies off the paper and must stay in view.
    corners = np.array([[322, 22], [968, 14], [992, 472], [298, 486]], np.float32)
    rng = np.random.default_rng(7)
    desk = np.full((HEIGHT, WIDTH, 3), (92, 116, 138), np.float32)
    desk += cv2.GaussianBlur(rng.normal(0, 60, (HEIGHT, WIDTH, 1)).astype(np.float32), (61, 5), 0)[..., None]

    def lay(shift: tuple[float, float]) -> tuple[np.ndarray, np.ndarray]:
        camera = cv2.getPerspectiveTransform(
            np.array([[0, 0], [297, 0], [297, 210], [0, 210]], np.float32), corners + np.float32(shift))
        page = camera @ np.diag([297 / width, 210 / height, 1.0])
        paper = cv2.warpPerspective(sheet, page, size, flags=cv2.INTER_AREA).astype(np.float32)
        inside = cv2.warpPerspective(np.ones((height, width), np.float32), page, size)[..., None]
        return camera, desk * (1 - inside) + paper * 0.93 * inside

    first = lay((0, 0))
    pushed = lay(PUSH_PX) if scene_name == "moved" else first
    dim = scene_name == "dim"
    light = np.linspace(1.04, 0.80, WIDTH, dtype=np.float32)[None, :, None] * (0.42 if dim else 1)

    def add_hand(frame: np.ndarray, camera: np.ndarray, tip: tuple[float, float], degrees: float) -> np.ndarray:
        def project(point: tuple[float, float]) -> np.ndarray:
            return cv2.perspectiveTransform(np.array([[point]], np.float32), camera)[0, 0]

        target = project(tip)
        scale = float(np.linalg.norm(project((tip[0] + 10, tip[1])) - target)) / 10 / HAND_PX_PER_MM
        turn = np.deg2rad(degrees)
        c, s = np.cos(turn) * scale, np.sin(turn) * scale
        move = np.array([[c, -s, target[0] - c * TIP[0] + s * TIP[1]],
                         [s, c, target[1] - s * TIP[0] - c * TIP[1]]])
        hand = cv2.warpAffine(photo, move, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        cover = cv2.warpAffine(alpha, move, size, flags=cv2.INTER_LINEAR)
        shift = np.array([[1, 0, 10], [0, 1, 8]], np.float32)
        shadow = cv2.GaussianBlur(cv2.warpAffine(cover, shift, size), (31, 31), 0)[..., None]
        frame = frame * (1 - 0.32 * shadow)
        return frame * (1 - cover[..., None]) + hand * cover[..., None]

    frames = path(scene_name)
    noise = [rng.normal(0, 7.0 if dim else 3.0, (HEIGHT, WIDTH, 3)).astype(np.float32) for _ in range(6)]
    with open(video_path, "wb") as out:
        for i, tip in enumerate(frames):
            camera, frame = pushed if i >= PUSHED_AT * FPS else first
            if tip is not None:
                frame = add_hand(frame, camera, tip, -14 + 3 * np.sin(i / 23))
            if scene_name == "helper" and HELPER[0] * FPS <= i < HELPER[1] * FPS:
                frame = add_hand(frame, camera, HELPER_AT, -88)
            image = np.clip(frame * light + noise[i % len(noise)], 0, 255).astype(np.uint8)
            out.write(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes())
            if i in (0, round(2 * FPS), round(9.5 * FPS), round(16 * FPS)):
                cv2.imwrite(f"{video_path}.{i}.jpg", image)
    Path(truth_path).write_text(json.dumps({"fps": FPS, "tip_mm": frames}))
    print(len(frames), "frames", Path(video_path).stat().st_size // 1_000_000, "MB")


if __name__ == "__main__":
    main(*sys.argv[1:5])

"""Film plan shared by the build and audio scripts: scene slots, demo cut list, camera, captions.

Coordinates for the demo are in the recording's logical space (1600 x 900 CSS px; the
recording itself is 3200 x 1800). The film frame is 1920 x 1080, so logical -> film is x1.2.
"""

FILM = 170.0
SCENES = [  # id, start, duration
    ("intro", 0.0, 15.0),
    ("problem", 15.0, 25.0),
    ("tech", 40.0, 25.0),
    ("demo", 65.0, 60.0),
    ("data", 125.0, 30.0),
    ("outro", 155.0, 15.0),
]
DEMO_START = 65.0

# Recording segments: (source start, source end, playback rate)
SEGMENTS = [
    (2.2, 9.4, 1.0),  # pick the example, scene loads
    (11.9, 24.6, 1.0),  # voice question 1 -> transcript -> send
    (24.6, 31.6, 1.0),  # answer card + read aloud
    (33.6, 38.6, 1.0),  # typed negative decimal question
    (42.3, 45.5, 1.0),  # voice question 2
    (45.5, 52.5, 2.0),  # transcription wait, sped up
    (52.5, 60.0, 1.0),  # answer + read aloud
    (62.5, 67.3, 1.0),  # keyboard exploration
    (75.3, 81.5, 1.0),  # refusal example
    (81.8, 84.7, 1.0),  # teacher review form
]

# Camera keys in source time: (src_t, cx, cy, scale); hold between keys, eased moves of `dur`.
CAMERA = [
    (2.2, 800, 450, 1.0),
    (4.0, 600, 400, 1.45),
    (5.9, 800, 450, 1.0),
    (7.7, 540, 430, 1.45),
    (11.9, 800, 450, 1.0),
    (12.25, 560, 340, 1.6),
    (17.7, 860, 400, 1.45),
    (20.4, 640, 470, 1.4),
    (23.2, 980, 440, 1.4),
    (24.6, 800, 620, 1.2),
    (25.2, 560, 700, 1.5),
    (29.4, 560, 640, 1.3),
    (33.6, 800, 300, 1.2),
    (34.0, 720, 180, 1.6),
    (36.9, 1000, 180, 1.45),
    (37.9, 800, 450, 1.0),
    (42.3, 800, 450, 1.0),
    (42.6, 560, 340, 1.6),
    (45.8, 700, 450, 1.35),
    (52.5, 800, 560, 1.15),
    (53.4, 560, 560, 1.45),
    (62.5, 800, 450, 1.0),
    (63.0, 800, 330, 1.35),
    (75.3, 1060, 400, 1.4),
    (76.9, 800, 450, 1.0),
    (78.4, 1040, 520, 1.4),
    (81.8, 1000, 640, 1.25),
    (82.7, 800, 450, 1.0),
]

# Highlight rings in source time: (src_t, duration, x, y, w, h) logical px
RINGS = [
    (4.0, 1.6, 360, 355, 335, 48),
    (12.3, 2.6, 248, 276, 112, 40),
    (20.5, 1.7, 258, 380, 420, 60),
    (25.6, 3.2, 250, 590, 330, 90),
    (36.1, 1.5, 236, 112, 610, 46),
    (78.6, 2.6, 840, 570, 540, 64),
]

# Captions in film time: (start, end, text, highlight) — variety-style lower third.
CAPTIONS = [
    (67.6, 71.0, "選一張座標圖，先自動檢查", "檢查"),
    (71.1, 73.4, "刻度、線條都通過才開始算", "通過"),
    (76.4, 80.4, "錄音轉成逐字稿，可以先改再送", "可以先改"),
    (84.5, 86.4, "交點由數學程式算出", "數學程式"),
    (92.4, 96.4, "負小數也能用打字問", "負小數"),
    (102.0, 105.9, "說「另一條呢？」也聽得懂", "另一條呢"),
    (111.6, 115.8, "方向鍵沿 x 軸，一步一步比較", "方向鍵"),
    (116.2, 119.6, "刻度看不清楚？", "看不清楚"),
    (119.8, 125.0, "不亂猜，直接轉給老師核對", "不亂猜"),
]


def to_film(src: float) -> float | None:
    """Map a recording time to film time; None when it falls in a cut."""
    t = DEMO_START
    for start, end, rate in SEGMENTS:
        if start <= src < end:
            return t + (src - start) / rate
        t += (end - start) / rate
    return None


def demo_length() -> float:
    return sum((end - start) / rate for start, end, rate in SEGMENTS)

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .schemas import ExampleInfo

EXAMPLES = {
    "crossing": "相交的兩條直線",
    "offset": "非零起點的座標圖",
    "missing-ticks": "刻度不足的座標圖",
}


@lru_cache(maxsize=3)
def example_png(id: str) -> bytes:
    image = Image.new("RGB", (880, 722), "#ffffff")
    draw = ImageDraw.Draw(image)
    font_path = Path(__file__).resolve().parents[1] / "fonts" / "DejaVuSans.ttf"
    if not font_path.is_file():
        import matplotlib

        font_path = Path(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 22)
    left, top, right, bottom = 112, 74, 769, 637
    x0, y0 = (4, 6) if id == "offset" else (-6, -6)
    labels_x = [x0 + i * 2 for i in range(7)]
    labels_y = [y0 + i * 2 for i in range(7)]

    for i, label in enumerate(labels_x):
        x = round(left + (right - left) * i / 6)
        draw.line((x, top, x, bottom), fill="#e1e7eb", width=1)
        if id != "missing-ticks" or i in (0, 6):
            draw.line((x, bottom, x, bottom + 6), fill="#151719", width=2)
            draw.text((x, bottom + 23), str(label), font=font, fill="#151719", anchor="mm")

    for i, label in enumerate(labels_y):
        y = round(bottom - (bottom - top) * i / 6)
        draw.line((left, y, right, y), fill="#e1e7eb", width=1)
        draw.line((left - 6, y, left, y), fill="#151719", width=2)
        draw.text((left - 11, y), str(label), font=font, fill="#151719", anchor="rm")

    paths = [((0, 0.83), (1, 0.16)), ((0, 0.30), (1, 0.63))]
    if id == "offset":
        paths = [((0, 0.18), (1, 0.73)), ((0, 0.71), (1, 0.29))]
    for (start, stop), color, series_name, y in zip(paths, ["#e4572e", "#1769aa"], ["A", "B"], [99, 141]):
        points = [(left + (right - left) * u, top + (bottom - top) * v) for u, v in (start, stop)]
        draw.line(points, fill=color, width=4)
        draw.line((797, y, 820, y), fill=color, width=4)
        draw.text((829, y), series_name, font=font, fill="#151719", anchor="lm")
    draw.rectangle((left, top, right, bottom), outline="#151719", width=2)
    draw.text((440, 698), "x", font=font, fill="#151719", anchor="mm")
    draw.text((36, 358), "y", font=font, fill="#151719", anchor="mm")
    result = BytesIO()
    image.save(result, format="PNG")
    return result.getvalue()


def examples() -> list[ExampleInfo]:
    return [ExampleInfo(id=id, title=title) for id, title in EXAMPLES.items()]

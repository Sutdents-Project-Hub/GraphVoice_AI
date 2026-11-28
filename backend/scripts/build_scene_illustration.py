"""Draw a four-panel illustration using the actual built-in example and runtime evidence."""

import argparse
from io import BytesIO
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageDraw

from app.examples import example_png
from app.intent import understand
from app.math_engine import answer
from app.vision import normalize, parse


def build(output: Path) -> None:
    image = normalize(example_png("crossing"))
    parsed = parse(image, "crossing.png", UUID(int=0))
    scene = parsed.scene
    result = answer(scene, understand("兩條線在哪裡相交？", scene, None))
    xmap, ymap = scene.axes.x.mapping, scene.axes.y.mapping
    if scene.quality.status != "ready" or not (xmap and ymap and result.sensitivity):
        raise ValueError("built-in example did not return verified scene and sensitivity")

    ocr = image.copy()
    draw = ImageDraw.Draw(ocr)
    for evidence in scene.evidence:
        box = evidence.bbox_px
        if box and evidence.kind in {"plot_box", "ocr_tick"}:
            color = "#0e766e" if evidence.kind == "plot_box" else "#623b9c"
            draw.rectangle((box.left, box.top, box.right, box.bottom), outline=color, width=3)

    masks = Image.new("RGB", image.size, "#f7fafc")
    fit = Image.blend(image, Image.new("RGB", image.size, "white"), 0.65)
    fit_draw = ImageDraw.Draw(fit)
    for index, series in enumerate(scene.series, 1):
        mask = Image.open(BytesIO(parsed.artifacts[f"mask-{index}"])).convert("L")
        masks.paste(series.color_hex, mask=mask)
        p, q = series.pixel_endpoints
        fit_draw.line((p.x, p.y, q.x, q.y), fill=series.color_hex, width=4)

    xr, yr = result.sensitivity.x_range, result.sensitivity.y_range
    x, y = result.values.x, result.values.y
    if xr is None or yr is None or x is None or y is None:
        raise ValueError("missing intersection coordinate bounds")

    def px(value: float) -> float:
        return (value - xmap.b) / xmap.a

    def py(value: float) -> float:
        return (value - ymap.b) / ymap.a

    ax, ay = px(x), py(y)
    bounds = (px(xr[0]), py(yr[1]), px(xr[1]), py(yr[0]))
    fit_draw.rectangle(bounds, outline="#101b31", width=2)
    crop = fit.crop((round(ax) - 25, round(ay) - 25, round(ax) + 25, round(ay) + 25))
    crop_draw = ImageDraw.Draw(crop)
    crop_draw.ellipse((23, 23, 27, 27), fill="#101b31")
    inset = crop.resize((220, 220), Image.Resampling.NEAREST)
    fit.paste(inset, (image.width - 235, 10))
    fit_draw.rectangle((image.width - 235, 10, image.width - 15, 230), outline="#101b31", width=3)
    fit_draw.line((ax, ay, image.width - 235, 230), fill="#101b31", width=2)

    gap = 24
    width, height = image.size
    illustration = Image.new("RGB", (width * 2 + gap * 3, height * 2 + gap * 3), "#e3eaf0")
    for index, panel in enumerate((image, ocr, masks, fit)):
        illustration.paste(panel, (gap + (index % 2) * (width + gap), gap + (index // 2) * (height + gap)))
    illustration.save(output, dpi=(300, 300))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    build(cli.parse_args().output)

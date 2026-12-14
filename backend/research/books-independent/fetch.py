"""Prepare only the image inputs. No GraphVoice or scoring code is imported."""

import hashlib
import io
import json
import subprocess
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "generated" / HERE.name


def verify(data: bytes, digest: str, name: str) -> None:
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {name}")


def main() -> None:
    if OUT.exists():
        raise FileExistsError(f"Refusing to replace existing directory: {OUT}")
    items = json.loads((HERE / "spec.json").read_text(encoding="utf-8"))["items"]
    images = {}
    for item in items:
        name = item["filename"]
        if Path(name).name != name or name in images or not name.endswith(".png"):
            raise ValueError(name)
        url = item["source_url"]
        if not url.startswith("https://math.libretexts.org/@api/deki/files/"):
            raise ValueError(url)
        raw = subprocess.check_output(
            ["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "60", url]
        )
        verify(raw, item["source_sha256"], item["title"])
        with Image.open(io.BytesIO(raw)) as original:
            size = (original.width * 3, original.height * 3)
            rendered = original.convert("RGB").resize(size, Image.Resampling.LANCZOS)
        output = io.BytesIO()
        rendered.save(output, "PNG", compress_level=6)
        images[name] = output.getvalue()
        verify(images[name], item["input_sha256"], name)

    OUT.mkdir(parents=True, exist_ok=False)
    for name, data in images.items():
        with (OUT / name).open("xb") as stream:
            stream.write(data)
    print(f"Verified {len(images)} inputs in {OUT}")


if __name__ == "__main__":
    main()

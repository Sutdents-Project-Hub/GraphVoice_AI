"""Desktop-only binding to the packaged Tesseract library and English data."""

import csv
import hashlib
import io
import sys
from pathlib import Path

from PIL import Image

from .math_engine import QualityError


def data_path() -> Path:
    return Path(__file__).resolve().parents[1] / "models" / "eng.traineddata"


def version() -> tuple[str, str]:
    import tesserocr

    return tesserocr.tesseract_version().splitlines()[0], hashlib.sha256(data_path().read_bytes()).hexdigest()


def recognize(image: Image.Image, psm: int, alphabet: str) -> list[dict[str, str]]:
    import tesserocr

    # Each request gets fresh adaptive state, exactly like the CLI path.
    try:
        directory = data_path().parent
        native_path = "models" if sys.platform == "win32" and directory.parent == Path.cwd() else str(directory)
        with tesserocr.PyTessBaseAPI(path=native_path, lang="eng", psm=psm) as api:
            if not api.SetVariable("tessedit_char_whitelist", alphabet):
                raise QualityError("OCR_UNAVAILABLE")
            api.SetImage(image)
            if not api.Recognize(timeout=5000):
                raise QualityError("OCR_UNAVAILABLE")
            tsv = api.GetTSVText(0)
    except (RuntimeError, OSError) as exc:
        raise QualityError("OCR_UNAVAILABLE") from exc
    fields = "level page_num block_num par_num line_num word_num left top width height conf text"
    return list(csv.DictReader(io.StringIO(tsv), fieldnames=fields.split(), delimiter="\t"))

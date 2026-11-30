import json

import pytest
from matplotlib import font_manager

from scripts.generate_data_v2 import FONTS, generate

# The v2-v4 research charts are rendered with macOS system fonts (Arial, Verdana, ...).
# Containers without those fonts cannot reproduce the frozen pixels, so skip instead of
# silently substituting another font.
_missing_fonts = [
    name for name in FONTS
    if not any(entry.name == name for entry in font_manager.fontManager.ttflist)
]


@pytest.mark.skipif(bool(_missing_fonts), reason=f"研究產圖需要系統字型：{', '.join(_missing_fonts)}")
def test_v4_uses_v3_chart_distribution_and_distinct_identifiers(tmp_path):
    # The same development seed should reproduce geometry and pixels across
    # these two suites. Official data independence requires different seeds.
    v3, v4 = tmp_path / "v3", tmp_path / "v4"
    seed = 731
    for suite, folder in (("v3", v3), ("v4", v4)):
        result = generate(seed, "dev", folder, suite)
        assert (result["eligible"], result["rejected"], result["questions"]) == (16, 12, 60)
    old = json.loads((v3 / "manifest.json").read_text())["images"]
    new = json.loads((v4 / "manifest.json").read_text())["images"]
    assert len(old) == len(new) == 28
    for before, after in zip(old, new, strict=True):
        assert after["family_id"] == before["family_id"]
        assert after["image_sha256"] == before["image_sha256"]
        assert after["image_id"] == before["image_id"].replace("v3-", "v4-", 1)
        assert after["split"] == "dev-v4"

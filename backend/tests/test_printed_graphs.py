"""Pixel-level counterexamples. No textbook files or answer keys in the parser."""

import cv2
import numpy as np
import pytest

from app import vision as v
from app.config import DEFAULT_CONFIG
from app.math_engine import QualityError
from app.schemas import Box

BOX = Box(left=0, top=0, right=501, bottom=501)


def graph(marker=250):
    image = np.full((502, 502, 3), 255, dtype=np.uint8)
    cv2.line(image, (40, 40), (460, 460), (225, 0, 0), 2)
    cv2.line(image, (40, 460), (460, 40), (0, 0, 225), 2)
    cv2.circle(image, (250, 250), 5, (255, 255, 255), -1)
    if marker:
        cv2.circle(image, (marker, 250), 5, (0, 180, 0), -1)
    return image


def fit(image):
    return v._fit_lines(image, BOX, DEFAULT_CONFIG, large_ticks=True)


def test_lattice_preserves_lines_and_center_dot():
    im = graph()
    dots = (np.indices((502, 502)) % 10 == 0)
    colored = np.all(im == 255, axis=2)
    im[colored & dots.all(axis=0)] = (255, 170, 0)
    assert len(fit(im)) == 2
    cv2.line(im, (50, 390), (420, 160), (0, 180, 0), 2)
    with pytest.raises(QualityError, match="SERIES_AMBIGUOUS"):
        fit(im)


@pytest.mark.parametrize("marker", [None, 258, 246])
def test_missing_or_displaced_dot_cannot_repair_a_break(marker):
    with pytest.raises(QualityError, match="DISCONTINUOUS_SERIES"):
        fit(graph(marker))


def test_marker_does_not_hide_other_gaps():
    im = graph()
    im[70:84, 70:84] = 255
    with pytest.raises(QualityError, match="DISCONTINUOUS_SERIES"):
        fit(im)


def test_separate_steep_fit_requires_both_axes():
    crop = graph()[1:-1, 1:-1]
    mask = np.zeros(crop.shape[:2], np.uint8)
    cv2.line(mask, (180, 20), (270, 480), 1, 2)
    result = v._fit(mask.astype(bool), crop, BOX, 0, DEFAULT_CONFIG, allow_steep=True)
    assert result.count >= 50 and result.residual < 1
    for end in [(180, 480), (237, 480), (270, 190)]:
        mask.fill(0)
        cv2.line(mask, (180, 20), end, 1, 2)
        with pytest.raises(QualityError, match="LOW_SPAN"):
            v._fit(mask.astype(bool), crop, BOX, 0, DEFAULT_CONFIG, allow_steep=True)


def test_grid_requires_dark_ticks_and_regular_spacing():
    gray = np.full((700, 700), 255, np.uint8)
    for x in range(70, 631, 70):
        gray[:, x] = gray[x] = 190
    cr = v.CrossAxes(350, 350, 9)
    assert v._printed_grid(gray, cr) == cr
    for x in range(70, 631, 70):
        gray[341:360, x] = gray[x, 341:360] = 0
    result = v._printed_grid(gray, cr)
    assert len(result.grid_x) == len(result.grid_y) == 8
    gray[:, 70] = 255
    gray[:, 85] = 190
    assert v._printed_grid(gray, cr) == cr


def test_arrow_filter_preserves_kinks():
    im = graph()[1:-1, 1:-1]
    mask = np.zeros(im.shape[:2], np.uint8)
    cv2.line(mask, (10, 200), (480, 200), 1, 8)
    for x, direction in [(10, 1), (480, -1)]:
        base = x + 40 * direction
        cv2.fillConvexPoly(mask, np.array([[x, 200], [base, 186], [base, 214]]), 1)
    im[mask > 0] = (0, 31, 155)
    core = v._arrow_core(mask.astype(bool), im)
    assert 0 < core.sum() < mask.sum()
    assert v._fit(core, im, BOX, 0, DEFAULT_CONFIG).residual < 1
    cv2.line(mask, (230, 200), (250, 233), 1, 7)
    assert np.array_equal(v._arrow_core(mask.astype(bool), im), mask)


def ruled_image(extra_spine=False):
    image = np.full((700, 700, 3), 255, dtype=np.uint8)
    for x in range(70, 631, 70):
        image[70:631, x] = image[x, 70:631] = 128
        image[341:360, x] = image[x, 341:360] = 0
    image[350, 30:671] = image[30:671, 350] = 0
    if extra_spine:
        image[140, 70:631] = 0
    return image


def test_gray_rulings_require_unique_main_axes():
    _, style, cross = v._locate_frame(ruled_image(), DEFAULT_CONFIG)
    assert style == "cross" and cross.dark_grid and len(cross.grid_x) == 8
    with pytest.raises(QualityError):
        v._locate_frame(ruled_image(True), DEFAULT_CONFIG)


def test_paired_edges_reject_discontinuous_or_bent_data():
    crop = graph()[1:-1, 1:-1]
    mask = np.zeros(crop.shape[:2], np.uint8)
    cv2.line(mask, (10, 180), (480, 180), 1, 8)
    result = v._fit(mask.astype(bool), crop, BOX, 0, DEFAULT_CONFIG, paired_edges=True)
    assert result.error >= 1 and result.residual < 1
    mask[175:186, 80:300] = 0
    mask[175, 80:300] = 1
    mask[185, 80:300] = 1
    with pytest.raises(QualityError, match="DISCONTINUOUS_SERIES"):
        v._fit(mask.astype(bool), crop, BOX, 0, DEFAULT_CONFIG, paired_edges=True)


def test_conflicting_endpoint_letters_are_not_named_by_hue(monkeypatch):
    image = graph()
    cv2.rectangle(image, (470, 451), (487, 472), (225, 0, 0), 3)
    cv2.rectangle(image, (470, 31), (487, 52), (0, 0, 225), 3)
    monkeypatch.setattr(v, "_ocr", lambda *args: [{"text": "a", "conf": "95"}])
    with pytest.raises(QualityError, match="SERIES_AMBIGUOUS"):
        fit(image)


def test_narrow_digit_requires_colour_in_the_gap_and_keeps_minus():
    ink = np.full((45, 28), 255, dtype=np.uint8)
    ink[5:39, 15:18] = 0
    ink[19:22] = 255
    color = np.zeros_like(ink)
    assert np.array_equal(v._join_obscured_digit(ink, color), ink)
    color[19:22] = 120
    assert (v._join_obscured_digit(ink, color)[19:22, 15:18] == 0).all()
    ink[21:23, 2:10] = 0
    assert np.array_equal(v._join_obscured_digit(ink, color), ink)


def test_faint_minus_is_observed_only_where_darker_than_the_ruling():
    cross = v.CrossAxes(180, 180, 9)
    gray = np.full((360, 360), 255, np.uint8)
    gray[225:228] = 206
    gray[228] = 128
    gray[226:228, 65:80] = 165
    v._dense_ink(gray, cross, [])
    assert np.all(gray[226, 67:79] < 145)
    assert np.all(gray[225:229, 95:110] == 255)


@pytest.mark.parametrize("gap, ruling, bridge", [(2, 128, True), (2, 255, False), (3, 128, False)])
def test_dense_bar_joins_a_stem_only_across_a_thin_gray_ruling(gap, ruling, bridge):
    cross = v.CrossAxes(180, 180, 9)
    gray = np.full((360, 360), 255, np.uint8)
    gray[223] = 206
    gray[223, 60:80] = 160  # Faint horizontal stroke, visible against the grid.
    gray[224:224 + gap] = 128
    gray[224:224 + gap, 70:73] = ruling
    gray[224 + gap:240, 70:73] = 60
    v._dense_ink(gray, cross, [])
    assert np.all(gray[223, 60:80] < 145)
    assert np.all(gray[224:224 + gap, 60:70] == 255)  # No stem underneath.
    assert np.all((gray[224:224 + gap, 70:73] < 145) == bridge)


def test_dense_cut_does_not_split_an_outer_digit_or_move_for_a_sign():
    row = np.full((48, 90), 255, np.uint8)
    row[15:18, 30:47] = 0
    assert v._dense_boundary(row, 40) == 40
    row[6:36, 30:45] = 0
    assert v._dense_boundary(row, 40) == 45
    assert v._dense_boundary(row, 34) == 30


def test_disjoint_origin_ink_survives_neighbor_overlap():
    cross = v.CrossAxes(180, 180, 9)
    gray = np.full((360, 360), 255, np.uint8)
    gray[200:243, 133:136] = gray[205:208, 127:151] = 0
    gray[201:235, 158:162] = 0
    evidence = []
    v._dense_ink(gray, cross, evidence)
    assert len(evidence) == 1 and evidence[0].metadata["excluded"]
    assert np.all(gray[201:235, 158:162] == 0)
    assert not (gray[200:243, 133:136] < 145).any()


def test_missing_sign_does_not_license_inferring_a_negative_number():
    ticks = [v.Tick(pixel=p, value=n, evidence_id=str(p)) for p, n in [(10, 3), (50, -1), (90, 1)]]
    with pytest.raises(QualityError, match="NONLINEAR_AXIS"):
        v.calibrate(ticks, (10, 90), "x")


def test_color_near_a_label_alone_is_not_occlusion():
    ink = np.full((22, 24), 255, np.uint8)
    ink[4:14, 8:14] = 0
    color = np.zeros_like(ink)
    color[:, 6:8] = 220
    assert not v._covered_label(ink, color)
    color[:, 10:13] = 220
    ink[:, 10:13] = 255
    assert v._covered_label(ink, color)


@pytest.mark.parametrize("second, accepted", [("7", True), ("2", False)])
def test_large_glyph_retry_requires_agreement_and_counts_once(monkeypatch, second, accepted):
    readings = iter([("-", 0), ("7", 95), (second, 95)])
    monkeypatch.setattr(v, "_read_digits", lambda _: next(readings))
    ink = np.full((40, 36), 255, np.uint8)
    ink[5:35, 12:25] = 0
    ink[17:19, 1] = 158
    result = v._local_number(ink, 80, 40)
    if accepted:
        assert result and result[1] == 7 and result[2].left == 92
    else:
        assert result is None


def test_steep_stroke_gap_still_requires_a_centered_dot():
    mask = np.zeros((500, 500), np.uint8)
    cv2.line(mask, (160, 10), (320, 490), 1, 3)
    mask[:, 238:243] = 0
    fit = v._fit(mask.astype(bool), graph()[1:-1, 1:-1], BOX, 0, DEFAULT_CONFIG, allow_steep=True)
    aligned = Box(left=232, right=254, top=240, bottom=262)
    offset = Box(left=236, right=258, top=240, bottom=262)
    assert len(v._check_continuity(fit, fit, BOX, None, dots=(aligned,))) == 1
    with pytest.raises(QualityError, match="DISCONTINUOUS_SERIES"):
        v._check_continuity(fit, fit, BOX, None, dots=(offset,))


def test_text_row_requires_equal_sign_or_brackets_and_a_long_stroke():
    mask = np.zeros((300, 500), np.uint8)
    mask[198:203, 25:475] = 1
    for x in (30, 80, 210):
        mask[40:74, x:x+8] = 1
    mask[50:54, 130:158] = 1
    assert v._equation_stroke(mask.astype(bool)) is None
    mask[61:65, 130:158] = 1
    shaft = v._equation_stroke(mask.astype(bool))
    assert shaft is not None and not shaft[:100].any() and np.array_equal(shaft[100:], mask[100:])
    mask[121:130, 75:105] = 1
    assert v._equation_stroke(mask.astype(bool)) is None


def test_high_minus_requires_a_separate_horizontal_stroke():
    label = np.full((40, 54), 255, np.uint8)
    label[6:10, :20] = 0
    label[:, 28:] = 0
    assert v._minus_end(label) == 28
    label[:10, :20] = 0
    assert v._minus_end(label) == 0


def test_long_gap_must_be_covered_by_color_along_the_whole_spine():
    line = np.ones((1, 100), np.uint8)
    line[:, 40:60] = 0
    color = np.zeros_like(line)
    color[:, 40:60] = 1
    assert v._bridge_cross_gaps(line, color).all()
    color[:, 50] = 0
    assert not v._bridge_cross_gaps(line, color)[0, 50]

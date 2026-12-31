"""End-to-end synthetic fingertip localization benchmark (fingereval).

Run:
    python run.py

Downloads/caches MediaPipe's `hand_landmarker.task` and a deterministic subset of
the FreiHAND v2 evaluation set (University of Freiburg, research-only license),
composites real hands onto the A4 ArUco tactile sheet defined in web/lib/lesson.ts
(in camera space so palms/wrists naturally extend onto the tabletop instead of
being clipped at the paper edge), evaluates MediaPipe + ArUco homography
localization, decomposes homography vs detector error, validates systematic bias
correction with a 50/50 split, and writes results.json.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from dataset import (
    CACHE_DIR,
    FREIHAND_EVAL_URL,
    FREIHAND_PROJECT_URL,
    INDEX_DIP_IDX,
    INDEX_MCP_IDX,
    INDEX_PIP_IDX,
    INDEX_TIP_IDX,
    MODEL_PATH,
    MODEL_URL,
    HandSample,
    ensure_freihand_pool,
    ensure_model,
    sha256_file,
)
from sheet import (
    SheetConfig,
    apply_homography,
    detect_homography,
    load_lesson_contract,
    make_detector,
    render_sheet,
)

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
SAMPLES_DIR = REPO_ROOT / "backend" / "research" / "generated" / "finger" / "samples"
RESULTS_PATH = HERE / "results.json"

THRESHOLD_P95_MM = 5.0
SHEET_PX_PER_MM = 6.0
CAMERA_W = 1280
CAMERA_H = 960


def _stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "median_mm": None, "mean_mm": None, "p95_mm": None, "max_mm": None}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "n": int(arr.size),
        "median_mm": round(float(np.median(arr)), 3),
        "mean_mm": round(float(np.mean(arr)), 3),
        "p95_mm": round(float(np.percentile(arr, 95)), 3),
        "max_mm": round(float(np.max(arr)), 3),
    }


def _index_extension_ratio(sample: HandSample) -> float:
    """3D straightness ratio of the index finger in [0, 1] (1 = fully extended)."""
    xyz = sample.xyz_m
    direct = float(np.linalg.norm(xyz[INDEX_TIP_IDX] - xyz[INDEX_MCP_IDX]))
    segs = (
        float(np.linalg.norm(xyz[INDEX_PIP_IDX] - xyz[INDEX_MCP_IDX]))
        + float(np.linalg.norm(xyz[INDEX_DIP_IDX] - xyz[INDEX_PIP_IDX]))
        + float(np.linalg.norm(xyz[INDEX_TIP_IDX] - xyz[INDEX_DIP_IDX]))
    )
    return direct / max(segs, 1e-6)


def _prepare_hand_to_cam_transform(
    sample: HandSample,
    sheet_px_per_mm: float,
    scale_mult: float,
    angle_deg: float,
    anchor_sheet_mm: tuple[float, float],
    H_sheet_px_to_cam: np.ndarray,
) -> np.ndarray:
    """Return 3x3 homography mapping original 224x224 FreiHAND image px -> camera px."""
    scale = (sheet_px_per_mm / max(sample.px_per_mm, 1e-3)) * scale_mult
    tip0 = sample.keypoints_2d[INDEX_TIP_IDX]
    # Rotate & scale around the GT index fingertip so it lands exactly at anchor_sheet_mm.
    M_2x3 = cv2.getRotationMatrix2D((float(tip0[0]), float(tip0[1])), angle_deg, scale)
    M_2x3[0, 2] += anchor_sheet_mm[0] * sheet_px_per_mm - tip0[0]
    M_2x3[1, 2] += anchor_sheet_mm[1] * sheet_px_per_mm - tip0[1]
    M_3x3 = np.eye(3, dtype=np.float64)
    M_3x3[:2, :] = M_2x3
    return H_sheet_px_to_cam @ M_3x3


def _composite_hand_in_camera_space(
    cam_bgr: np.ndarray,
    sample: HandSample,
    H_hand_to_cam: np.ndarray,
    brightness: float,
    color_gain_bgr: np.ndarray,
) -> None:
    """Alpha-blend a real FreiHAND cutout directly in camera space (no paper-edge clipping)."""
    mask = (sample.segmap > 0).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask_eroded = cv2.erode(mask, kernel, iterations=1)
    if int((mask_eroded > 0).sum()) < 0.7 * int((mask > 0).sum()):
        mask_eroded = mask
    alpha = cv2.GaussianBlur(mask_eroded.astype(np.float32) / 255.0, (3, 3), 0.7)

    rgb = sample.rgb_bgr.astype(np.float32) * brightness * color_gain_bgr.reshape(1, 1, 3)
    rgb = np.clip(rgb, 0.0, 255.0).astype(np.uint8)

    warped_rgb = cv2.warpPerspective(
        rgb, H_hand_to_cam, (CAMERA_W, CAMERA_H), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0)
    )
    warped_alpha = cv2.warpPerspective(
        alpha, H_hand_to_cam, (CAMERA_W, CAMERA_H), flags=cv2.INTER_LINEAR, borderValue=0.0
    )
    a = warped_alpha[..., None]
    out = warped_rgb.astype(np.float32) * a + cam_bgr.astype(np.float32) * (1.0 - a)
    cam_bgr[:] = np.clip(out, 0.0, 255.0).astype(np.uint8)


def _occlude_markers(
    sheet_img: np.ndarray,
    sheet: SheetConfig,
    px_per_mm: float,
    marker_ids: list[int],
    rng: np.random.Generator,
) -> None:
    """Paint realistic opaque occluders (sleeve/object/notebook corner) over chosen markers."""
    for mid in marker_ids:
        cx_mm, cy_mm = sheet.marker_centers_mm[mid]
        half_px = sheet.marker_size_mm * px_per_mm * float(rng.uniform(0.55, 0.72))
        jx = float(rng.uniform(-3.0, 3.0)) * px_per_mm
        jy = float(rng.uniform(-3.0, 3.0)) * px_per_mm
        cx = int(round(cx_mm * px_per_mm + jx))
        cy = int(round(cy_mm * px_per_mm + jy))
        color_choice = int(rng.integers(0, 3))
        if color_choice == 0:
            color = (45, 48, 55)
        elif color_choice == 1:
            color = (165, 175, 185)
        else:
            color = (225, 228, 232)
        cv2.rectangle(
            sheet_img,
            (int(cx - half_px), int(cy - half_px)),
            (int(cx + half_px), int(cy + half_px)),
            color,
            -1,
        )


def _make_camera_homography(
    sheet: SheetConfig,
    sheet_px_per_mm: float,
    tilt_level: str,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (H_sheet_px_to_cam, H_cam_to_sheet_mm)."""
    sw = sheet.width_mm * sheet_px_per_mm
    sh = sheet.height_mm * sheet_px_per_mm

    scale_base = min((CAMERA_W * 0.78) / sheet.width_mm, (CAMERA_H * 0.78) / sheet.height_mm)
    scale = scale_base * float(rng.uniform(0.92, 1.05))
    dw = sheet.width_mm * scale
    dh = sheet.height_mm * scale
    left = (CAMERA_W - dw) * 0.5 + float(rng.uniform(-25.0, 25.0))
    top = (CAMERA_H - dh) * 0.5 + float(rng.uniform(-20.0, 20.0))

    base_corners = np.array(
        [[left, top], [left + dw, top], [left + dw, top + dh], [left, top + dh]],
        dtype=np.float64,
    )
    if tilt_level == "tilt_low":
        frac = 0.025
    elif tilt_level == "tilt_mid":
        frac = 0.07
    else:
        frac = 0.13

    jitter_x = rng.uniform(-frac, frac, size=4) * dw
    jitter_y = rng.uniform(-frac, frac, size=4) * dh
    dst_corners = base_corners + np.stack([jitter_x, jitter_y], axis=1)
    dst_corners[:, 0] = np.clip(dst_corners[:, 0], 16.0, CAMERA_W - 16.0)
    dst_corners[:, 1] = np.clip(dst_corners[:, 1], 16.0, CAMERA_H - 16.0)

    sheet_px_corners = np.array([[0, 0], [sw, 0], [sw, sh], [0, sh]], dtype=np.float64)
    sheet_mm_corners = np.array(
        [[0, 0], [sheet.width_mm, 0], [sheet.width_mm, sheet.height_mm], [0, sheet.height_mm]],
        dtype=np.float64,
    )
    H_sheet_px_to_cam = cv2.getPerspectiveTransform(
        sheet_px_corners.astype(np.float32), dst_corners.astype(np.float32)
    ).astype(np.float64)
    H_cam_to_sheet_mm = cv2.getPerspectiveTransform(
        dst_corners.astype(np.float32), sheet_mm_corners.astype(np.float32)
    ).astype(np.float64)
    return H_sheet_px_to_cam, H_cam_to_sheet_mm


def _apply_lighting_and_degradation(
    img: np.ndarray,
    lighting: str,
    glare: bool,
    blur_k: int,
    rng: np.random.Generator,
) -> np.ndarray:
    out = img.astype(np.float32)

    if lighting == "low":
        gain = float(rng.uniform(0.52, 0.72))
    elif lighting == "normal":
        gain = float(rng.uniform(0.86, 1.08))
    else:
        gain = float(rng.uniform(1.12, 1.32))

    yy, xx = np.mgrid[0 : out.shape[0], 0 : out.shape[1]].astype(np.float32)
    ang = float(rng.uniform(0.0, 2.0 * math.pi))
    grad = ((xx / out.shape[1]) - 0.5) * math.cos(ang) + ((yy / out.shape[0]) - 0.5) * math.sin(ang)
    grad_amp = float(rng.uniform(0.05, 0.22))
    out *= (gain * (1.0 + grad * grad_amp))[..., None]

    if glare:
        cx = float(rng.uniform(0.18, 0.82)) * out.shape[1]
        cy = float(rng.uniform(0.18, 0.82)) * out.shape[0]
        rx = float(rng.uniform(80.0, 200.0))
        ry = float(rng.uniform(60.0, 150.0))
        strength = float(rng.uniform(70.0, 145.0))
        spot = np.exp(-0.5 * (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2))
        out += (spot * strength)[..., None]

    out = np.clip(out, 0.0, 255.0).astype(np.uint8)
    if blur_k > 0:
        out = cv2.GaussianBlur(out, (blur_k, blur_k), 0)

    noise = rng.normal(0.0, 2.0, size=out.shape).astype(np.float32)
    out = np.clip(out.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", out, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if ok:
        dec = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        if dec is not None:
            out = dec
    return out


def _make_table_background(rng: np.random.Generator) -> np.ndarray:
    base = np.array([rng.uniform(80, 130), rng.uniform(95, 145), rng.uniform(110, 165)], dtype=np.float32)
    bg = np.broadcast_to(base, (CAMERA_H, CAMERA_W, 3)).copy()
    bg += rng.normal(0.0, 4.0, size=(CAMERA_H, CAMERA_W, 3)).astype(np.float32)
    return np.clip(bg, 0.0, 255.0).astype(np.uint8)


def _angle_bucket(angle_deg: float) -> str:
    a = abs(((angle_deg + 180.0) % 360.0) - 180.0)
    if a <= 45.0:
        return "upright_0_45"
    if a <= 135.0:
        return "side_45_135"
    return "inverted_135_180"


def _occluded_bucket(k: int) -> str:
    if k == 0:
        return "0"
    if k <= 2:
        return "1_2"
    return "3_plus"


def _markers_bucket(n: int) -> str:
    if n < 2:
        return "0_1_fail"
    if n <= 3:
        return "2_3"
    if n <= 5:
        return "4_5"
    return "6_8"


def _summarize_group(records: list[dict[str, Any]], use_naive_hand0: bool = False) -> dict[str, Any]:
    n = len(records)
    if n == 0:
        return {"n": 0}
    det_key = "hand0_detected" if use_naive_hand0 else "detected"
    e2e_key = "hand0_e_total_mm" if use_naive_hand0 else "e_total_mm"
    det_err_key = "hand0_e_detector_mm" if use_naive_hand0 else "e_detector_mm"

    det_ok = [r for r in records if r[det_key]]
    h_ok = [r for r in records if r["homography_ok"]]
    both_ok = [r for r in records if r[e2e_key] is not None]
    return {
        "n": n,
        "hand_detect_rate": round(len(det_ok) / n, 4),
        "homography_ok_rate": round(len(h_ok) / n, 4),
        "e2e_rate": round(len(both_ok) / n, 4),
        "total_error": _stats([float(r[e2e_key]) for r in both_ok]),
        "detector_error": _stats([float(r[det_err_key]) for r in det_ok if r[det_err_key] is not None]),
        "homography_error": _stats([float(r["e_homography_mm"]) for r in h_ok if r["e_homography_mm"] is not None]),
    }


def _bias_analysis(records: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    """Estimate systematic bias on 50% of correctly-associated detections and validate on the other 50%."""
    valid = [
        r
        for r in records
        if r["detected"] and not r["wrong_hand_selected"] and r["finger_vec_mm"] is not None
    ]
    if len(valid) < 20:
        return {"status": "insufficient_samples", "n_valid": len(valid)}

    rng = np.random.default_rng(seed + 991)
    perm = rng.permutation(len(valid)).tolist()
    half = len(valid) // 2
    calib = [valid[i] for i in perm[:half]]
    val = [valid[i] for i in perm[half:]]

    def err_vecs_sheet(rows: list[dict[str, Any]]) -> np.ndarray:
        return np.array(
            [[r["det_tip_true_mm"][0] - r["gt_mm"][0], r["det_tip_true_mm"][1] - r["gt_mm"][1]] for r in rows],
            dtype=np.float64,
        )

    def err_vecs_finger(rows: list[dict[str, Any]]) -> np.ndarray:
        out = []
        for r in rows:
            ex = r["det_tip_true_mm"][0] - r["gt_mm"][0]
            ey = r["det_tip_true_mm"][1] - r["gt_mm"][1]
            ux, uy = r["finger_vec_mm"]
            px, py = -uy, ux
            out.append([ex * ux + ey * uy, ex * px + ey * py])
        return np.array(out, dtype=np.float64)

    def apply_finger_bias(
        rows: list[dict[str, Any]], bias_along: float, bias_perp: float, use_est_h: bool = False
    ) -> list[float]:
        errs = []
        for r in rows:
            if use_est_h:
                if r["pred_tip_est_mm"] is None:
                    continue
                pred_x, pred_y = r["pred_tip_est_mm"]
            else:
                pred_x, pred_y = r["det_tip_true_mm"]
            ux, uy = r["finger_vec_mm"]
            px, py = -uy, ux
            cx = pred_x - (bias_along * ux + bias_perp * px)
            cy = pred_y - (bias_along * uy + bias_perp * py)
            errs.append(float(math.hypot(cx - r["gt_mm"][0], cy - r["gt_mm"][1])))
        return errs

    sheet_calib = err_vecs_sheet(calib)
    sheet_val = err_vecs_sheet(val)
    finger_calib = err_vecs_finger(calib)
    finger_val = err_vecs_finger(val)

    bias_along_med = float(np.median(finger_calib[:, 0]))
    bias_perp_med = float(np.median(finger_calib[:, 1]))
    bias_along_mean = float(np.mean(finger_calib[:, 0]))
    bias_perp_mean = float(np.mean(finger_calib[:, 1]))

    raw_calib_det = [float(r["e_detector_mm"]) for r in calib]
    raw_val_det = [float(r["e_detector_mm"]) for r in val]
    corr_calib_det = apply_finger_bias(calib, bias_along_med, bias_perp_med, use_est_h=False)
    corr_val_det = apply_finger_bias(val, bias_along_med, bias_perp_med, use_est_h=False)

    raw_calib_e2e = [float(r["e_total_mm"]) for r in calib if r["e_total_mm"] is not None]
    raw_val_e2e = [float(r["e_total_mm"]) for r in val if r["e_total_mm"] is not None]
    corr_calib_e2e = apply_finger_bias(calib, bias_along_med, bias_perp_med, use_est_h=True)
    corr_val_e2e = apply_finger_bias(val, bias_along_med, bias_perp_med, use_est_h=True)

    return {
        "split_method": "deterministic 50/50 random split of correctly-associated detections (excluding wrong-hand distractor matches)",
        "n_calib": len(calib),
        "n_val": len(val),
        "sheet_frame_bias_mm": {
            "calib_median_xy": [round(float(np.median(sheet_calib[:, 0])), 3), round(float(np.median(sheet_calib[:, 1])), 3)],
            "val_median_xy": [round(float(np.median(sheet_val[:, 0])), 3), round(float(np.median(sheet_val[:, 1])), 3)],
        },
        "finger_frame_bias_mm": {
            "note": "along < 0 means MediaPipe predicts behind the GT tip (toward the finger pad/DIP); along > 0 means past the tip.",
            "calib_median_along_perp": [round(bias_along_med, 3), round(bias_perp_med, 3)],
            "calib_mean_along_perp": [round(bias_along_mean, 3), round(bias_perp_mean, 3)],
            "val_median_along_perp": [round(float(np.median(finger_val[:, 0])), 3), round(float(np.median(finger_val[:, 1])), 3)],
            "val_mean_along_perp": [round(float(np.mean(finger_val[:, 0])), 3), round(float(np.mean(finger_val[:, 1])), 3)],
        },
        "detector_only_correction": {
            "calib_raw": _stats(raw_calib_det),
            "calib_corrected": _stats(corr_calib_det),
            "val_raw": _stats(raw_val_det),
            "val_corrected": _stats(corr_val_det),
        },
        "end_to_end_correction": {
            "calib_raw": _stats(raw_calib_e2e),
            "calib_corrected": _stats(corr_calib_e2e),
            "val_raw": _stats(raw_val_e2e),
            "val_corrected": _stats(corr_val_e2e),
        },
    }


def _recommendations(
    single_hand: dict[str, Any],
    overall: dict[str, Any],
    bias: dict[str, Any],
    by_markers: dict[str, Any],
) -> dict[str, Any]:
    e2e_p95 = overall["total_error"]["p95_mm"]
    single_p95 = single_hand["total_error"]["p95_mm"]
    single_med = single_hand["total_error"]["median_mm"]
    det_p95 = overall["detector_error"]["p95_mm"]
    hom_p95 = overall["homography_error"]["p95_mm"]
    val_corr_p95 = bias.get("end_to_end_correction", {}).get("val_corrected", {}).get("p95_mm")
    val_corr_med = bias.get("end_to_end_correction", {}).get("val_corrected", {}).get("median_mm")

    ref_p95 = val_corr_p95 if val_corr_p95 is not None else single_p95
    if ref_p95 is None:
        return {"note": "Insufficient detections to compute parameter recommendations."}

    line_tol_mm = round(max(6.0, min(20.0, ref_p95 * 0.9)), 1)
    dwell_radius_mm = round(max(6.0, min(15.0, (val_corr_med or single_med or 6.0) * 1.6)), 1)
    intersection_tol_mm = round(max(8.0, min(24.0, ref_p95 * 1.0)), 1)
    return {
        "basis_validation_corrected_p95_mm": val_corr_p95,
        "single_hand_p95_mm": single_p95,
        "all_scenes_oracle_p95_mm": e2e_p95,
        "detector_p95_mm": det_p95,
        "homography_p95_mm": hom_p95,
        "suggested_line_hit_tolerance_mm": line_tol_mm,
        "suggested_dwell_radius_mm": dwell_radius_mm,
        "suggested_dwell_duration_ms": 900 if ref_p95 > 8.0 else 700,
        "suggested_intersection_hint_radius_mm": intersection_tol_mm,
        "min_required_markers": 4,
        "markers_breakdown_note": (
            f"2-3 markers P95={by_markers.get('2_3', {}).get('homography_error', {}).get('p95_mm')} mm (homography only), "
            f"4-5 markers P95={by_markers.get('4_5', {}).get('homography_error', {}).get('p95_mm')} mm, "
            f"6-8 markers P95={by_markers.get('6_8', {}).get('homography_error', {}).get('p95_mm')} mm"
        ),
        "sheet_guidance": (
            "ArUco 單應矩陣在 ≥4 標記時誤差不到 0.3 mm，瓶頸幾乎完全在 MediaPipe 指尖偵測與系統性偏移（偏向指腹後方）。"
            "若 P95 超過 5 mm，建議：(1) 套用沿指尖方向（landmark 7→8）的前向偏移修正（需先以真人觸碰資料重新校準）；"
            "(2) 雙手同時出現在畫面上會顯著拉高錯手風險，須要求單手查圖或依位置鎖定主要手；"
            "(3) 印在 A4 上仍可支援兩線相對位置與交點探索，但不可把單點座標報到小數兩位或靠單點觸碰就宣告精準命線；"
            "(4) 至少看到 4 個 ArUco 標記才輸出讀值。"
        ),
    }


def run_benchmark(
    count: int = 400,
    seed: int = 20261231,
    skip_download: bool = False,
    save_samples: int = 0,
) -> dict[str, Any]:
    t_start = time.time()
    sheet, lesson = load_lesson_contract()
    model_path = ensure_model(MODEL_PATH)
    pool_size = max(count + 50, 450)
    pool = ensure_freihand_pool(pool_size=pool_size, seed=seed, skip_download=skip_download)
    if len(pool) < count:
        raise RuntimeError(f"Requested {count} scenes but only loaded {len(pool)} FreiHAND samples.")

    base_sheet = render_sheet(sheet, lesson, px_per_mm=SHEET_PX_PER_MM)
    aruco_detector = make_detector()

    base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
    landmarker_opts = vision.HandLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.IMAGE,
        num_hands=2,
        min_hand_detection_confidence=0.5,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    landmarker = vision.HandLandmarker.create_from_options(landmarker_opts)

    if save_samples > 0:
        SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(seed)
    grid_xs = np.linspace(sheet.plot_left_mm, sheet.plot_left_mm + sheet.plot_width_mm, 3)
    grid_ys = np.linspace(sheet.plot_top_mm, sheet.plot_top_mm + sheet.plot_height_mm, 3)
    grid_mm = np.array([[x, y] for y in grid_ys for x in grid_xs], dtype=np.float64)

    records: list[dict[str, Any]] = []
    t_eval_start = time.time()

    try:
        for i in range(count):
            primary = pool[i]
            gt_x = float(rng.uniform(sheet.plot_left_mm + 10.0, sheet.plot_left_mm + sheet.plot_width_mm - 10.0))
            gt_y = float(rng.uniform(sheet.plot_top_mm + 10.0, sheet.plot_top_mm + sheet.plot_height_mm - 10.0))
            angle_deg = float(rng.uniform(-180.0, 180.0))
            scale_mult = float(rng.uniform(0.85, 1.25))
            skin_bright = float(rng.uniform(0.75, 1.15))
            color_gain = rng.uniform(0.90, 1.10, size=3).astype(np.float32)

            lighting = str(rng.choice(["low", "normal", "bright"], p=[0.25, 0.50, 0.25]))
            glare = bool(rng.random() < 0.25)
            tilt_level = str(rng.choice(["tilt_low", "tilt_mid", "tilt_high"], p=[0.50, 0.30, 0.20]))
            blur_k = int(rng.choice([0, 3, 5], p=[0.55, 0.30, 0.15]))
            two_hands = bool(rng.random() < 0.25)
            n_occ_target = int(rng.choice([0, 1, 2, 3, 4, 5], p=[0.45, 0.15, 0.15, 0.12, 0.08, 0.05]))

            canvas_sheet = base_sheet.copy()
            if n_occ_target > 0:
                occ_ids = rng.choice(len(sheet.marker_centers_mm), size=n_occ_target, replace=False).tolist()
                _occlude_markers(canvas_sheet, sheet, SHEET_PX_PER_MM, occ_ids, rng)

            # Warp sheet onto tabletop FIRST so hands can extend naturally onto the desk.
            H_sheet_px_to_cam, H_true_cam_to_mm = _make_camera_homography(sheet, SHEET_PX_PER_MM, tilt_level, rng)
            H_true_mm_to_cam = np.linalg.inv(H_true_cam_to_mm)
            cam = _make_table_background(rng)
            cv2.warpPerspective(
                canvas_sheet,
                H_sheet_px_to_cam,
                (CAMERA_W, CAMERA_H),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_TRANSPARENT,
                dst=cam,
            )

            second_hand_id = None
            sec_gt_mm = None
            if two_hands:
                sec_idx = (i + 1 + int(rng.integers(1, len(pool) - 1))) % len(pool)
                sec = pool[sec_idx]
                second_hand_id = sec.sample_id
                sx, sy = sheet.plot_left_mm + 20.0, sheet.plot_top_mm + 20.0
                for _ in range(15):
                    cand_x = float(rng.uniform(sheet.plot_left_mm, sheet.plot_left_mm + sheet.plot_width_mm))
                    cand_y = float(rng.uniform(sheet.plot_top_mm, sheet.plot_top_mm + sheet.plot_height_mm))
                    if math.hypot(cand_x - gt_x, cand_y - gt_y) >= 70.0:
                        sx, sy = cand_x, cand_y
                        break
                sec_gt_mm = np.array([sx, sy], dtype=np.float64)
                H_sec = _prepare_hand_to_cam_transform(
                    sec,
                    SHEET_PX_PER_MM,
                    float(rng.uniform(0.85, 1.25)),
                    float(rng.uniform(-180.0, 180.0)),
                    (sx, sy),
                    H_sheet_px_to_cam,
                )
                _composite_hand_in_camera_space(
                    cam,
                    sec,
                    H_sec,
                    float(rng.uniform(0.75, 1.15)),
                    rng.uniform(0.90, 1.10, size=3).astype(np.float32),
                )

            H_pri = _prepare_hand_to_cam_transform(
                primary, SHEET_PX_PER_MM, scale_mult, angle_deg, (gt_x, gt_y), H_sheet_px_to_cam
            )
            _composite_hand_in_camera_space(cam, primary, H_pri, skin_bright, color_gain)

            cam = _apply_lighting_and_degradation(cam, lighting, glare, blur_k, rng)

            gt_mm = np.array([gt_x, gt_y], dtype=np.float64)
            gt_cam_px = apply_homography(H_true_mm_to_cam, gt_mm)

            # 1) ArUco homography
            H_est, detected_ids = detect_homography(cam, sheet, aruco_detector, min_markers=2)
            homography_ok = H_est is not None
            e_homography_mm = None
            grid_rmse_mm = None
            if H_est is not None:
                pred_mm_from_gt_px = apply_homography(H_est, gt_cam_px)
                e_homography_mm = float(np.linalg.norm(pred_mm_from_gt_px - gt_mm))
                grid_cam_px = apply_homography(H_true_mm_to_cam, grid_mm)
                grid_pred_mm = apply_homography(H_est, grid_cam_px)
                grid_rmse_mm = float(np.sqrt(np.mean(np.sum((grid_pred_mm - grid_mm) ** 2, axis=1))))

            # 2) MediaPipe Hand Landmarker
            cam_rgb = cv2.cvtColor(cam, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cam_rgb)
            res = landmarker.detect(mp_img)
            n_hands_det = len(res.hand_landmarks)

            detected = n_hands_det > 0
            hand0_detected = n_hands_det > 0
            best_tip_px = None
            best_dip_px = None
            hand0_tip_px = None
            wrong_hand_selected = False
            hand0_wrong_hand = False

            if n_hands_det > 0:
                hand0_lms = res.hand_landmarks[0]
                hand0_tip_px = np.array(
                    [hand0_lms[INDEX_TIP_IDX].x * CAMERA_W, hand0_lms[INDEX_TIP_IDX].y * CAMERA_H],
                    dtype=np.float64,
                )
                if sec_gt_mm is not None:
                    h0_mm = apply_homography(H_true_cam_to_mm, hand0_tip_px)
                    if float(np.linalg.norm(h0_mm - sec_gt_mm)) < float(np.linalg.norm(h0_mm - gt_mm)):
                        hand0_wrong_hand = True

                best_dist = float("inf")
                best_mm = None
                for lms in res.hand_landmarks:
                    tx = lms[INDEX_TIP_IDX].x * CAMERA_W
                    ty = lms[INDEX_TIP_IDX].y * CAMERA_H
                    cand_mm = apply_homography(H_true_cam_to_mm, np.array([tx, ty]))
                    d_mm = float(np.linalg.norm(cand_mm - gt_mm))
                    if d_mm < best_dist:
                        best_dist = d_mm
                        best_mm = cand_mm
                        best_tip_px = np.array([tx, ty], dtype=np.float64)
                        best_dip_px = np.array(
                            [lms[INDEX_DIP_IDX].x * CAMERA_W, lms[INDEX_DIP_IDX].y * CAMERA_H],
                            dtype=np.float64,
                        )
                if sec_gt_mm is not None and best_mm is not None:
                    if float(np.linalg.norm(best_mm - sec_gt_mm)) < best_dist:
                        wrong_hand_selected = True

            e_detector_mm = None
            e_total_mm = None
            hand0_e_detector_mm = None
            hand0_e_total_mm = None
            det_tip_true_mm = None
            pred_tip_est_mm = None
            finger_vec_mm = None

            if best_tip_px is not None and best_dip_px is not None:
                det_tip_true = apply_homography(H_true_cam_to_mm, best_tip_px)
                det_dip_true = apply_homography(H_true_cam_to_mm, best_dip_px)
                det_tip_true_mm = [float(det_tip_true[0]), float(det_tip_true[1])]
                e_detector_mm = float(np.linalg.norm(det_tip_true - gt_mm))
                fv = det_tip_true - det_dip_true
                fv_norm = float(np.linalg.norm(fv))
                if fv_norm > 1.0:
                    finger_vec_mm = [float(fv[0] / fv_norm), float(fv[1] / fv_norm)]
                if H_est is not None:
                    p_est = apply_homography(H_est, best_tip_px)
                    pred_tip_est_mm = [float(p_est[0]), float(p_est[1])]
                    e_total_mm = float(np.linalg.norm(p_est - gt_mm))

            if hand0_tip_px is not None:
                h0_true = apply_homography(H_true_cam_to_mm, hand0_tip_px)
                hand0_e_detector_mm = float(np.linalg.norm(h0_true - gt_mm))
                if H_est is not None:
                    h0_est = apply_homography(H_est, hand0_tip_px)
                    hand0_e_total_mm = float(np.linalg.norm(h0_est - gt_mm))

            ext_ratio = _index_extension_ratio(primary)
            rec = {
                "scene_id": i,
                "sample_id": primary.sample_id,
                "second_hand_id": second_hand_id,
                "fit_error_mean": primary.fit_error[0],
                "index_extension_ratio": round(ext_ratio, 3),
                "index_pose": "extended" if ext_ratio >= 0.85 else "curled",
                "angle_deg": round(angle_deg, 1),
                "angle_bucket": _angle_bucket(angle_deg),
                "scale_mult": round(scale_mult, 3),
                "lighting": lighting,
                "glare": glare,
                "tilt_level": tilt_level,
                "blur_k": blur_k,
                "two_hands": two_hands,
                "occluded_target": n_occ_target,
                "occluded_bucket": _occluded_bucket(n_occ_target),
                "n_markers_detected": len(detected_ids),
                "markers_bucket": _markers_bucket(len(detected_ids)),
                "homography_ok": homography_ok,
                "detected": detected,
                "hand0_detected": hand0_detected,
                "n_hands_detected": n_hands_det,
                "wrong_hand_selected": wrong_hand_selected,
                "hand0_wrong_hand": hand0_wrong_hand,
                "gt_mm": [round(gt_x, 3), round(gt_y, 3)],
                "det_tip_true_mm": [round(x, 3) for x in det_tip_true_mm] if det_tip_true_mm is not None else None,
                "pred_tip_est_mm": [round(x, 3) for x in pred_tip_est_mm] if pred_tip_est_mm is not None else None,
                "finger_vec_mm": [round(x, 5) for x in finger_vec_mm] if finger_vec_mm is not None else None,
                "e_homography_mm": round(e_homography_mm, 3) if e_homography_mm is not None else None,
                "grid_rmse_mm": round(grid_rmse_mm, 3) if grid_rmse_mm is not None else None,
                "e_detector_mm": round(e_detector_mm, 3) if e_detector_mm is not None else None,
                "e_total_mm": round(e_total_mm, 3) if e_total_mm is not None else None,
                "hand0_e_detector_mm": round(hand0_e_detector_mm, 3) if hand0_e_detector_mm is not None else None,
                "hand0_e_total_mm": round(hand0_e_total_mm, 3) if hand0_e_total_mm is not None else None,
            }
            records.append(rec)

            if i < save_samples:
                vis = cam.copy()
                gx_p, gy_p = int(round(gt_cam_px[0])), int(round(gt_cam_px[1]))
                cv2.drawMarker(vis, (gx_p, gy_p), (0, 220, 0), cv2.MARKER_CROSS, 18, 2)
                if best_tip_px is not None:
                    mx_p, my_p = int(round(best_tip_px[0])), int(round(best_tip_px[1]))
                    cv2.circle(vis, (mx_p, my_p), 7, (0, 0, 255), 2)
                    cv2.line(vis, (gx_p, gy_p), (mx_p, my_p), (0, 140, 255), 2)
                err_txt = f"{e_total_mm:.2f}mm" if e_total_mm is not None else "MISS"
                label = (
                    f"#{i} id={primary.sample_id} m={len(detected_ids)} {tilt_level} "
                    f"{lighting} 2h={int(two_hands)} err={err_txt}"
                )
                cv2.putText(vis, label, (18, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 4)
                cv2.putText(vis, label, (18, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                cv2.imwrite(str(SAMPLES_DIR / f"sample_{i:03d}.jpg"), vis, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    finally:
        landmarker.close()

    eval_seconds = round(time.time() - t_eval_start, 2)
    total_seconds = round(time.time() - t_start, 2)

    def group_by(field: str, order: list[str] | None = None) -> dict[str, Any]:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in records:
            buckets[str(r[field])].append(r)
        keys = order if order is not None else sorted(buckets.keys())
        return {k: _summarize_group(buckets.get(k, [])) for k in keys if k in buckets}

    overall = _summarize_group(records)
    overall_naive = _summarize_group(records, use_naive_hand0=True)
    grid_rmses = [float(r["grid_rmse_mm"]) for r in records if r["grid_rmse_mm"] is not None]

    single_rows = [r for r in records if not r["two_hands"]]
    two_rows = [r for r in records if r["two_hands"]]
    two_det_rows = [r for r in two_rows if r["detected"]]
    oracle_wrong_rate = (
        round(sum(1 for r in two_det_rows if r["wrong_hand_selected"]) / len(two_det_rows), 4)
        if two_det_rows
        else None
    )
    naive_wrong_rate = (
        round(sum(1 for r in two_det_rows if r["hand0_wrong_hand"]) / len(two_det_rows), 4)
        if two_det_rows
        else None
    )
    both_seen = sum(1 for r in two_rows if r["n_hands_detected"] >= 2)

    by_fit_error = {
        "all": overall,
        "fit_error_le_0.15": _summarize_group([r for r in records if r["fit_error_mean"] <= 0.15]),
        "fit_error_gt_0.15": _summarize_group([r for r in records if r["fit_error_mean"] > 0.15]),
    }

    by_markers = group_by("markers_bucket", ["0_1_fail", "2_3", "4_5", "6_8"])
    single_summary = _summarize_group(single_rows)
    bias = _bias_analysis(records, seed=seed)
    e2e_p95 = overall["total_error"]["p95_mm"]
    threshold_pass = bool(e2e_p95 is not None and e2e_p95 <= THRESHOLD_P95_MM)

    results = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "n_scenes": count,
        "synthetic_disclaimer": (
            "本評測為將公開真手影像去背後、於相機畫面空間合成至 A4 圖紙的模擬實驗，缺乏真實手指觸壓、"
            "桌面陰影、手指自遮擋、鏡頭畸變與高度景深視差，不可取代真人視障學生實測。"
        ),
        "runtime": {
            "eval_seconds": eval_seconds,
            "total_seconds": total_seconds,
            "camera_resolution": [CAMERA_W, CAMERA_H],
            "sheet_px_per_mm": SHEET_PX_PER_MM,
            "min_markers_for_homography": 2,
            "mediapipe_version": mp.__version__,
            "opencv_version": cv2.__version__,
            "numpy_version": np.__version__,
        },
        "sources": {
            "dataset": {
                "name": "FreiHAND v2 evaluation set",
                "origin": "University of Freiburg (Germany) & Adobe Research (USA)",
                "project_url": FREIHAND_PROJECT_URL,
                "download_url": FREIHAND_EVAL_URL,
                "license": "Research purposes only; no commercial use; citation required (Zimmermann et al., ICCV 2019)",
                "annotation_method": "Multi-view markerless capture + human-in-the-loop MANO optimization (non-MediaPipe)",
            },
            "model": {
                "name": "MediaPipe Hand Landmarker (float16/1)",
                "origin": "Google LLC (USA)",
                "download_url": MODEL_URL,
                "license": "Apache-2.0",
                "sha256": sha256_file(model_path),
            },
        },
        "sheet": {
            "width_mm": sheet.width_mm,
            "height_mm": sheet.height_mm,
            "plot_mm": {
                "left": sheet.plot_left_mm,
                "top": sheet.plot_top_mm,
                "width": sheet.plot_width_mm,
                "height": sheet.plot_height_mm,
            },
            "marker_size_mm": sheet.marker_size_mm,
            "marker_count": len(sheet.marker_centers_mm),
            "aruco_dict": "DICT_4X4_50",
        },
        "threshold": {
            "target_p95_mm": THRESHOLD_P95_MM,
            "measured_e2e_p95_mm": e2e_p95,
            "measured_single_hand_p95_mm": single_summary["total_error"]["p95_mm"],
            "measured_detector_only_p95_mm": overall["detector_error"]["p95_mm"],
            "measured_homography_only_p95_mm": overall["homography_error"]["p95_mm"],
            "pass": threshold_pass,
            "margin_mm": round(THRESHOLD_P95_MM - e2e_p95, 3) if e2e_p95 is not None else None,
        },
        "overall_oracle_hand": overall,
        "overall_naive_hand0": overall_naive,
        "homography_grid_rmse_mm": _stats(grid_rmses),
        "breakdown": {
            "by_angle": group_by("angle_bucket", ["upright_0_45", "side_45_135", "inverted_135_180"]),
            "by_lighting": group_by("lighting", ["low", "normal", "bright"]),
            "by_glare": group_by("glare", ["False", "True"]),
            "by_tilt": group_by("tilt_level", ["tilt_low", "tilt_mid", "tilt_high"]),
            "by_blur_k": group_by("blur_k", ["0", "3", "5"]),
            "by_occluded_target": group_by("occluded_bucket", ["0", "1_2", "3_plus"]),
            "by_markers_detected": by_markers,
            "by_hand_count": {
                "single_hand": single_summary,
                "two_hands_oracle": _summarize_group(two_rows),
                "two_hands_naive_hand0": _summarize_group(two_rows, use_naive_hand0=True),
                "two_hands_both_detected_rate": round(both_seen / len(two_rows), 4) if two_rows else None,
                "two_hands_oracle_wrong_hand_rate": oracle_wrong_rate,
                "two_hands_naive_hand0_wrong_hand_rate": naive_wrong_rate,
            },
            "by_index_pose": group_by("index_pose", ["extended", "curled"]),
            "by_freihand_fit_error": by_fit_error,
        },
        "systematic_bias_50_50": bias,
        "recommendations": _recommendations(single_summary, overall, bias, by_markers),
        "notes": {
            "cache_dir": str(CACHE_DIR.relative_to(REPO_ROOT)),
            "model_path": str(MODEL_PATH.relative_to(REPO_ROOT)),
        },
    }

    RESULTS_PATH.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark MediaPipe + ArUco fingertip localization on A4 tactile sheet.")
    parser.add_argument("--count", type=int, default=400, help="Number of synthetic scenes (default: 400)")
    parser.add_argument("--seed", type=int, default=20261231, help="Fixed RNG seed")
    parser.add_argument("--skip-download", action="store_true", help="Fail instead of downloading missing cache files")
    parser.add_argument("--save-samples", type=int, default=0, help="Save N visualized sample images into gitignored folder")
    args = parser.parse_args()

    res = run_benchmark(
        count=args.count,
        seed=args.seed,
        skip_download=args.skip_download,
        save_samples=args.save_samples,
    )
    ov = res["overall_oracle_hand"]
    sh = res["breakdown"]["by_hand_count"]["single_hand"]
    th = res["threshold"]
    print(f"Scenes: {res['n_scenes']} | Time: {res['runtime']['total_seconds']}s (eval {res['runtime']['eval_seconds']}s)")
    print(f"Detection rate (hand): {ov['hand_detect_rate']*100:.1f}% | Homography ok: {ov['homography_ok_rate']*100:.1f}% | E2E: {ov['e2e_rate']*100:.1f}%")
    print(f"End-to-end error (all, oracle): median={ov['total_error']['median_mm']} mm, P95={ov['total_error']['p95_mm']} mm (n={ov['total_error']['n']})")
    print(f"End-to-end error (single hand): median={sh['total_error']['median_mm']} mm, P95={sh['total_error']['p95_mm']} mm (n={sh['total_error']['n']})")
    print(f"Detector-only error:            median={ov['detector_error']['median_mm']} mm, P95={ov['detector_error']['p95_mm']} mm")
    print(f"Homography-only error (at tip): median={ov['homography_error']['median_mm']} mm, P95={ov['homography_error']['p95_mm']} mm")
    print(f"Threshold P95 <= {th['target_p95_mm']} mm: {'PASS' if th['pass'] else 'FAIL'} (margin={th['margin_mm']} mm)")
    print(f"Wrote {RESULTS_PATH}")


if __name__ == "__main__":
    main()

"""Pointing-index-finger subset evaluation (IMAGE + VIDEO mode).

Selects FreiHAND v2 evaluation samples purely from ground-truth 3D/2D keypoints
(never looking at MediaPipe outputs), composites them as single hands onto the
A4 tactile sheet, measures detection rate, wrong-finger rate, raw and
first-sample-calibrated error, and runs MediaPipe VIDEO mode on continuous clips.

Usage:
    python pointing.py [--skip-download] [--save-samples]
"""

from __future__ import annotations

import argparse
import concurrent.futures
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
    INDEX_DIP_IDX,
    INDEX_MCP_IDX,
    INDEX_PIP_IDX,
    INDEX_TIP_IDX,
    MODEL_PATH,
    HandSample,
    _fetch_zip_entry,
    ensure_freihand_annotations,
    ensure_model,
    estimate_px_per_mm,
    project_xyz_to_2d,
)
from run import (
    CAMERA_H,
    CAMERA_W,
    RESULTS_PATH,
    SHEET_PX_PER_MM,
    _apply_lighting_and_degradation,
    _composite_hand_in_camera_space,
    _make_camera_homography,
    _make_table_background,
    _occlude_markers,
    _prepare_hand_to_cam_transform,
    _stats,
)
from sheet import (
    apply_homography,
    detect_homography,
    load_lesson_contract,
    make_detector,
    render_sheet,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
SAMPLES_DIR = REPO_ROOT / "backend" / "research" / "generated" / "finger" / "pointing_samples"

# Strict GT-only selection rules (see README for why <=0.80 was used instead of <=0.70).
MIN_INDEX_EXT = 0.90
MAX_OTHER_EXT = 0.80
STRICT_OTHER_EXT = 0.75

# FreiHAND/MANO fingertip indices for wrong-finger audit.
FINGERTIP_INDICES: dict[str, int] = {
    "thumb": 4,
    "index": 8,
    "middle": 12,
    "ring": 16,
    "pinky": 20,
}
PALM_INDICES = [0, 5, 9, 13, 17]


def _ext_ratio(xyz: np.ndarray, mcp: int, pip: int, dip: int, tip: int) -> float:
    direct = float(np.linalg.norm(xyz[tip] - xyz[mcp]))
    segs = (
        float(np.linalg.norm(xyz[pip] - xyz[mcp]))
        + float(np.linalg.norm(xyz[dip] - xyz[pip]))
        + float(np.linalg.norm(xyz[tip] - xyz[dip]))
    )
    return direct / max(segs, 1e-6)


def _tip_outside_palm_2d(k2d: np.ndarray) -> bool:
    poly = k2d[PALM_INDICES].astype(np.float32)
    tip = (float(k2d[INDEX_TIP_IDX, 0]), float(k2d[INDEX_TIP_IDX, 1]))
    return cv2.pointPolygonTest(poly, tip, True) < 0.0


def select_pointing_samples(
    skip_download: bool = False,
    cache_dir: Path = CACHE_DIR,
) -> tuple[list[HandSample], dict[str, Any]]:
    """Select pointing-index-finger samples from ALL 3,960 FreiHAND eval annotations using GT only."""
    K_list, xyz_list, err_list, entries = ensure_freihand_annotations(cache_dir)
    rgb_dir = cache_dir / "rgb"
    seg_dir = cache_dir / "segmap"
    rgb_dir.mkdir(parents=True, exist_ok=True)
    seg_dir.mkdir(parents=True, exist_ok=True)

    counts_by_rule = {
        "idx>=0.90_others<=0.70_outside_palm": 0,
        "idx>=0.90_others<=0.75_outside_palm": 0,
        "idx>=0.90_others<=0.80_outside_palm": 0,
    }
    candidates: list[dict[str, Any]] = []
    pose_sigs_all: set[tuple[float, ...]] = set()
    pose_sigs_strict: set[tuple[float, ...]] = set()

    for idx in range(len(xyz_list)):
        xyz = np.asarray(xyz_list[idx], dtype=np.float64)
        K = np.asarray(K_list[idx], dtype=np.float64)
        k2d = project_xyz_to_2d(xyz, K)
        tx, ty = k2d[INDEX_TIP_IDX]
        if not (4.0 <= tx <= 220.0 and 4.0 <= ty <= 220.0 and np.all(np.isfinite(k2d))):
            continue
        if not _tip_outside_palm_2d(k2d):
            continue

        ri = _ext_ratio(xyz, 5, 6, 7, 8)
        rm = _ext_ratio(xyz, 9, 10, 11, 12)
        rr = _ext_ratio(xyz, 13, 14, 15, 16)
        rp = _ext_ratio(xyz, 17, 18, 19, 20)
        max_o = max(rm, rr, rp)
        sig = (round(ri, 3), round(rm, 3), round(rr, 3), round(rp, 3))

        if ri >= 0.90 and max_o <= 0.70:
            counts_by_rule["idx>=0.90_others<=0.70_outside_palm"] += 1
        if ri >= 0.90 and max_o <= STRICT_OTHER_EXT:
            counts_by_rule["idx>=0.90_others<=0.75_outside_palm"] += 1
            pose_sigs_strict.add(sig)
        if ri >= MIN_INDEX_EXT and max_o <= MAX_OTHER_EXT:
            counts_by_rule["idx>=0.90_others<=0.80_outside_palm"] += 1
            pose_sigs_all.add(sig)
            candidates.append(
                {
                    "sample_id": idx,
                    "pose_sig": sig,
                    "is_strict_075": max_o <= STRICT_OTHER_EXT,
                }
            )

    ids = [c["sample_id"] for c in candidates]
    missing = [
        idx
        for idx in ids
        if not (rgb_dir / f"{idx:08d}.jpg").exists() or not (seg_dir / f"{idx:08d}.png").exists()
    ]
    if missing and not skip_download:
        def _dl(idx: int) -> None:
            rgb_name = f"evaluation/rgb/{idx:08d}.jpg"
            seg_name = f"evaluation/segmap/{idx:08d}.png"
            if not (rgb_dir / f"{idx:08d}.jpg").exists():
                (rgb_dir / f"{idx:08d}.jpg").write_bytes(_fetch_zip_entry(FREIHAND_EVAL_URL, entries[rgb_name], rgb_name))
            if not (seg_dir / f"{idx:08d}.png").exists():
                (seg_dir / f"{idx:08d}.png").write_bytes(_fetch_zip_entry(FREIHAND_EVAL_URL, entries[seg_name], seg_name))

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_dl, missing))

    samples: list[HandSample] = []
    sample_meta: dict[int, dict[str, Any]] = {}
    for c in candidates:
        idx = c["sample_id"]
        rgb_path = rgb_dir / f"{idx:08d}.jpg"
        seg_path = seg_dir / f"{idx:08d}.png"
        if not rgb_path.exists() or not seg_path.exists():
            continue
        rgb = cv2.imread(str(rgb_path), cv2.IMREAD_COLOR)
        seg = cv2.imread(str(seg_path), cv2.IMREAD_UNCHANGED)
        if rgb is None or seg is None or int((seg > 0).sum()) < 400:
            continue
        xyz = np.asarray(xyz_list[idx], dtype=np.float64)
        K = np.asarray(K_list[idx], dtype=np.float64)
        fe = err_list[idx]
        samples.append(
            HandSample(
                sample_id=idx,
                rgb_bgr=rgb,
                segmap=seg,
                keypoints_2d=project_xyz_to_2d(xyz, K),
                xyz_m=xyz,
                px_per_mm=estimate_px_per_mm(xyz, K),
                fit_error=(float(fe[0]), float(fe[1])),
            )
        )
        sample_meta[idx] = c

    info = {
        "selection_basis": "ground-truth 3D/2D FreiHAND keypoints only (never MediaPipe output)",
        "total_freihand_eval_scanned": len(xyz_list),
        "applied_rule": {
            "index_extension_ratio_min": MIN_INDEX_EXT,
            "middle_ring_pinky_extension_ratio_max": MAX_OTHER_EXT,
            "index_tip_inside_image_margin_px": [4, 220],
            "index_tip_outside_2d_palm_polygon": PALM_INDICES,
        },
        "counts_by_rule": counts_by_rule,
        "selected_frames": len(samples),
        "selected_unique_3d_poses": len(pose_sigs_all),
        "strict_075_unique_3d_poses": len(pose_sigs_strict),
        "note_on_relaxation": (
            "FreiHAND eval 3,960 張中符合 idx>=0.90 且中/無名/小指<=0.70 者為 0 張；"
            "<=0.75 者僅 16 張（5 種獨立 3D 姿勢）；放寬至 <=0.80 取得 39 張（11 種獨立 3D 姿勢，含多視角）。"
        ),
        "sample_ids": [s.sample_id for s in samples],
        "sample_meta": sample_meta,
    }
    return samples, info


def _check_wrong_finger(
    pred_mm: np.ndarray,
    H_hand_to_cam: np.ndarray,
    H_true_cam_to_mm: np.ndarray,
    sample: HandSample,
) -> tuple[str, float, bool, bool]:
    """Compare predicted fingertip against all 5 GT fingertips in sheet mm."""
    dists: dict[str, float] = {}
    for name, idx in FINGERTIP_INDICES.items():
        gt_cam = apply_homography(H_hand_to_cam, sample.keypoints_2d[idx])
        gt_mm = apply_homography(H_true_cam_to_mm, gt_cam)
        dists[name] = float(np.linalg.norm(pred_mm - gt_mm))
    nearest = min(dists, key=dists.get)  # type: ignore[arg-type]
    d_idx = dists["index"]
    is_wrong_any = nearest != "index"
    is_wrong_clear = (nearest != "index") and (d_idx > 10.0)
    return nearest, d_idx, is_wrong_any, is_wrong_clear


def _save_contact_sheet(samples: list[HandSample], out_path: Path, max_tiles: int = 16) -> None:
    tiles = []
    chosen = samples[:max_tiles]
    for s in chosen:
        vis = s.rgb_bgr.copy()
        mask = s.segmap > 0
        vis[~mask] = (vis[~mask] * 0.25).astype(np.uint8)
        tx, ty = s.keypoints_2d[INDEX_TIP_IDX]
        dx, dy = s.keypoints_2d[INDEX_DIP_IDX]
        cv2.line(vis, (int(dx), int(dy)), (int(tx), int(ty)), (0, 255, 255), 2)
        cv2.circle(vis, (int(tx), int(ty)), 4, (0, 255, 0), -1)
        cv2.putText(vis, f"#{s.sample_id}", (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1)
        tiles.append(vis)
    cols = 4
    while len(tiles) % cols != 0:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[r : r + cols]) for r in range(0, len(tiles), cols)]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), np.vstack(rows))


def _eval_static_images(
    samples: list[HandSample],
    sample_meta: dict[int, dict[str, Any]],
    sheet,
    base_sheet: np.ndarray,
    aruco_detector: cv2.aruco.ArucoDetector,
    model_path: Path,
    repeats_per_hand: int = 6,
    seed: int = 20261231,
    save_samples: bool = False,
) -> dict[str, Any]:
    rng = np.random.default_rng(seed + 101)
    opts = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.IMAGE,
        num_hands=1,
        min_hand_detection_confidence=0.5,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    landmarker = vision.HandLandmarker.create_from_options(opts)
    records: list[dict[str, Any]] = []
    if save_samples:
        SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    try:
        scene_i = 0
        for s in samples:
            # Assign one base random angle per hand so k=0..5 share realistic orientation
            # variation (first scene is start-point anchor for calibration).
            for k in range(repeats_per_hand):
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
                n_occ_target = int(rng.choice([0, 1, 2, 3, 4], p=[0.50, 0.18, 0.15, 0.10, 0.07]))

                canvas_sheet = base_sheet.copy()
                if n_occ_target > 0:
                    occ_ids = rng.choice(len(sheet.marker_centers_mm), size=n_occ_target, replace=False).tolist()
                    _occlude_markers(canvas_sheet, sheet, SHEET_PX_PER_MM, occ_ids, rng)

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
                H_hand = _prepare_hand_to_cam_transform(
                    s, SHEET_PX_PER_MM, scale_mult, angle_deg, (gt_x, gt_y), H_sheet_px_to_cam
                )
                _composite_hand_in_camera_space(cam, s, H_hand, skin_bright, color_gain)
                cam = _apply_lighting_and_degradation(cam, lighting, glare, blur_k, rng)

                gt_mm = np.array([gt_x, gt_y], dtype=np.float64)
                gt_cam_px = apply_homography(H_true_mm_to_cam, gt_mm)
                H_est, det_ids = detect_homography(cam, sheet, aruco_detector, min_markers=2)
                e_hom = float(np.linalg.norm(apply_homography(H_est, gt_cam_px) - gt_mm)) if H_est is not None else None

                cam_rgb = cv2.cvtColor(cam, cv2.COLOR_BGR2RGB)
                res = landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cam_rgb))
                detected = len(res.hand_landmarks) > 0

                e_det = None
                e_tot = None
                pred_est_mm = None
                det_true_mm = None
                finger_vec = None
                nearest_finger = None
                wrong_any = False
                wrong_clear = False

                if detected:
                    lms = res.hand_landmarks[0]
                    tip_px = np.array([lms[INDEX_TIP_IDX].x * CAMERA_W, lms[INDEX_TIP_IDX].y * CAMERA_H], dtype=np.float64)
                    dip_px = np.array([lms[INDEX_DIP_IDX].x * CAMERA_W, lms[INDEX_DIP_IDX].y * CAMERA_H], dtype=np.float64)
                    det_true = apply_homography(H_true_cam_to_mm, tip_px)
                    dip_true = apply_homography(H_true_cam_to_mm, dip_px)
                    det_true_mm = [float(det_true[0]), float(det_true[1])]
                    e_det = float(np.linalg.norm(det_true - gt_mm))
                    fv = det_true - dip_true
                    fn = float(np.linalg.norm(fv))
                    if fn > 1.0:
                        finger_vec = [float(fv[0] / fn), float(fv[1] / fn)]
                    nearest_finger, _, wrong_any, wrong_clear = _check_wrong_finger(det_true, H_hand, H_true_cam_to_mm, s)
                    if H_est is not None:
                        p_est = apply_homography(H_est, tip_px)
                        pred_est_mm = [float(p_est[0]), float(p_est[1])]
                        e_tot = float(np.linalg.norm(p_est - gt_mm))

                    if save_samples and scene_i < 8:
                        vis = cam.copy()
                        gp = (int(round(gt_cam_px[0])), int(round(gt_cam_px[1])))
                        mp_p = (int(round(tip_px[0])), int(round(tip_px[1])))
                        cv2.drawMarker(vis, gp, (0, 220, 0), cv2.MARKER_CROSS, 18, 2)
                        cv2.circle(vis, mp_p, 7, (0, 0, 255), 2)
                        cv2.line(vis, gp, mp_p, (0, 140, 255), 2)
                        txt = f"pt #{s.sample_id} k={k} f={nearest_finger} err={e_tot:.2f}mm" if e_tot is not None else "NO_H"
                        cv2.putText(vis, txt, (16, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 4)
                        cv2.putText(vis, txt, (16, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                        cv2.imwrite(str(SAMPLES_DIR / f"pointing_{scene_i:03d}.jpg"), vis, [int(cv2.IMWRITE_JPEG_QUALITY), 90])

                records.append(
                    {
                        "sample_id": s.sample_id,
                        "is_strict_075": bool(sample_meta[s.sample_id]["is_strict_075"]),
                        "repeat_k": k,
                        "detected": detected,
                        "homography_ok": H_est is not None,
                        "n_markers": len(det_ids),
                        "gt_mm": [float(gt_x), float(gt_y)],
                        "det_true_mm": det_true_mm,
                        "pred_est_mm": pred_est_mm,
                        "finger_vec": finger_vec,
                        "e_homography_mm": e_hom,
                        "e_detector_mm": e_det,
                        "e_total_mm": e_tot,
                        "nearest_gt_finger": nearest_finger,
                        "wrong_finger_any": wrong_any,
                        "wrong_finger_clear_gt10mm": wrong_clear,
                    }
                )
                scene_i += 1
    finally:
        landmarker.close()

    # Per-hand first-detected-sample calibration (reported on held-out repeats k > anchor_k).
    by_hand: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_hand[r["sample_id"]].append(r)

    raw_heldout: list[float] = []
    cal_sheet_heldout: list[float] = []
    cal_finger_heldout: list[float] = []
    n_hands_calibrated = 0
    for _sid, rows in by_hand.items():
        rows = sorted(rows, key=lambda x: x["repeat_k"])
        anchor = next((r for r in rows if r["detected"] and r["pred_est_mm"] is not None), None)
        if anchor is None:
            continue
        n_hands_calibrated += 1
        dx0 = anchor["pred_est_mm"][0] - anchor["gt_mm"][0]
        dy0 = anchor["pred_est_mm"][1] - anchor["gt_mm"][1]
        has_fv0 = anchor["finger_vec"] is not None
        along0, perp0 = 0.0, 0.0
        if has_fv0:
            ux0, uy0 = anchor["finger_vec"]
            px0, py0 = -uy0, ux0
            along0 = dx0 * ux0 + dy0 * uy0
            perp0 = dx0 * px0 + dy0 * py0

        for r in rows:
            if r is anchor or not r["detected"] or r["pred_est_mm"] is None:
                continue
            px_m, py_m = r["pred_est_mm"]
            gx, gy = r["gt_mm"]
            raw_heldout.append(float(math.hypot(px_m - gx, py_m - gy)))
            cal_sheet_heldout.append(float(math.hypot((px_m - dx0) - gx, (py_m - dy0) - gy)))
            if has_fv0 and r["finger_vec"] is not None:
                ux, uy = r["finger_vec"]
                px_u, py_u = -uy, ux
                cx = px_m - (along0 * ux + perp0 * px_u)
                cy = py_m - (along0 * uy + perp0 * py_u)
                cal_finger_heldout.append(float(math.hypot(cx - gx, cy - gy)))

    def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        det = [r for r in rows if r["detected"]]
        e2e = [r for r in rows if r["e_total_mm"] is not None]
        hom = [r for r in rows if r["homography_ok"]]
        w_any = sum(1 for r in det if r["wrong_finger_any"])
        w_clr = sum(1 for r in det if r["wrong_finger_clear_gt10mm"])
        return {
            "n_scenes": n,
            "hand_detect_rate": round(len(det) / n, 4) if n else None,
            "homography_ok_rate": round(len(hom) / n, 4) if n else None,
            "e2e_rate": round(len(e2e) / n, 4) if n else None,
            "wrong_finger_any_rate": round(w_any / len(det), 4) if det else None,
            "wrong_finger_clear_gt10mm_rate": round(w_clr / len(det), 4) if det else None,
            "total_error": _stats([float(r["e_total_mm"]) for r in e2e]),
            "detector_error": _stats([float(r["e_detector_mm"]) for r in det if r["e_detector_mm"] is not None]),
            "homography_error": _stats([float(r["e_homography_mm"]) for r in hom if r["e_homography_mm"] is not None]),
        }

    return {
        "mode": "IMAGE (single hand, random angle -180..180 deg, same camera-space pipeline as run.py)",
        "repeats_per_hand": repeats_per_hand,
        "all_pointing_39": _summarize(records),
        "strict_075_subset": _summarize([r for r in records if r["is_strict_075"]]),
        "first_sample_calibration_heldout": {
            "note": "每隻手以第一個偵測到的場景作為起點校正基準，於該手其餘場景評估。因靜態組各重複場景為隨機大角度旋轉，故指節座標系 (finger-frame) 修正才是幾何一致的；紙面座標系 (sheet-frame) 僅供對照。",
            "n_hands_calibrated": n_hands_calibrated,
            "heldout_raw": _stats(raw_heldout),
            "heldout_after_sheet_xy_calibration": _stats(cal_sheet_heldout),
            "heldout_after_finger_frame_calibration": _stats(cal_finger_heldout),
        },
    }


def _eval_video_clips(
    samples: list[HandSample],
    sheet,
    base_sheet: np.ndarray,
    aruco_detector: cv2.aruco.ArucoDetector,
    model_path: Path,
    n_clips: int = 8,
    frames_per_clip: int = 35,
    seed: int = 20261231,
) -> dict[str, Any]:
    """Run MediaPipe VIDEO mode on continuous single-hand moving clips (30 fps)."""
    rng = np.random.default_rng(seed + 505)
    # Pick diverse unique poses spaced across the selected pool.
    idxs = np.linspace(0, len(samples) - 1, min(n_clips, len(samples)), dtype=int).tolist()
    chosen = [samples[i] for i in idxs]

    opts = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=0.5,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    landmarker = vision.HandLandmarker.create_from_options(opts)

    total_frames = 0
    hand_lost_frames = 0
    homography_lost_frames = 0
    wrong_any_count = 0
    wrong_clear_count = 0
    det_count = 0

    raw_e2e_all: list[float] = []
    raw_heldout: list[float] = []
    cal_sheet_heldout: list[float] = []
    cal_finger_heldout: list[float] = []
    per_clip: list[dict[str, Any]] = []
    timestamp_ms = 0

    try:
        for ci, s in enumerate(chosen):
            # Fixed gentle tilt & lighting per clip to mimic a real overhead phone recording.
            H_sheet_px_to_cam, H_true_cam_to_mm = _make_camera_homography(sheet, SHEET_PX_PER_MM, "tilt_low", rng)
            H_true_mm_to_cam = np.linalg.inv(H_true_cam_to_mm)
            base_bg = _make_table_background(rng)
            base_cam = base_bg.copy()
            cv2.warpPerspective(
                base_sheet,
                H_sheet_px_to_cam,
                (CAMERA_W, CAMERA_H),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_TRANSPARENT,
                dst=base_cam,
            )

            # Smooth trajectory across plot area (e.g. left-to-right or diagonal near lines).
            x0 = float(rng.uniform(sheet.plot_left_mm + 18.0, sheet.plot_left_mm + 60.0))
            y0 = float(rng.uniform(sheet.plot_top_mm + 20.0, sheet.plot_top_mm + sheet.plot_height_mm - 20.0))
            x1 = float(rng.uniform(sheet.plot_left_mm + sheet.plot_width_mm - 60.0, sheet.plot_left_mm + sheet.plot_width_mm - 18.0))
            y1 = float(rng.uniform(sheet.plot_top_mm + 20.0, sheet.plot_top_mm + sheet.plot_height_mm - 20.0))
            base_angle = float(rng.uniform(-45.0, 45.0))
            scale_mult = float(rng.uniform(0.92, 1.12))
            skin_bright = float(rng.uniform(0.85, 1.08))
            color_gain = rng.uniform(0.94, 1.06, size=3).astype(np.float32)

            clip_lost = 0
            clip_errs: list[float] = []
            clip_sheet_cal: list[float] = []
            clip_finger_cal: list[float] = []
            anchor_xy: tuple[float, float] | None = None
            anchor_fp: tuple[float, float] | None = None

            # Reset monotonic clock gap cleanly between clips (1 s gap).
            timestamp_ms += 1000
            for fi in range(frames_per_clip):
                t = fi / max(frames_per_clip - 1, 1)
                gx = x0 + (x1 - x0) * t
                gy = y0 + (y1 - y0) * t + 6.0 * math.sin(2.0 * math.pi * t)
                ang = base_angle + 8.0 * math.sin(2.0 * math.pi * t)

                cam = base_cam.copy()
                H_hand = _prepare_hand_to_cam_transform(
                    s, SHEET_PX_PER_MM, scale_mult, ang, (gx, gy), H_sheet_px_to_cam
                )
                _composite_hand_in_camera_space(cam, s, H_hand, skin_bright, color_gain)
                # Mild realistic frame noise + JPEG compression (no abrupt lighting jumps mid-clip).
                cam = _apply_lighting_and_degradation(cam, "normal", False, 0, rng)

                gt_mm = np.array([gx, gy], dtype=np.float64)
                H_est, _ = detect_homography(cam, sheet, aruco_detector, min_markers=2)
                if H_est is None:
                    homography_lost_frames += 1

                cam_rgb = cv2.cvtColor(cam, cv2.COLOR_BGR2RGB)
                timestamp_ms += 33
                res = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cam_rgb), timestamp_ms)
                total_frames += 1

                if not res.hand_landmarks:
                    hand_lost_frames += 1
                    clip_lost += 1
                    continue

                det_count += 1
                lms = res.hand_landmarks[0]
                tip_px = np.array([lms[INDEX_TIP_IDX].x * CAMERA_W, lms[INDEX_TIP_IDX].y * CAMERA_H], dtype=np.float64)
                dip_px = np.array([lms[INDEX_DIP_IDX].x * CAMERA_W, lms[INDEX_DIP_IDX].y * CAMERA_H], dtype=np.float64)
                det_true = apply_homography(H_true_cam_to_mm, tip_px)
                dip_true = apply_homography(H_true_cam_to_mm, dip_px)
                _, _, w_any, w_clr = _check_wrong_finger(det_true, H_hand, H_true_cam_to_mm, s)
                if w_any:
                    wrong_any_count += 1
                if w_clr:
                    wrong_clear_count += 1

                if H_est is None:
                    continue
                pred_mm = apply_homography(H_est, tip_px)
                err = float(np.linalg.norm(pred_mm - gt_mm))
                raw_e2e_all.append(err)
                clip_errs.append(err)

                fv = det_true - dip_true
                fn = float(np.linalg.norm(fv))
                ux, uy = (float(fv[0] / fn), float(fv[1] / fn)) if fn > 1.0 else (1.0, 0.0)
                px_u, py_u = -uy, ux

                if anchor_xy is None:
                    dx0 = float(pred_mm[0] - gt_mm[0])
                    dy0 = float(pred_mm[1] - gt_mm[1])
                    anchor_xy = (dx0, dy0)
                    anchor_fp = (dx0 * ux + dy0 * uy, dx0 * px_u + dy0 * py_u)
                else:
                    raw_heldout.append(err)
                    dx0, dy0 = anchor_xy
                    e_sheet = float(math.hypot((pred_mm[0] - dx0) - gt_mm[0], (pred_mm[1] - dy0) - gt_mm[1]))
                    cal_sheet_heldout.append(e_sheet)
                    clip_sheet_cal.append(e_sheet)
                    if anchor_fp is not None:
                        a0, p0 = anchor_fp
                        cx = float(pred_mm[0]) - (a0 * ux + p0 * px_u)
                        cy = float(pred_mm[1]) - (a0 * uy + p0 * py_u)
                        e_fp = float(math.hypot(cx - gt_mm[0], cy - gt_mm[1]))
                        cal_finger_heldout.append(e_fp)
                        clip_finger_cal.append(e_fp)

            per_clip.append(
                {
                    "clip_id": ci,
                    "sample_id": s.sample_id,
                    "frames": frames_per_clip,
                    "hand_lost_frames": clip_lost,
                    "hand_lost_rate": round(clip_lost / frames_per_clip, 4),
                    "raw_median_mm": _stats(clip_errs)["median_mm"],
                    "sheet_cal_median_mm": _stats(clip_sheet_cal)["median_mm"],
                    "finger_cal_median_mm": _stats(clip_finger_cal)["median_mm"],
                }
            )
    finally:
        landmarker.close()

    return {
        "mode": "VIDEO (continuous single-hand moving clips, 30 fps, mild ±8 deg wobble, normal lighting)",
        "n_clips": len(chosen),
        "frames_per_clip": frames_per_clip,
        "total_frames": total_frames,
        "hand_detect_rate": round(det_count / total_frames, 4) if total_frames else None,
        "hand_lost_rate": round(hand_lost_frames / total_frames, 4) if total_frames else None,
        "homography_lost_rate": round(homography_lost_frames / total_frames, 4) if total_frames else None,
        "wrong_finger_any_rate": round(wrong_any_count / det_count, 4) if det_count else None,
        "wrong_finger_clear_gt10mm_rate": round(wrong_clear_count / det_count, 4) if det_count else None,
        "raw_all_frames": _stats(raw_e2e_all),
        "first_frame_calibration_heldout": {
            "heldout_raw": _stats(raw_heldout),
            "heldout_after_sheet_xy_calibration": _stats(cal_sheet_heldout),
            "heldout_after_finger_frame_calibration": _stats(cal_finger_heldout),
        },
        "per_clip": per_clip,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate pointing-index-finger subset of FreiHAND v2 eval.")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--save-samples", action="store_true")
    parser.add_argument("--repeats", type=int, default=6)
    parser.add_argument("--clips", type=int, default=8)
    parser.add_argument("--frames-per-clip", type=int, default=35)
    args = parser.parse_args()

    t0 = time.time()
    sheet, lesson = load_lesson_contract()
    model_path = ensure_model(MODEL_PATH)
    samples, sel_info = select_pointing_samples(skip_download=args.skip_download)
    if not samples:
        raise RuntimeError("No pointing samples loaded.")

    if args.save_samples:
        _save_contact_sheet(samples, CACHE_DIR / "pointing_contact.png", max_tiles=16)

    base_sheet = render_sheet(sheet, lesson, px_per_mm=SHEET_PX_PER_MM)
    aruco_detector = make_detector()

    t_eval = time.time()
    static_res = _eval_static_images(
        samples,
        sel_info["sample_meta"],
        sheet,
        base_sheet,
        aruco_detector,
        model_path,
        repeats_per_hand=args.repeats,
        save_samples=args.save_samples,
    )
    video_res = _eval_video_clips(
        samples,
        sheet,
        base_sheet,
        aruco_detector,
        model_path,
        n_clips=args.clips,
        frames_per_clip=args.frames_per_clip,
    )
    eval_s = round(time.time() - t_eval, 2)
    total_s = round(time.time() - t0, 2)

    # Strip verbose per-sample dict before writing results.json.
    sel_summary = {k: v for k, v in sel_info.items() if k != "sample_meta"}

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_seconds": {"eval_seconds": eval_s, "total_seconds": total_s},
        "selection": sel_summary,
        "static_image_eval": static_res,
        "video_mode_eval": video_res,
    }

    existing = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    existing["pointing_gesture_eval"] = payload
    RESULTS_PATH.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")

    st = static_res["all_pointing_39"]
    sc = static_res["first_sample_calibration_heldout"]
    vc = video_res["first_frame_calibration_heldout"]
    print(f"Selected: {sel_summary['selected_frames']} frames ({sel_summary['selected_unique_3d_poses']} unique 3D poses) | Time: {total_s}s (eval {eval_s}s)")
    print(f"IMAGE (n={st['n_scenes']}): det={st['hand_detect_rate']*100:.1f}%, wrong_any={st['wrong_finger_any_rate']*100:.1f}%, wrong>10mm={st['wrong_finger_clear_gt10mm_rate']*100:.1f}%, med={st['total_error']['median_mm']}mm, P95={st['total_error']['p95_mm']}mm")
    print(f"IMAGE calib heldout (n={sc['heldout_raw']['n']}): raw med={sc['heldout_raw']['median_mm']} P95={sc['heldout_raw']['p95_mm']} | finger_cal med={sc['heldout_after_finger_frame_calibration']['median_mm']} P95={sc['heldout_after_finger_frame_calibration']['p95_mm']} | sheet_cal med={sc['heldout_after_sheet_xy_calibration']['median_mm']} P95={sc['heldout_after_sheet_xy_calibration']['p95_mm']}")
    print(f"VIDEO ({video_res['n_clips']}x{video_res['frames_per_clip']}={video_res['total_frames']} frames): lost={video_res['hand_lost_rate']*100:.1f}%, wrong_any={video_res['wrong_finger_any_rate']*100:.1f}%, wrong>10mm={video_res['wrong_finger_clear_gt10mm_rate']*100:.1f}%, raw med={video_res['raw_all_frames']['median_mm']} P95={video_res['raw_all_frames']['p95_mm']}")
    print(f"VIDEO calib heldout (n={vc['heldout_raw']['n']}): raw med={vc['heldout_raw']['median_mm']} P95={vc['heldout_raw']['p95_mm']} | sheet_cal med={vc['heldout_after_sheet_xy_calibration']['median_mm']} P95={vc['heldout_after_sheet_xy_calibration']['p95_mm']} | finger_cal med={vc['heldout_after_finger_frame_calibration']['median_mm']} P95={vc['heldout_after_finger_frame_calibration']['p95_mm']}")


if __name__ == "__main__":
    main()

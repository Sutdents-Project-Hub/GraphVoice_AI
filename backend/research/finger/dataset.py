"""Download and cache MediaPipe hand_landmarker.task and a deterministic FreiHAND eval subset.

Uses HTTP Range requests against the official University of Freiburg archive so
only ~15-20 MB is downloaded instead of the entire 724 MB zip, while preserving
exact byte-for-byte official files.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import struct
import urllib.request
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
MODEL_PATH = REPO_ROOT / "backend" / "research" / "models" / "hand_landmarker.task"
CACHE_DIR = REPO_ROOT / "backend" / "research" / "generated" / "finger" / "cache"

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
FREIHAND_EVAL_URL = "https://lmb.informatik.uni-freiburg.de/data/freihand/FreiHAND_pub_v2_eval.zip"
FREIHAND_PROJECT_URL = "https://lmb.informatik.uni-freiburg.de/projects/freihand/"

# FreiHAND/MANO 21-keypoint convention (matches MediaPipe Hands indices).
WRIST_IDX = 0
INDEX_MCP_IDX = 5
INDEX_PIP_IDX = 6
INDEX_DIP_IDX = 7
INDEX_TIP_IDX = 8
MIDDLE_MCP_IDX = 9
PINKY_MCP_IDX = 17


@dataclass
class HandSample:
    sample_id: int
    rgb_bgr: np.ndarray
    segmap: np.ndarray
    keypoints_2d: np.ndarray  # (21, 2) in pixels
    xyz_m: np.ndarray  # (21, 3) in meters
    px_per_mm: float
    fit_error: tuple[float, float]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_model(model_path: Path = MODEL_PATH) -> Path:
    if model_path.exists() and model_path.stat().st_size > 1_000_000:
        return model_path
    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = model_path.with_suffix(".task.part")
    urllib.request.urlretrieve(MODEL_URL, tmp)
    tmp.replace(model_path)
    return model_path


def _http_range(url: str, start: int, end: int, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _load_or_fetch_zip_index(cache_dir: Path, url: str) -> dict[str, list[int]]:
    index_path = cache_dir / "freihand_cd_index.json"
    if index_path.exists():
        return json.loads(index_path.read_text(encoding="utf-8"))

    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=30) as resp:
        total_size = int(resp.headers["Content-Length"])

    tail_len = min(1_000_000, total_size)
    tail = _http_range(url, total_size - tail_len, total_size - 1)
    eocd_pos = tail.rfind(b"PK\x05\x06")
    if eocd_pos < 0:
        raise RuntimeError("Could not find ZIP EOCD record in FreiHAND archive")
    cd_size, cd_offset = struct.unpack_from("<II", tail, eocd_pos + 12)
    cd = _http_range(url, cd_offset, cd_offset + cd_size - 1, timeout=60)

    entries: dict[str, list[int]] = {}
    pos = 0
    while pos < len(cd) and cd[pos : pos + 4] == b"PK\x01\x02":
        comp_method = struct.unpack_from("<H", cd, pos + 10)[0]
        comp_size, uncomp_size = struct.unpack_from("<II", cd, pos + 20)
        fn_len, ex_len, cm_len = struct.unpack_from("<HHH", cd, pos + 28)
        loc_off = struct.unpack_from("<I", cd, pos + 42)[0]
        name = cd[pos + 46 : pos + 46 + fn_len].decode("utf-8")
        entries[name] = [comp_method, comp_size, uncomp_size, loc_off]
        pos += 46 + fn_len + ex_len + cm_len

    cache_dir.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(entries), encoding="utf-8")
    return entries


def _fetch_zip_entry(url: str, entry: list[int], name: str) -> bytes:
    method, csize, _usize, loff = entry
    # Extra field in local file header is usually <= 64 bytes; over-fetch slightly if needed.
    pad = 128
    buf = _http_range(url, loff, loff + 30 + len(name) + pad + csize, timeout=30)
    lfn_len, lex_len = struct.unpack_from("<HH", buf, 26)
    data_start = 30 + lfn_len + lex_len
    if data_start + csize > len(buf):
        buf = _http_range(url, loff, loff + data_start + csize - 1, timeout=30)
    raw = buf[data_start : data_start + csize]
    if method == 0:
        return raw
    if method == 8:
        return zlib.decompress(raw, -15)
    raise ValueError(f"Unsupported ZIP compression method {method} for {name}")


def ensure_freihand_annotations(cache_dir: Path = CACHE_DIR) -> tuple[list[Any], list[Any], list[Any], dict[str, list[int]]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    entries = _load_or_fetch_zip_index(cache_dir, FREIHAND_EVAL_URL)
    needed = ["evaluation_K.json", "evaluation_xyz.json", "evaluation_errors.json"]
    for name in needed:
        out_path = cache_dir / name
        if not out_path.exists():
            data = _fetch_zip_entry(FREIHAND_EVAL_URL, entries[name], name)
            out_path.write_bytes(data)

    K_list = json.loads((cache_dir / "evaluation_K.json").read_text(encoding="utf-8"))
    xyz_list = json.loads((cache_dir / "evaluation_xyz.json").read_text(encoding="utf-8"))
    err_list = json.loads((cache_dir / "evaluation_errors.json").read_text(encoding="utf-8"))
    return K_list, xyz_list, err_list, entries


def project_xyz_to_2d(xyz_m: np.ndarray, K: np.ndarray) -> np.ndarray:
    """Project (21, 3) camera-frame 3D points through 3x3 intrinsic matrix K -> (21, 2)."""
    proj = (K @ xyz_m.T).T
    return proj[:, :2] / proj[:, 2:3]


def estimate_px_per_mm(xyz_m: np.ndarray, K: np.ndarray) -> float:
    """Estimate image scale (px/mm) from median 2D/3D ratio of major hand bones."""
    kpts_2d = project_xyz_to_2d(xyz_m, K)
    bone_pairs = [(0, 5), (0, 9), (0, 13), (0, 17), (5, 6), (6, 7), (7, 8), (9, 10)]
    ratios = []
    for a, b in bone_pairs:
        d3_mm = float(np.linalg.norm(xyz_m[a] - xyz_m[b]) * 1000.0)
        d2_px = float(np.linalg.norm(kpts_2d[a] - kpts_2d[b]))
        # Use only bones roughly parallel to the image plane (avoid strong foreshortening)
        dz_mm = abs(float((xyz_m[a, 2] - xyz_m[b, 2]) * 1000.0))
        if d3_mm > 5.0 and dz_mm / d3_mm < 0.6:
            ratios.append(d2_px / d3_mm)
    if not ratios:
        # Fallback to pinhole focal length / median hand depth
        depth_mm = float(np.median(xyz_m[:, 2]) * 1000.0)
        f = 0.5 * (float(K[0, 0]) + float(K[1, 1]))
        return f / max(depth_mm, 1.0)
    return float(np.median(ratios))


def ensure_freihand_pool(
    pool_size: int = 500,
    seed: int = 20261231,
    skip_download: bool = False,
    cache_dir: Path = CACHE_DIR,
) -> list[HandSample]:
    """Download/load a deterministic seeded pool of FreiHAND evaluation samples.

    We do NOT cherry-pick poses to inflate accuracy. We only exclude indices
    whose projected index fingertip falls outside the 224x224 image or whose
    cached image/mask fails to decode or has an empty mask.
    """
    K_list, xyz_list, err_list, entries = ensure_freihand_annotations(cache_dir)
    rgb_dir = cache_dir / "rgb"
    seg_dir = cache_dir / "segmap"
    rgb_dir.mkdir(parents=True, exist_ok=True)
    seg_dir.mkdir(parents=True, exist_ok=True)

    n_total = len(xyz_list)
    rng = np.random.default_rng(seed)
    order = rng.permutation(n_total).tolist()

    # Select candidate IDs whose GT index fingertip sits cleanly inside the frame.
    candidates: list[int] = []
    for idx in order:
        xyz = np.asarray(xyz_list[idx], dtype=np.float64)
        K = np.asarray(K_list[idx], dtype=np.float64)
        k2d = project_xyz_to_2d(xyz, K)
        tx, ty = k2d[INDEX_TIP_IDX]
        if 4.0 <= tx <= 220.0 and 4.0 <= ty <= 220.0 and np.all(np.isfinite(k2d)):
            candidates.append(int(idx))
        if len(candidates) >= pool_size:
            break

    def download_one(idx: int) -> None:
        rgb_name = f"evaluation/rgb/{idx:08d}.jpg"
        seg_name = f"evaluation/segmap/{idx:08d}.png"
        rgb_out = rgb_dir / f"{idx:08d}.jpg"
        seg_out = seg_dir / f"{idx:08d}.png"
        if not rgb_out.exists():
            rgb_out.write_bytes(_fetch_zip_entry(FREIHAND_EVAL_URL, entries[rgb_name], rgb_name))
        if not seg_out.exists():
            seg_out.write_bytes(_fetch_zip_entry(FREIHAND_EVAL_URL, entries[seg_name], seg_name))

    missing = [
        idx
        for idx in candidates
        if not (rgb_dir / f"{idx:08d}.jpg").exists() or not (seg_dir / f"{idx:08d}.png").exists()
    ]
    if missing and not skip_download:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(download_one, missing))

    samples: list[HandSample] = []
    for idx in candidates:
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
        k2d = project_xyz_to_2d(xyz, K)
        px_per_mm = estimate_px_per_mm(xyz, K)
        fe = err_list[idx]
        samples.append(
            HandSample(
                sample_id=idx,
                rgb_bgr=rgb,
                segmap=seg,
                keypoints_2d=k2d,
                xyz_m=xyz,
                px_per_mm=px_per_mm,
                fit_error=(float(fe[0]), float(fe[1])),
            )
        )

    # Save metadata about downloaded pool
    meta = {
        "dataset": "FreiHAND v2 evaluation set",
        "source_project_url": FREIHAND_PROJECT_URL,
        "download_url": FREIHAND_EVAL_URL,
        "license": "Research purposes only; no commercial use; citation required (Zimmermann et al., ICCV 2019)",
        "origin": "University of Freiburg (Germany) & Adobe Research (USA)",
        "total_eval_samples": n_total,
        "seed": seed,
        "requested_pool_size": pool_size,
        "loaded_pool_size": len(samples),
        "annotation_sha256": {
            name: sha256_file(cache_dir / name)
            for name in ["evaluation_K.json", "evaluation_xyz.json", "evaluation_errors.json"]
        },
        "model_path": str(MODEL_PATH.relative_to(REPO_ROOT)),
        "model_url": MODEL_URL,
        "model_sha256": sha256_file(MODEL_PATH) if MODEL_PATH.exists() else None,
    }
    (cache_dir / "dataset_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return samples

"""ImageMetrics：从 Kotlin core/ImageMetrics.kt 逐行移植。
输入是 512px 缩图的 RGB numpy 数组 (h, w, 3) uint8。
"""
from __future__ import annotations

import math
import numpy as np

from .models import ImageFeatures

ANALYSIS_SIZE = 512
TILES = 8
TOP_TILES = 6
PEAK_TILES = 3
HASH_EPS = 1.5


def compute(rgb: np.ndarray) -> ImageFeatures:
    h, w = rgb.shape[:2]
    assert w >= 9 and h >= 9, f"image too small: {w}x{h}"

    r = rgb[:, :, 0].astype(np.int32)
    g = rgb[:, :, 1].astype(np.int32)
    b = rgb[:, :, 2].astype(np.int32)
    gray = (r * 299 + g * 587 + b * 114) // 1000
    n = w * h

    hist = np.bincount(gray.ravel(), minlength=256).astype(np.int64)
    total = np.arange(256, dtype=np.float64)
    s = float((total * hist).sum())
    s2 = float((total * total * hist).sum())
    mean = s / n
    std = math.sqrt(max(0.0, s2 / n - mean * mean))
    dark = int(hist[:16].sum())
    bright = int(hist[251:].sum())
    p5 = _percentile(hist, n, 0.05)
    p95 = _percentile(hist, n, 0.95)

    small9x8 = _area_resize(gray, w, h, 9, 8)
    dhash = 0
    for y in range(8):
        for x in range(8):
            dhash = (dhash << 1) | int(small9x8[y, x] < small9x8[y, x + 1] - HASH_EPS)
    small8x9 = _area_resize(gray, w, h, 8, 9)
    vhash = 0
    for y in range(8):
        for x in range(8):
            vhash = (vhash << 1) | int(small8x9[y, x] < small8x9[y + 1, x] - HASH_EPS)

    color = _color_grid(rgb, w, h)
    sh = _laplacian(gray, w, h)

    low = max(p95 - p5, 40)
    boost = min(12.0, max(1.0, (180.0 / low) ** 2))

    return ImageFeatures(
        dhash=dhash,
        vhash=vhash,
        color=color,
        sharpness=sh[0],
        global_sharpness=sh[1],
        mean=float(mean),
        std=float(std),
        dark_frac=dark / n,
        bright_frac=bright / n,
        p95=float(p95),
        peak_sharpness=sh[2] * boost,
        focus_ratio=sh[2] / (sh[3] + 1.0),
        anisotropy=sh[4],
    )


def _percentile(hist: np.ndarray, n: int, q: float) -> int:
    target = int(n * q)
    acc = 0
    for v in range(256):
        acc += int(hist[v])
        if acc >= target:
            return v
    return 255


def _area_resize(gray: np.ndarray, w: int, h: int, tw: int, th: int) -> np.ndarray:
    out = np.zeros((th, tw), dtype=np.float64)
    for ty in range(th):
        y0 = ty * h // th
        y1 = max(y0 + 1, (ty + 1) * h // th)
        for tx in range(tw):
            x0 = tx * w // tw
            x1 = max(x0 + 1, (tx + 1) * w // tw)
            out[ty, tx] = gray[y0:y1, x0:x1].mean()
    return out


def _color_grid(rgb: np.ndarray, w: int, h: int) -> bytes:
    out = bytearray(48)
    for ty in range(4):
        y0 = ty * h // 4
        y1 = max(y0 + 1, (ty + 1) * h // 4)
        for tx in range(4):
            x0 = tx * w // 4
            x1 = max(x0 + 1, (tx + 1) * w // 4)
            patch = rgb[y0:y1:2, x0:x1:2].astype(np.int64)
            means = patch.reshape(-1, 3).mean(axis=0)
            k = (ty * 4 + tx) * 3
            out[k] = int(means[0]) & 0xFF
            out[k + 1] = int(means[1]) & 0xFF
            out[k + 2] = int(means[2]) & 0xFF
    return bytes(out)


def _laplacian(gray: np.ndarray, w: int, h: int) -> tuple[float, float, float, float, float]:
    nt = TILES * TILES
    sums = [np.zeros(nt, dtype=np.float64) for _ in range(5)]
    sqs = [np.zeros(nt, dtype=np.float64) for _ in range(5)]
    cnt = np.zeros(nt, dtype=np.int64)

    g = gray.astype(np.float64)
    ty = np.minimum(TILES - 1, (np.arange(1, h - 1) * TILES // h))
    tx = np.minimum(TILES - 1, (np.arange(1, w - 1) * TILES // w))

    inner = g[1:h - 1, 1:w - 1]
    left = g[1:h - 1, :w - 2]
    right = g[1:h - 1, 2:w]
    up = g[:h - 2, 1:w - 1]
    down = g[2:h, 1:w - 1]
    ul = g[:h - 2, :w - 2]
    dr = g[2:h, 2:w]
    ur = g[:h - 2, 2:w]
    dl = g[2:h, :w - 2]

    c2 = 2 * inner
    directions = [
        c2 - left - right,
        c2 - up - down,
        c2 - ul - dr,
        c2 - ur - dl,
        c2 - left - right + c2 - up - down,
    ]
    tile_idx = (ty[:, None] * TILES + tx[None, :]).ravel()
    for k, d in enumerate(directions):
        flat = d.ravel()
        sums[k] = np.bincount(tile_idx, weights=flat, minlength=nt)
        sqs[k] = np.bincount(tile_idx, weights=flat * flat, minlength=nt)
    cnt = np.bincount(tile_idx, minlength=nt)

    with np.errstate(divide="ignore", invalid="ignore"):
        means = [np.where(cnt > 0, s / np.maximum(cnt, 1), 0.0) for s in sums]
        vars_ = [np.where(cnt > 0, q / np.maximum(cnt, 1) - m * m, 0.0)
                 for q, m in zip(sqs, means)]

    def top_mean(a: np.ndarray, k: int) -> float:
        return float(np.sort(a)[-k:].mean())

    directional = min(
        top_mean(vars_[0], TOP_TILES),
        top_mean(vars_[1], TOP_TILES),
        top_mean(vars_[2], TOP_TILES),
        top_mean(vars_[3], TOP_TILES),
    )
    tile_iso = (vars_[0] + vars_[1] + vars_[2] + vars_[3]) / 4.0
    order = np.argsort(-tile_iso)
    peak = float(tile_iso[order[:PEAK_TILES]].mean())
    median = float(np.median(tile_iso))
    iso = top_mean(vars_[4], TOP_TILES)
    top = order[:TOP_TILES]
    dir_sum = [float(vars_[k][top].sum()) for k in range(4)]
    anisotropy = min(dir_sum) / max(1e-6, max(dir_sum))
    return directional, iso, peak, median, anisotropy

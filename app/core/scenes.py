"""SceneDetector：从 Kotlin core/Scenes.kt 移植。"""
from __future__ import annotations

import math

from .grouping import BadShotRules, Ranker, Similarity
from .models import PhotoInfo, Scene, Taste

GAP_MS = 20 * 60_000
MIN_PHOTOS = 10
MOVE_METERS = 1500.0
LAMBDA = 0.8


def distance_meters(a: PhotoInfo, b: PhotoInfo) -> float:
    if not a.has_location or not b.has_location:
        return 0.0
    r = 6_371_000.0
    dlat = math.radians(b.lat - a.lat)
    dlng = math.radians(b.lng - a.lng)
    x = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a.lat)) * math.cos(math.radians(b.lat)) * math.sin(dlng / 2) ** 2
    return 2 * r * math.asin(math.sqrt(max(0.0, min(1.0, x))))


def segment(photos: list[PhotoInfo], gap_ms: int = GAP_MS, min_photos: int = MIN_PHOTOS) -> list[list[PhotoInfo]]:
    if not photos:
        return []
    ordered = sorted(photos, key=lambda x: x.time_ms)
    out: list[list[PhotoInfo]] = []
    cur: list[PhotoInfo] = []
    for p in ordered:
        if cur and (p.time_ms - cur[-1].time_ms > gap_ms or distance_meters(cur[-1], p) > MOVE_METERS):
            if len(cur) >= min_photos:
                out.append(cur)
            cur = []
        cur.append(p)
    if len(cur) >= min_photos:
        out.append(cur)
    return out


def default_keep(n: int) -> int:
    if n < 20:
        return 3
    if n < 40:
        return 4
    return 5


def quality(p: PhotoInfo, aes_mean: float, aes_std: float, taste: Taste | None = None) -> float:
    taste = taste or Taste()
    aes_n = (
        max(0.0, min(1.0, 0.5 + 0.22 * (p.aesthetic - aes_mean) / aes_std))
        if p.aesthetic_known and aes_std > 0 else 0.5
    )
    expo = Ranker.exposure_score(p.features)
    fi = p.faces
    if fi is None or fi.count == 0:
        face = 0.6
    elif 0 <= fi.min_eyes_open <= 0.35:
        face = 0.1
    else:
        face = 0.7 + 0.3 * max(0.0, fi.avg_smile)
    aes_w = max(0.35, min(0.8, 0.62 * taste.aesthetic_weight / Taste.DEFAULT))
    rest = 1 - aes_w
    q = aes_w * aes_n + rest * 0.6 * expo + rest * 0.4 * face
    level = BadShotRules.blur_level(p.features, 1)
    if level == 2:
        q *= 0.15
    elif level == 1:
        q *= 0.5
    return q


def similarity(a: PhotoInfo, b: PhotoInfo, span_ms: int) -> float:
    h = Similarity.hash_distance(a.features, b.features)
    sim_hash = max(0.0, min(1.0, 1 - h / 64.0))
    sim_color = max(0.0, min(1.0, 1 - Similarity.color_distance(a.features.color, b.features.color) / 0.2))
    tau = max(180_000.0, span_ms * 0.1)
    sim_time = math.exp(-abs(a.time_ms - b.time_ms) / tau)
    return 0.35 * sim_hash + 0.35 * sim_color + 0.3 * sim_time


def pick(members: list[PhotoInfo], k: int, taste: Taste | None = None) -> list[PhotoInfo]:
    if not members:
        return []
    known = [m.aesthetic for m in members if m.aesthetic_known]
    mean = sum(known) / len(known) if known else 0.0
    std = math.sqrt(sum((x - mean) ** 2 for x in known) / len(known)) if len(known) >= 2 else 0.0
    q = {m.id: quality(m, mean, std, taste) for m in members}
    span = max(m.time_ms for m in members) - min(m.time_ms for m in members)
    favorites = [m for m in members if m.favorite]
    pool = [m for m in members if not m.favorite]
    picked: list[PhotoInfo] = []
    while len(picked) < min(k, len(pool)):
        best = None
        best_score = float("-inf")
        for m in pool:
            if m in picked:
                continue
            refs = picked + favorites
            redundancy = max((similarity(m, r, span) for r in refs), default=0.0)
            score = q[m.id] - LAMBDA * redundancy
            if score > best_score:
                best_score, best = score, m
        if best is None:
            break
        picked.append(best)
    return picked


def build(members: list[PhotoInfo], keep: int | None = None, taste: Taste | None = None) -> Scene | None:
    if not members:
        return None
    ordered = sorted(members, key=lambda x: x.time_ms)
    k = keep if keep is not None else default_keep(sum(1 for m in ordered if not m.favorite))
    favorites = [m.id for m in ordered if m.favorite]
    picks = [m.id for m in pick(ordered, k, taste)]
    return Scene(ordered[0].id, ordered, picks + favorites, len(picks), favorites)


class SceneDetector:
    """与 Kotlin SceneDetector 对象对应的包装（算法为模块级函数）。"""
    GAP_MS = GAP_MS
    MIN_PHOTOS = MIN_PHOTOS
    MOVE_METERS = MOVE_METERS

    distance_meters = staticmethod(distance_meters)
    segment = staticmethod(segment)
    default_keep = staticmethod(default_keep)
    quality = staticmethod(quality)
    similarity = staticmethod(similarity)
    pick = staticmethod(pick)
    build = staticmethod(build)

"""VideoRules + VideoScenes：从 Kotlin core/Videos.kt 与 VideoScenes.kt 移植。"""
from __future__ import annotations

import math
from collections import defaultdict

from .grouping import Similarity
from .models import VideoInfo, VideoReason, VideoScene

MOSTLY = 0.8


def _mostly(n: int, total: int) -> bool:
    return total >= 3 and n >= math.ceil(total * MOSTLY)


def reasons(v: VideoInfo) -> list[tuple[str, bool]]:
    f = v.f
    out: list[tuple[str, bool]] = []
    if _mostly(f.dark_frames, f.frames):
        out.append(VideoReason.DARK)
    if _mostly(f.plain_frames, f.frames):
        out.append(VideoReason.PLAIN)
    if f.frames >= 3 and f.blurry_frames == f.frames:
        out.append(VideoReason.BLURRY)
    return out


def is_duplicate(a: VideoInfo, b: VideoInfo) -> bool:
    if abs(a.duration_ms - b.duration_ms) > 700:
        return False
    n = min(len(a.f.hashes), len(b.f.hashes))
    if n < 3:
        return False
    same = sum(1 for i in range(n) if (a.f.hashes[i] ^ b.f.hashes[i]).bit_count() <= 10)
    return same >= n - 1


def duplicates(videos: list[VideoInfo]) -> dict[int, int]:
    """返回 待删 id → 留下的 id。"""
    ordered = sorted(videos, key=lambda v: v.duration_ms)
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        r = x
        while r in parent and parent[r] != r:
            r = parent[r]
        return r

    for i, a in enumerate(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j].duration_ms - a.duration_ms <= 700:
            if is_duplicate(a, ordered[j]):
                parent[find(ordered[j].id)] = find(a.id)
            j += 1
    groups: dict[int, list[VideoInfo]] = defaultdict(list)
    for v in ordered:
        groups[find(v.id)].append(v)
    out: dict[int, int] = {}
    for g in groups.values():
        if len(g) < 2:
            continue
        keep = max(g, key=lambda v: (
            v.favorite, v.camera, -v.f.blurry_frames, v.width * v.height, v.size
        ))
        for v in g:
            if v.id != keep.id and not v.favorite:
                out[v.id] = keep.id
    return out


def looks_alike(a: VideoInfo, b: VideoInfo) -> bool:
    color = Similarity.color_distance(a.f.color, b.f.color)
    if color > 0.08:
        return False
    best = 64
    for x in a.f.hashes:
        for y in b.f.hashes:
            best = min(best, (x ^ y).bit_count())
    return best <= 14


def takes(videos: list[VideoInfo], max_gap_ms: int = 15 * 60_000) -> list[list[VideoInfo]]:
    ordered = sorted((v for v in videos if v.camera and v.f.frames > 0), key=lambda v: v.time_ms)
    out: list[list[VideoInfo]] = []
    cur: list[VideoInfo] = []
    for v in ordered:
        prev = cur[-1] if cur else None
        if prev and v.time_ms - (prev.time_ms + prev.duration_ms) <= max_gap_ms and looks_alike(prev, v):
            cur.append(v)
        else:
            if len(cur) >= 2:
                out.append(cur)
            cur = [v]
    if len(cur) >= 2:
        out.append(cur)
    return out


def target_bitrate(keep4k: bool, fps: float) -> int:
    base = 20_000_000 if keep4k else 8_000_000
    return int(base * 1.5) if fps > 45 else base


def estimate_size(duration_ms: int, source_bitrate: int, target: int) -> int:
    v = min(source_bitrate if source_bitrate > 0 else (1 << 62), target)
    return int((v + 128_000) * duration_ms / 8000)


def worth_compressing(size: int, estimated: int) -> bool:
    return estimated < size / 2 and size - estimated > 20_000_000


# ---------- 视频场景精选 ----------

SCENE_GAP_MS = 20 * 60_000
MIN_VIDEOS = 4


def scene_segment(videos: list[VideoInfo], gap_ms: int = SCENE_GAP_MS, minimum: int = MIN_VIDEOS) -> list[list[VideoInfo]]:
    ordered = sorted((v for v in videos if v.camera and v.f.frames > 0), key=lambda v: v.time_ms)
    out: list[list[VideoInfo]] = []
    cur: list[VideoInfo] = []
    for v in ordered:
        prev = cur[-1] if cur else None
        if prev and v.time_ms - (prev.time_ms + prev.duration_ms) > gap_ms:
            if len(cur) >= minimum:
                out.append(cur)
            cur = []
        cur.append(v)
    if len(cur) >= minimum:
        out.append(cur)
    return out


def default_scene_keep(n: int) -> int:
    if n <= 6:
        return 2
    if n <= 12:
        return 3
    return 4


def scene_quality(v: VideoInfo, aes_mean: float, aes_std: float) -> float:
    f = v.f
    frames = max(1, f.frames)
    dur = max(0.0, min(1.0, (v.duration_ms - 3000) / 27000))
    clear = 1 - f.blurry_frames / frames
    lit = 1 - (f.dark_frames + f.plain_frames) / frames
    aes = f.aesthetic
    aes_n = (
        max(0.0, min(1.0, 0.5 + 0.22 * (aes - aes_mean) / aes_std))
        if aes and aes > 0 and aes_std > 0 else 0.5
    )
    return (0.3 * dur + 0.2 * clear + 0.4 * aes_n + 0.1) * (0.3 + 0.7 * lit)


def scene_similarity(a: VideoInfo, b: VideoInfo, span: int) -> float:
    best = 64
    for x in a.f.hashes:
        for y in b.f.hashes:
            best = min(best, (x ^ y).bit_count())
    hash_sim = max(0.0, min(1.0, 1 - best / 32.0))
    color_sim = max(0.0, min(1.0, 1 - Similarity.color_distance(a.f.color, b.f.color) / 0.2))
    tau = max(180_000.0, span * 0.1)
    time_sim = math.exp(-abs(a.time_ms - b.time_ms) / tau)
    return 0.5 * hash_sim + 0.2 * color_sim + 0.3 * time_sim


def scene_pick(members: list[VideoInfo], k: int) -> list[VideoInfo]:
    if not members:
        return []
    known = [v.f.aesthetic for v in members if v.f.aesthetic and v.f.aesthetic > 0]
    mean = sum(known) / len(known) if known else 0.0
    std = math.sqrt(sum((x - mean) ** 2 for x in known) / len(known)) if len(known) >= 2 else 0.0
    q = {v.id: scene_quality(v, mean, std) for v in members}
    span = max(v.time_ms for v in members) - min(v.time_ms for v in members)
    favorites = [v for v in members if v.favorite]
    pool = [v for v in members if not v.favorite]
    picked: list[VideoInfo] = []
    while len(picked) < min(k, len(pool)):
        best = None
        best_score = float("-inf")
        for v in pool:
            if v in picked:
                continue
            refs = picked + favorites
            redundancy = max((scene_similarity(v, r, span) for r in refs), default=0.0)
            score = q[v.id] - 0.6 * redundancy
            if score > best_score:
                best_score, best = score, v
        if best is None:
            break
        picked.append(best)
    return picked


def scene_build(members: list[VideoInfo], keep: int | None = None) -> VideoScene | None:
    if not members:
        return None
    ordered = sorted(members, key=lambda v: v.time_ms)
    k = keep if keep is not None else default_scene_keep(sum(1 for v in ordered if not v.favorite))
    favorites = [v.id for v in ordered if v.favorite]
    picks = [v.id for v in scene_pick(ordered, k)]
    return VideoScene(ordered[0].id, ordered, picks + favorites, len(picks), favorites)

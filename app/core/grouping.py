"""Grouping + Ranker + BadShotRules：从 Kotlin core/Grouping.kt 移植。
新增：全库跨时间分组（cross_time）、忽略时间窗（ignore_time）。
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

from .models import (
    FaceInfo, GroupParams, ImageFeatures, PhotoInfo, RankedGroup, RankedPhoto, Taste,
)


class Similarity:
    @staticmethod
    def hash_distance(a: ImageFeatures, b: ImageFeatures) -> int:
        return (a.dhash ^ b.dhash).bit_count() + (a.vhash ^ b.vhash).bit_count()

    @staticmethod
    def color_distance(a: bytes, b: bytes) -> float:
        return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255.0)

    @classmethod
    def is_similar(cls, a: ImageFeatures, b: ImageFeatures, p: GroupParams) -> bool:
        h = cls.hash_distance(a, b)
        if h > p.loose_bits:
            return False
        c = cls.color_distance(a.color, b.color)
        return c <= p.max_color_dist * 2 if h <= p.strict_bits else c <= p.max_color_dist

    @staticmethod
    def same_aspect(a: PhotoInfo, b: PhotoInfo) -> bool:
        if min(a.width, a.height) <= 0 or min(b.width, b.height) <= 0:
            return True
        ra = max(a.width, a.height) / min(a.width, a.height)
        rb = max(b.width, b.height) / min(b.width, b.height)
        return abs(ra - rb) < 0.02

    @classmethod
    def is_duplicate(cls, a: PhotoInfo, b: PhotoInfo) -> bool:
        return (
            cls.hash_distance(a.features, b.features) <= 3
            and cls.color_distance(a.features.color, b.features.color) <= 0.02
            and cls.same_aspect(a, b)
        )


class DSU:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


class Grouper:
    @staticmethod
    def group(photos: list[PhotoInfo], p: GroupParams,
              text_sigs: dict[int, list[int]] | None = None) -> list[list[PhotoInfo]]:
        """分组。cross_time=True：全库跨时间按相似度归组（不限时间窗）。"""
        if len(photos) < 2:
            return []
        if p.cross_time:
            return Grouper.group_cross_time(photos, p, text_sigs)

        sorted_photos = sorted(photos, key=lambda x: x.time_ms)
        dsu = DSU(len(sorted_photos))
        text_sigs = text_sigs or {}

        # 1) 时间窗口内的相似照片；活跃组记住最近 6 张
        active: list[dict] = []
        for i, ph in enumerate(sorted_photos):
            active = [g for g in active if ph.time_ms - g["last"] <= p.max_gap_ms]
            best = None
            best_d = 1 << 30
            for g in active:
                if Similarity.hash_distance(sorted_photos[g["anchor"]].features, ph.features) > p.loose_bits + 10:
                    continue
                for m in g["recent"]:
                    o = sorted_photos[m]
                    if not Similarity.is_similar(o.features, ph.features, p):
                        continue
                    if Grouper._different_pages(text_sigs.get(o.id), text_sigs.get(ph.id)):
                        continue
                    d = Similarity.hash_distance(o.features, ph.features)
                    if d < best_d:
                        best_d, best = d, g
            if best is not None:
                dsu.union(i, best["anchor"])
                best["recent"].append(i)
                if len(best["recent"]) > 6:
                    best["recent"].popleft()
                best["last"] = ph.time_ms
            else:
                active.append({"anchor": i, "recent": deque([i]), "last": ph.time_ms})

        # 2) 跨时间的完全重复（dHash 4 段 16 位分桶）
        Grouper._union_duplicates(sorted_photos, dsu)

        return Grouper._collect(sorted_photos, dsu)

    @staticmethod
    def group_cross_time(photos: list[PhotoInfo], p: GroupParams,
                         text_sigs: dict[int, list[int]] | None = None) -> list[list[PhotoInfo]]:
        """全库跨时间找相似：跳过时间窗，按相似度百分比把全库归组。

        为控制 O(n²)，用 dHash 分块倒排索引缩小候选：
        - 相似度阈值 loose_bits 最大 38（128 bit 中），
          dHash 4 段各 16 bit，若总距离 ≤38 至少一段距离 ≤9，
          所以按每段低 12 bit 分桶能召回绝大多数候选。
        - 再对候选做完整的 is_similar 判断。
        """
        sorted_photos = sorted(photos, key=lambda x: x.time_ms)
        n = len(sorted_photos)
        dsu = DSU(n)
        text_sigs = text_sigs or {}

        buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, ph in enumerate(sorted_photos):
            h = ph.features.dhash
            for k in range(4):
                chunk = (h >> (k * 16)) & 0xFFFF
                # 用 12 bit 粗桶（每桶 ≈16 个精确值），提高召回
                buckets[(k, chunk >> 4)].append(i)

        seen_pairs: set[tuple[int, int]] = set()
        for ids in buckets.values():
            if len(ids) < 2 or len(ids) > 600:
                continue
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    a, b = ids[x], ids[y]
                    if a > b:
                        a, b = b, a
                    pair = (a, b)
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    if dsu.find(a) == dsu.find(b):
                        continue
                    pa, pb = sorted_photos[a], sorted_photos[b]
                    # 全库模式：严格用相似度阈值，不看时间
                    if Similarity.is_similar(pa.features, pb.features, p) and not Grouper._different_pages(
                            text_sigs.get(pa.id), text_sigs.get(pb.id)):
                        dsu.union(a, b)

        Grouper._union_duplicates(sorted_photos, dsu)
        return Grouper._collect(sorted_photos, dsu)

    @staticmethod
    def _union_duplicates(photos: list[PhotoInfo], dsu: DSU) -> None:
        buckets: dict[int, list[int]] = defaultdict(list)
        for i, ph in enumerate(photos):
            h = ph.features.dhash
            for k in range(4):
                chunk = (h >> (k * 16)) & 0xFFFF
                buckets[(k << 16) | chunk].append(i)
        for ids in buckets.values():
            if len(ids) < 2 or len(ids) > 300:
                continue
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    a, b = ids[x], ids[y]
                    if dsu.find(a) != dsu.find(b) and Similarity.is_duplicate(photos[a], photos[b]):
                        dsu.union(a, b)

    @staticmethod
    def _collect(photos: list[PhotoInfo], dsu: DSU) -> list[list[PhotoInfo]]:
        comps: dict[int, list[PhotoInfo]] = defaultdict(list)
        for i, ph in enumerate(photos):
            comps[dsu.find(i)].append(ph)
        return [sorted(g, key=lambda x: x.time_ms) for g in comps.values() if len(g) >= 2]

    @staticmethod
    def _different_pages(a: list[int] | None, b: list[int] | None) -> bool:
        if a is None or b is None or len(a) < 24 or len(b) < 24:
            return False
        from .screen_text import ScreenText
        return ScreenText.similarity(a, b) < 0.3

    @staticmethod
    def find_duplicates(photos: list[PhotoInfo]) -> list[list[PhotoInfo]]:
        """独立功能：指定目录里的重复图片（完全一样 + 近似重复）。"""
        dsu = DSU(len(photos))
        buckets: dict[int, list[int]] = defaultdict(list)
        for i, ph in enumerate(photos):
            h = ph.features.dhash
            for k in range(4):
                buckets[(k << 16) | ((h >> (k * 16)) & 0xFFFF)].append(i)
        for ids in buckets.values():
            if len(ids) < 2 or len(ids) > 300:
                continue
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    a, b = ids[x], ids[y]
                    if dsu.find(a) != dsu.find(b) and Similarity.is_duplicate(photos[a], photos[b]):
                        dsu.union(a, b)
        return Grouper._collect(photos, dsu)

    @staticmethod
    def find_faceless(photos: list[PhotoInfo], include_unknown: bool = False) -> list[PhotoInfo]:
        """独立功能：指定目录里没有人脸的图片。"""
        return [
            p for p in photos
            if p.faces is not None and (p.faces.count == 0 or (include_unknown and p.faces.min_eyes_open < 0))
        ]


class BadShotRules:
    BLUR_WITH_SUBJECT = [20.0, 30.0, 45.0]
    BLUR_UNIFORM = [30.0, 45.0, 70.0]
    SUBJECT_RATIO = 10.0
    MOTION_ANISOTROPY = 0.05

    BLURRY = "模糊"
    MAYBE_BLURRY = "可能模糊"
    DARK = "太暗"
    OVEREXPOSED = "过曝"
    PLAIN = "误拍"

    @staticmethod
    def excluded_from_grouping(f: ImageFeatures) -> bool:
        return f.std < 9.0 or (f.mean < 30.0 and f.p95 < 70.0)

    @staticmethod
    def has_bokeh(f: ImageFeatures) -> bool:
        return f.focus_ratio >= BadShotRules.SUBJECT_RATIO

    @staticmethod
    def blur_level(f: ImageFeatures, sensitivity: int) -> int:
        if f.peak_sharpness < 0:
            return 0
        lv = max(0, min(2, sensitivity))
        threshold = (
            BadShotRules.BLUR_WITH_SUBJECT[lv] if BadShotRules.has_bokeh(f)
            else BadShotRules.BLUR_UNIFORM[lv]
        )
        if f.peak_sharpness < threshold * 0.6:
            return 2
        if f.peak_sharpness < threshold:
            return 1
        if f.anisotropy < BadShotRules.MOTION_ANISOTROPY and f.peak_sharpness < BadShotRules.BLUR_UNIFORM[lv] * 3:
            return 1
        return 0

    @staticmethod
    def is_blurry(f: ImageFeatures, sensitivity: int) -> bool:
        return BadShotRules.blur_level(f, sensitivity) > 0

    @staticmethod
    def reasons(f: ImageFeatures, sensitivity: int) -> list[str]:
        out: list[str] = []
        plain = f.std < 9.0
        if plain:
            out.append(BadShotRules.PLAIN)
        if f.mean < 30.0 and f.p95 < 70.0:
            out.append(BadShotRules.DARK)
        if f.mean > 232.0 and f.bright_frac > 0.55:
            out.append(BadShotRules.OVEREXPOSED)
        if not plain and not out:
            level = BadShotRules.blur_level(f, sensitivity)
            if level == 2:
                out.append(BadShotRules.BLURRY)
            elif level == 1:
                out.append(BadShotRules.MAYBE_BLURRY)
        return out


class Ranker:
    SHARP_SCALE = 1.5
    SAME_FRAMING_BITS = 10
    AESTHETIC_MARGIN = 0.15

    @staticmethod
    def exposure_score(f: ImageFeatures) -> float:
        e = 1.0
        e -= min(1.0, f.bright_frac * 3) * 0.6
        e -= min(1.0, f.dark_frac * 2) * 0.4
        if f.mean < 50:
            e -= (50 - f.mean) / 50 * 0.4
        if f.mean > 215:
            e -= (f.mean - 215) / 40 * 0.4
        return max(0.0, min(1.0, e))

    @staticmethod
    def _face_score(fi: FaceInfo | None, max_faces: int) -> float:
        if fi is None:
            return 0.5
        ratio = 1.0 if max_faces == 0 else fi.count / max_faces
        eyes = 0.5 if fi.min_eyes_open < 0 else fi.min_eyes_open
        smile = 0.3 if fi.avg_smile < 0 else fi.avg_smile
        return 0.4 * ratio + 0.45 * eyes + 0.15 * smile

    @staticmethod
    def same_framing(a: PhotoInfo, b: PhotoInfo) -> bool:
        return Similarity.hash_distance(a.features, b.features) <= Ranker.SAME_FRAMING_BITS

    @staticmethod
    def rank(group: list[PhotoInfo], keep_count: int, taste: Taste | None = None) -> RankedGroup:
        taste = taste or Taste()
        members = sorted(group, key=lambda x: x.time_ms)
        n = len(members)
        pixels = [max(1, m.width * m.height) for m in members]
        max_pixels = max(pixels)
        res_spread = max_pixels / min(pixels)
        max_size = max(1, max(m.size for m in members))
        max_faces = max((m.faces.count if m.faces else 0) for m in members)

        sharp_log = [math.log(1 + max(0.0, m.features.sharpness)) for m in members]
        rel_sharp = []
        for i in range(n):
            top = sharp_log[i]
            for j in range(n):
                if i != j and Ranker.same_framing(members[i], members[j]):
                    top = max(top, sharp_log[j])
            rel_sharp.append(max(0.0, min(1.0, (sharp_log[i] - top) / Ranker.SHARP_SCALE + 1)))
        abs_sharp = []
        for m in members:
            lv = BadShotRules.blur_level(m.features, 1)
            abs_sharp.append(0.15 if lv == 2 else 0.6 if lv == 1 else 1.0)

        tech = []
        for i, m in enumerate(members):
            sharp_n = rel_sharp[i] * abs_sharp[i]
            expo = Ranker.exposure_score(m.features)
            if max_faces > 0:
                tech.append(0.55 * sharp_n + 0.15 * expo + 0.30 * Ranker._face_score(m.faces, max_faces))
            else:
                tech.append(0.80 * sharp_n + 0.20 * expo)

        known = [m.aesthetic for m in members if m.aesthetic_known]
        aes_known = len(known) >= 2
        aes_mean = sum(known) / len(known) if known else 0.0
        aes = [m.aesthetic if m.aesthetic_known else aes_mean for m in members]
        aes_max = max(aes) if aes_known else 0.0

        scores = []
        for i, m in enumerate(members):
            w = taste.aesthetic_weight
            quality = (
                (1 - w) * tech[i] + w * max(0.0, min(1.0, aes[i] - aes_max + 1))
                if aes_known else tech[i]
            )
            res = pixels[i] / max_pixels
            size_r = m.size / max_size
            s = (0.6 * quality + 0.4 * res) if res_spread > 1.3 else (0.92 * quality + 0.05 * res + 0.03 * size_r)
            scores.append(s - i * 0.0001)

        order = sorted(range(n), key=lambda i: -scores[i])
        keep_idx = set(order[:max(1, keep_count)])
        for i, m in enumerate(members):
            if m.favorite:
                keep_idx.add(i)
        best_idx = order[0]
        best = members[best_idx]

        dup_of_best = [
            i != best_idx and Similarity.is_duplicate(members[i], best) and Ranker._same_quality(members[i], best)
            for i in range(n)
        ]
        duplicate = all(i == best_idx or dup_of_best[i] for i in range(n))

        close = []
        for i in range(n):
            close.append(
                i not in keep_idx and not dup_of_best[i] and not Ranker.same_framing(members[i], best)
                and abs_sharp[i] == 1.0 and abs_sharp[best_idx] == 1.0
                and tech[i] >= tech[best_idx] - 0.12
                and (not aes_known or abs(aes[i] - aes[best_idx]) < Ranker.AESTHETIC_MARGIN)
            )

        ranked = []
        for i, m in enumerate(members):
            f = m.features
            tags: list[str] = []
            if i == best_idx:
                tags.append("保留原图" if duplicate else "最佳")
            if m.favorite:
                tags.append("已收藏")
            if i != best_idx:
                if dup_of_best[i]:
                    tags.append("压缩副本" if pixels[i] < pixels[best_idx] * 0.77 else "重复")
                elif close[i]:
                    tags.append(RankedGroup.CLOSE_TAG)
                else:
                    if abs_sharp[i] <= 0.15:
                        tags.append("模糊")
                    elif abs_sharp[i] < 1:
                        tags.append("可能模糊")
                    elif rel_sharp[i] < 0.73:
                        tags.append("更模糊")
                    fi = m.faces
                    if fi and fi.count > 0 and 0 <= fi.min_eyes_open <= 0.35:
                        tags.append("有人闭眼")
                    if fi and max_faces > 0 and fi.count < max_faces:
                        tags.append("少了人")
                    if f.bright_frac > 0.15:
                        tags.append("过曝")
                    if f.mean < 45:
                        tags.append("偏暗")
                    if pixels[i] < pixels[best_idx] * 0.77:
                        tags.append("分辨率低")
                    if aes_known and not Ranker.same_framing(m, best) and aes[best_idx] - aes[i] >= Ranker.AESTHETIC_MARGIN:
                        tags.append("没那张好看")
                    if not tags:
                        tags.append("相似")
            ranked.append(RankedPhoto(m, max(0, min(100, round(scores[i] * 100))), i in keep_idx, i == best_idx, tags, tech[i]))

        near_identical = all(
            i == best_idx or dup_of_best[i] or Ranker.same_framing(members[i], best)
            for i in range(n)
        )
        return RankedGroup(members[0].id, ranked, duplicate, near_identical)

    @staticmethod
    def _same_quality(a: PhotoInfo, b: PhotoInfo) -> bool:
        pa, pb = a.width * a.height, b.width * b.height
        if pa > 0 and pb > 0 and max(pa, pb) / min(pa, pb) > 1.3:
            return True
        d = abs(
            math.log(1 + max(0.0, a.features.sharpness))
            - math.log(1 + max(0.0, b.features.sharpness))
        )
        fa, fb = a.faces, b.faces
        if fa and fb and (fa.count != fb.count or abs(fa.min_eyes_open - fb.min_eyes_open) > 0.3):
            return False
        return d < 0.12

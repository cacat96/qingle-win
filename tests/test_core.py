"""核心算法验证：用生成的测试图片验证移植正确性。"""
from __future__ import annotations

import os
import sys
import tempfile
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.models import GroupParams, PhotoInfo, ImageFeatures, FaceInfo
from app.core.grouping import Similarity, Grouper, Ranker, BadShotRules
from app.core.screen_text import classify, signature, similarity as sig_sim, ShotKind
from app.core import videos as video_rules
from app.core.models import VideoInfo, VideoFeatures


def fake_features(seed=0, variant=0):
    rng = np.random.default_rng(seed)
    g = rng.integers(0, 255, (512, 512), dtype=np.uint8)
    if variant:
        g = np.clip(g.astype(int) + variant, 0, 255).astype(np.uint8)
    rgb = np.stack([g, g, g], axis=-1)
    from app.core.metrics import compute
    return compute(rgb)


def test_percent_mapping():
    p30 = GroupParams.for_percent(30, 120, 1)
    p65 = GroupParams.for_percent(65, 120, 1)
    p99 = GroupParams.for_percent(99, 120, 1)
    assert p30.strict_bits <= p65.strict_bits <= p99.strict_bits, "阈值未随百分比递增"
    assert p30.loose_bits <= p65.loose_bits <= p99.loose_bits, "loose 未递增"
    assert p30.max_color_dist <= p65.max_color_dist <= p99.max_color_dist, "颜色阈值未递增"
    print(f"[OK] 百分比映射 30%={p30.label} 65%={p65.label} 99%={p99.label}")


def test_duplicate_grouping():
    f1 = fake_features(1)
    f2 = fake_features(1, 2)  # 同图轻微变化
    f3 = fake_features(99)
    base = dict(time_ms=1000, width=1000, height=800, size=100000, favorite=False)
    p1 = PhotoInfo(id=1, path="a.jpg", features=f1, **base)
    p2 = PhotoInfo(id=2, path="b.jpg", features=f2, time_ms=2000, width=1000, height=800,
                   size=100000, favorite=False)
    p3 = PhotoInfo(id=3, path="c.jpg", features=f3, time_ms=3000, width=1000, height=800,
                   size=100000, favorite=False)
    groups = Grouper.find_duplicates([p1, p2, p3])
    assert any(any(m.id == 1 for m in g) and any(m.id == 2 for m in g) for g in groups), "重复图未归组"
    print(f"[OK] 重复图片分组：{len(groups)} 组")


def test_faceless():
    f = fake_features(3)
    with_face = PhotoInfo(id=1, path="a.jpg", time_ms=0, width=800, height=600, size=1000,
                          favorite=False, features=f, faces=FaceInfo(1, 0.9, 0.5))
    no_face = PhotoInfo(id=2, path="b.jpg", time_ms=0, width=800, height=600, size=1000,
                        favorite=False, features=f, faces=FaceInfo(0, -1, -1))
    unknown = PhotoInfo(id=3, path="c.jpg", time_ms=0, width=800, height=600, size=1000,
                        favorite=False, features=f, faces=None)
    result = Grouper.find_faceless([with_face, no_face, unknown])
    assert [p.id for p in result] == [2], "无人脸过滤错误"
    print("[OK] 无人脸图片过滤")


def test_cross_time():
    f = fake_features(7)
    base = dict(width=1000, height=800, size=100000, favorite=False, features=f)
    # 三张相似但相隔很远
    photos = [
        PhotoInfo(id=1, path="a.jpg", time_ms=0, **base),
        PhotoInfo(id=2, path="b.jpg", time_ms=10 * 86400_000, **base),
        PhotoInfo(id=3, path="c.jpg", time_ms=20 * 86400_000, **base),
    ]
    normal = Grouper.group(photos, GroupParams(strict_bits=14, loose_bits=30, max_color_dist=0.06))
    cross = Grouper.group(photos, GroupParams(strict_bits=14, loose_bits=30, max_color_dist=0.06,
                                              cross_time=True))
    assert len(cross) >= 1 and any(len(g) == 3 for g in cross), "跨时间归组失败"
    print(f"[OK] 全库跨时间分组：时间窗 {len(normal)} 组 → 跨时间 {len(cross)} 组")


def test_many_in_one_group():
    """回归：同一活跃组超过 6 张时 recent 用 deque.popleft，不得崩溃。"""
    f = fake_features(5)
    base = dict(width=1000, height=800, size=100000, favorite=False, features=f)
    photos = [
        PhotoInfo(id=i, path=f"img{i}.jpg", time_ms=i * 1000, **base)
        for i in range(1, 9)
    ]
    p = GroupParams(strict_bits=14, loose_bits=30, max_color_dist=0.06, max_gap_ms=600000)
    groups = Grouper.group(photos, p)
    assert len(groups) == 1 and len(groups[0]) == 8, f"8 张应归为 1 组，实际 {[len(g) for g in groups]}"
    print(f"[OK] 单组超过 6 张不崩溃：8 张 → {len(groups)} 组 {[len(g) for g in groups]}")


def test_text_classify():
    assert classify("居民身份证 公民身份号码 110101199001011234") == ShotKind.ID
    assert classify("付款码 向商家付款 123456") == ShotKind.PAY
    assert classify("验证码 382910 请勿告知他人") == ShotKind.CODE
    assert classify("取件码 3-2-8871 驿站") == ShotKind.PICKUP
    assert classify("登机牌 检票口 A12 航班 CA1234") == ShotKind.TICKET
    print("[OK] 截图文字分类")


def test_signature():
    a = signature("这是一页考试试卷的第一页内容" * 5)
    b = signature("这是一页考试试卷的第一页内容" * 5)
    c = signature("完全不同的另一份文档内容" * 5)
    assert sig_sim(a, b) > 0.9
    assert sig_sim(a, c) < 0.5
    print("[OK] 文字指纹区分不同页面")


def test_video_rules():
    vf = VideoFeatures(5, 0, 0, 0, [1, 2, 3, 4, 5], bytes(48))
    v1 = VideoInfo(id=1, time_ms=0, duration_ms=5000, size=1000, width=1920, height=1080,
                   camera=True, favorite=False, f=vf)
    v2 = VideoInfo(id=2, time_ms=1000, duration_ms=5000, size=900, width=1920, height=1080,
                   camera=True, favorite=False, f=vf)
    dup = video_rules.duplicates([v1, v2])
    assert dup.get(2) == 1, "重复视频检测失败"
    print("[OK] 视频重复检测")


if __name__ == "__main__":
    test_percent_mapping()
    test_duplicate_grouping()
    test_faceless()
    test_cross_time()
    test_many_in_one_group()
    test_text_classify()
    test_signature()
    test_video_rules()
    print("\n全部核心算法测试通过")

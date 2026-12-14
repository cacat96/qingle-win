"""人脸检测回归测试：YuNet 替代 Haar 后，不得把有人脸的照片判成无人脸。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.analysis import faces
from app.core.grouping import Grouper
from app.core.models import FaceInfo, GroupParams, ImageFeatures, PhotoInfo


def _fake_features():
    return ImageFeatures(0, 0, bytes(48), 0, 0, 100, 10, 0, 0, 100, 0, 0, 1)


def test_model_loaded():
    assert faces.model_ready(), "YuNet 模型文件缺失"
    assert faces._model_for_cv() is not None, "模型无法转换为 OpenCV 可读路径"
    print("[OK] YuNet 模型就绪")


def test_plain_image_has_no_face():
    fi = faces.detect("tests/sample/dark.jpg")
    assert fi is not None and fi.count == 0, f"纯色图误检人脸: {fi}"
    print("[OK] 纯色图判定无人脸")


def test_real_photos_with_faces():
    """本机设置 QINGLE_TEST_FACE_PHOTO 指向真实人像时，验证不再漏检。"""
    sample = os.environ.get("QINGLE_TEST_FACE_PHOTO", "")
    if not sample or not os.path.exists(sample):
        print("[SKIP] 未设置 QINGLE_TEST_FACE_PHOTO，跳过真实照片检测")
        return
    fi = faces.detect(sample)
    assert fi is not None and fi.count >= 1, f"真实人像漏检: {fi}"
    print(f"[OK] 真实人像检出 {fi.count} 张脸，睁眼 {fi.min_eyes_open:.2f}")


def test_failure_not_treated_as_faceless():
    """检测失败必须返回 None，不能被当成'确实没人'。"""
    orig = faces._detector
    faces._detector = lambda: None
    try:
        assert faces.detect("tests/sample/dark.jpg") is None
    finally:
        faces._detector = orig
    f = _fake_features()
    base = dict(time_ms=0, width=800, height=600, size=1000, favorite=False, features=f)
    unknown = PhotoInfo(id=1, path="fail.jpg", faces=None, **base)
    assert Grouper.find_faceless([unknown]) == [], "检测失败的照片不应进入无人脸列表"
    print("[OK] 检测失败不会被误判为无人脸")


def test_faceless_filter():
    f = _fake_features()
    base = dict(time_ms=0, width=800, height=600, size=1000, favorite=False, features=f)
    photos = [
        PhotoInfo(id=1, path="a.jpg", faces=FaceInfo(2, 0.8, -1), **base),
        PhotoInfo(id=2, path="b.jpg", faces=FaceInfo(0, -1, -1), **base),
        PhotoInfo(id=3, path="c.jpg", faces=None, **base),
    ]
    assert [p.id for p in Grouper.find_faceless(photos)] == [2]
    print("[OK] 无人脸过滤：只收录确认 0 脸的照片")


if __name__ == "__main__":
    test_model_loaded()
    test_plain_image_has_no_face()
    test_real_photos_with_faces()
    test_failure_not_treated_as_faceless()
    test_faceless_filter()
    print("\n人脸算法测试全部通过")

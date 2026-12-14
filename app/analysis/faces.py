"""人脸检测：OpenCV Zoo YuNet（深度学习），替代已失效的 Haar 级联。

- OpenCV 5.x wheel 不再附带 Haar XML，旧实现静默返回 0，导致所有人像被误判为"无人脸"。
- YuNet 支持侧脸、小脸、多人、遮挡，输出置信度与 5 点 landmarks。
- 处理 EXIF 旋转；HEIC/HEIF 通过 pillow-heif 回退解码。
- 检测失败返回 None（区别于确实无人脸的 FaceInfo(0,...)），避免把失败当结果。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading

import cv2
import numpy as np

from ..core.models import FaceInfo

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODEL_PATH = os.path.join(_ROOT, "models", "face_detection_yunet_2023mar.onnx")

SCORE_THRESHOLD = 0.6
NMS_THRESHOLD = 0.3
MAX_SIDE = 1280
TOP_K = 5000

_local = threading.local()
_heif_ready = False
_copy_lock = threading.Lock()


def _model_for_cv() -> str | None:
    """OpenCV 5.x ONNX 导入器在 Windows 无法读取中文路径，复制到 ASCII 临时目录。"""
    if not os.path.exists(_MODEL_PATH):
        return None
    if _MODEL_PATH.isascii():
        return _MODEL_PATH
    cache_dir = os.path.join(tempfile.gettempdir(), "qingle-win-models")
    dst = os.path.join(cache_dir, os.path.basename(_MODEL_PATH))
    with _copy_lock:
        os.makedirs(cache_dir, exist_ok=True)
        if (not os.path.exists(dst)
                or os.path.getsize(dst) != os.path.getsize(_MODEL_PATH)):
            shutil.copyfile(_MODEL_PATH, dst)
    return dst


def _detector():
    """每个线程一个检测器，避免多线程共享 cv2 dnn 实例。"""
    d = getattr(_local, "detector", None)
    if d is not None:
        return d
    model = _model_for_cv()
    if model is None:
        return None
    try:
        d = cv2.FaceDetectorYN_create(
            model, "", (MAX_SIDE, MAX_SIDE),
            SCORE_THRESHOLD, NMS_THRESHOLD, TOP_K,
        )
        _local.detector = d
        return d
    except Exception:
        return None


def model_ready() -> bool:
    return os.path.exists(_MODEL_PATH)


def _orientation(path: str) -> int:
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.getexif().get(274, 1) or 1
    except Exception:
        return 1


def _load(path: str) -> np.ndarray | None:
    try:
        buf = np.fromfile(path, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            img = _load_pillow(path)
        if img is None:
            return None
        ori = _orientation(path)
        if ori == 3:
            img = cv2.rotate(img, cv2.ROTATE_180)
        elif ori == 6:
            img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        elif ori == 8:
            img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img
    except Exception:
        return None


def _load_pillow(path: str) -> np.ndarray | None:
    global _heif_ready
    try:
        if not _heif_ready:
            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
            except ImportError:
                pass
            _heif_ready = True
        from PIL import Image
        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _eye_score(gray: np.ndarray, face: np.ndarray) -> float:
    """眼睛区域拉普拉斯能量 / 全脸能量，粗估睁眼程度。"""
    x, y, fw, fh = [int(v) for v in face[:4]]
    if fw <= 0 or fh <= 0:
        return -1.0
    ex = int((face[4] + face[6]) / 2)
    ey = int((face[5] + face[7]) / 2)
    eye_span = max(4, int(abs(face[4] - face[6]) * 0.55))
    x0, x1 = max(x, ex - eye_span), min(x + fw, ex + eye_span)
    y0, y1 = max(y, ey - eye_span // 2), min(y + fh, ey + eye_span // 2)
    if x1 <= x0 or y1 <= y0:
        return -1.0
    roi = gray[y0:y1, x0:x1]
    full = gray[y:y + fh, x:x + fw]
    if roi.size == 0 or full.size == 0:
        return -1.0
    ref = float(cv2.Laplacian(full, cv2.CV_64F).var())
    if ref <= 0:
        return -1.0
    return float(max(0.0, min(1.0, cv2.Laplacian(roi, cv2.CV_64F).var() / ref)))


def _smile_score(face: np.ndarray) -> float:
    """嘴角间距 / 脸宽，经验映射到 0..1。"""
    fw = float(face[2])
    if fw <= 0:
        return -1.0
    mouth = float(np.hypot(face[10] - face[12], face[11] - face[13]))
    return float(max(0.0, min(1.0, (mouth / fw - 0.28) / 0.20)))


def detect(path: str, score_threshold: float | None = None) -> FaceInfo | None:
    """检测人脸。返回 None 表示模型缺失/解码失败/异常（不可判定为无人脸）。"""
    d = _detector()
    if d is None:
        return None
    img = _load(path)
    if img is None:
        return None
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        scale = MAX_SIDE / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ih, iw = img.shape[:2]
    d.setInputSize((iw, ih))
    if score_threshold is not None:
        d.setScoreThreshold(max(0.1, min(0.95, score_threshold)))
    else:
        d.setScoreThreshold(SCORE_THRESHOLD)
    _, faces = d.detect(img)
    if faces is None or len(faces) == 0:
        return FaceInfo(0, -1.0, -1.0)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    eyes = [v for f in faces if (v := _eye_score(gray, f)) >= 0]
    smiles = [v for f in faces if (v := _smile_score(f)) >= 0]
    return FaceInfo(
        count=len(faces),
        min_eyes_open=min(eyes) if eyes else -1.0,
        avg_smile=sum(smiles) / len(smiles) if smiles else -1.0,
    )

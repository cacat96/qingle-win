"""美感评分：优先用 NIMA ONNX 模型（如提供），否则用规则打分。"""
from __future__ import annotations

import os
import numpy as np

from ..analysis.features import decode
from ..core.grouping import BadShotRules
from ..core.models import ImageFeatures

_session = None
MODEL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "nima.onnx")


def score(path: str, features: ImageFeatures | None = None) -> float | None:
    """返回 1..10 分；不知道返回 None。"""
    f = features
    if f is None:
        from ..analysis.features import image_features
        f = image_features(path)
    if f is None:
        return None

    if os.path.exists(MODEL_PATH):
        val = _onnx_score(path)
        if val is not None:
            return val

    return _rule_score(f)


def _rule_score(f: ImageFeatures) -> float:
    """无 AI 模型时的规则评分：清晰度、曝光、色彩丰富度、主体。"""
    from ..core.grouping import Ranker
    sharp = min(1.0, max(0.0, f.peak_sharpness / 100.0))
    expo = Ranker.exposure_score(f)
    color_rich = min(1.0, f.std / 60.0)
    focus = min(1.0, f.focus_ratio / 10.0)
    return 1.0 + 9.0 * (0.4 * sharp + 0.25 * expo + 0.2 * color_rich + 0.15 * focus)


def _onnx_score(path: str) -> float | None:
    global _session
    try:
        if _session is None:
            import onnxruntime as ort
            _session = ort.InferenceSession(MODEL_PATH, providers=["CPUExecutionProvider"])
        rgb = decode(path, 224)
        if rgb is None:
            return None
        inp = rgb.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        name = _session.get_inputs()[0].name
        out = _session.run(None, {name: inp})[0]
        probs = np.array(out).ravel()
        if probs.size >= 10:
            classes = np.arange(1, 11)
            return float((probs[:10] * classes).sum() / probs[:10].sum())
        return None
    except Exception:
        return None

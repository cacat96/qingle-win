"""中文 OCR：RapidOCR（ONNX Runtime 离线）。"""
from __future__ import annotations

from ..core.models import TextLayout
from ..core.screen_text import pixel_stats
from ..analysis.features import decode

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR
        _engine = RapidOCR()
    return _engine


def recognize(path: str) -> tuple[str, list[str], TextLayout | None]:
    """返回 (文字, 二维码内容列表, 版式)。兼容 RapidOCR 3.x 的 RapidOCROutput。"""
    try:
        engine = _get_engine()
        out = engine(path)
        # RapidOCR 3.x: RapidOCROutput(txts, boxes, scores)
        txts = getattr(out, "txts", None)
        boxes_raw = getattr(out, "boxes", None)
        scores = getattr(out, "scores", None)
        if txts is None:
            # 老版 (result, elapsed)
            result = out[0] if isinstance(out, (tuple, list)) else out
            if not result:
                return "", [], None
            pairs = [(it[0], str(it[1]), float(it[2])) for it in result]
        else:
            pairs = []
            for i, t in enumerate(txts):
                box = boxes_raw[i] if boxes_raw is not None and i < len(boxes_raw) else []
                score = float(scores[i]) if scores is not None and i < len(scores) else 1.0
                pairs.append((box, str(t), score))
        lines: list[str] = []
        boxes: list[tuple[list[list[float]], str, float]] = []
        for box, t, score in pairs:
            if score < 0.5 or not t.strip():
                continue
            lines.append(t)
            boxes.append((box, t, score))
        text = "\n".join(lines)
        layout = _layout(boxes, path)
        return text, [], layout
    except Exception:
        return "", [], None


def _layout(boxes: list, path: str) -> TextLayout | None:
    rgb = decode(path, 256)
    if rgb is None:
        return None
    h, w = rgb.shape[:2]
    px = [((int(r) << 16) | (int(g) << 8) | int(b)) for r, g, b in rgb.reshape(-1, 3)]
    green, background = pixel_stats(px)

    left = right = switches = times = 0
    text_boxes = []
    coverage_area = 0.0
    prev_side = 0
    for box, text, score in boxes:
        arr = np.array(box, dtype=float)
        x0, y0 = arr[:, 0].min(), arr[:, 1].min()
        x1, y1 = arr[:, 0].max(), arr[:, 1].max()
        l = int(x0 / w * 1000); t = int(y0 / h * 1000)
        r = int(x1 / w * 1000); b = int(y1 / h * 1000)
        n = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
        if n > 0:
            text_boxes.append((l, t, r, b, n))
            coverage_area += (r - l) * (b - t)
        if l < 300 and r < 780:
            left += 1
            side = -1
        elif l > 220 and r > 700:
            right += 1
            side = 1
        else:
            side = 0
        if side and prev_side and side != prev_side:
            switches += 1
        if side:
            prev_side = side
        import re
        if re.fullmatch(r"[\d:：]{4,6}", text.strip()):
            times += 1

    from ..core.models import TextBox
    return TextLayout(
        blocks=len(text_boxes),
        left=left, right=right, switches=switches,
        coverage=min(1.0, coverage_area / 1_000_000),
        times=times,
        boxes=[TextBox(*b) for b in text_boxes],
        wechat_green=green, background=background,
    )

"""视频分析：ffprobe 读元数据 + ffmpeg 抽帧。"""
from __future__ import annotations

import json
import os
import subprocess

import numpy as np

from ..core.metrics import compute as compute_metrics
from ..core.models import VideoFeatures


def _run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def probe(path: str) -> tuple[int, int, int]:
    """返回 (duration_ms, width, height)。失败返回 (0,0,0)。"""
    try:
        r = _run([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "json", path,
        ])
        if r.returncode != 0:
            return 0, 0, 0
        d = json.loads(r.stdout.decode("utf-8", "ignore"))
        stream = d.get("streams", [{}])[0]
        dur = int(float(d.get("format", {}).get("duration", 0)) * 1000)
        return dur, int(stream.get("width", 0)), int(stream.get("height", 0))
    except Exception:
        return 0, 0, 0


def extract_features(path: str) -> VideoFeatures | None:
    """在 10/30/50/70/90% 抽帧，按照片同样的方法算特征。"""
    dur, width, height = probe(path)
    if dur <= 0:
        return None
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            return None
        hashes: list[int] = []
        dark = plain = blurry = 0
        color = b""
        frames = 0
        for pct in (0.1, 0.3, 0.5, 0.7, 0.9):
            cap.set(cv2.CAP_PROP_POS_MSEC, dur * pct)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            h, w = frame.shape[:2]
            if max(w, h) > 512:
                scale = 512 / max(w, h)
                frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            f = compute_metrics(rgb)
            hashes.append(f.dhash)
            frames += 1
            if f.mean < 30 and f.p95 < 70:
                dark += 1
            if f.std < 9:
                plain += 1
            from ..core.grouping import BadShotRules
            if BadShotRules.blur_level(f, 1) >= 1:
                blurry += 1
            if pct == 0.5:
                color = f.color
        cap.release()
        return VideoFeatures(frames, dark, plain, blurry, hashes, color)
    except Exception:
        return None


def compress(path: str, output: str, keep_4k: bool = False, fps: float = 30.0) -> bool:
    """ffmpeg 压缩到 1080p H.265。成功返回 True。"""
    from ..core.videos import target_bitrate
    bitrate = target_bitrate(keep_4k, fps)
    scale = "3840:-2" if keep_4k else "1920:-2"
    cmd = [
        "ffmpeg", "-y", "-i", path,
        "-vf", f"scale='min({scale},iw)':-2",
        "-c:v", "libx265", "-b:v", str(bitrate), "-preset", "fast",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", output,
    ]
    try:
        r = _run(cmd, timeout=1800)
        return r.returncode == 0 and os.path.exists(output)
    except Exception:
        return False


def make_long_image(paths: list[str], output: str) -> bool:
    """拼长图：按传入顺序竖向拼接。"""
    try:
        from PIL import Image, ImageOps
        ims = []
        for p in paths:
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                ims.append(im.copy())
        if not ims:
            return False
        width = max(im.width for im in ims)
        scaled = []
        for im in ims:
            if im.width != width:
                h = int(im.height * width / im.width)
                im = im.resize((width, h), Image.Resampling.LANCZOS)
            scaled.append(im)
        total = sum(im.height for im in scaled)
        canvas = Image.new("RGB", (width, total), "white")
        y = 0
        for im in scaled:
            canvas.paste(im, (0, y))
            y += im.height
        canvas.save(output, quality=92)
        return True
    except Exception:
        return False

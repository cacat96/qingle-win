"""图像解码与特征提取。"""
from __future__ import annotations

import os
import numpy as np
from PIL import Image, ImageOps, ImageFile

from ..core.metrics import compute as compute_metrics, ANALYSIS_SIZE
from ..core.models import ImageFeatures

ImageFile.LOAD_TRUNCATED_IMAGES = True

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass


def decode(path: str, max_side: int = ANALYSIS_SIZE) -> np.ndarray | None:
    """解码图片，按 EXIF 旋转，缩放到最长边 max_side，返回 RGB ndarray。"""
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            elif im.mode == "L":
                im = im.convert("RGB")
            w, h = im.size
            if max(w, h) > max_side:
                scale = max_side / max(w, h)
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
            return np.asarray(im, dtype=np.uint8)
    except Exception:
        return None


def image_features(path: str) -> ImageFeatures | None:
    rgb = decode(path, ANALYSIS_SIZE)
    if rgb is None or min(rgb.shape[:2]) < 9:
        return None
    return compute_metrics(rgb)


def read_exif_time(path: str) -> int:
    """读取 EXIF DateTimeOriginal，返回毫秒时间戳；失败返回 0。"""
    try:
        from PIL.ExifTags import Base
        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return 0
            for tag_name in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
                tag = next((k for k, v in Base.__members__.items() if v.name == tag_name), None)
                if tag is None:
                    continue
                val = exif.get(getattr(Base, tag_name, 0))
                if not val:
                    continue
                import datetime
                try:
                    dt = datetime.datetime.strptime(str(val).strip("\0 "), "%Y:%m:%d %H:%M:%S")
                    return int(dt.timestamp() * 1000)
                except ValueError:
                    continue
    except Exception:
        pass
    return 0


def read_exif_gps(path: str) -> tuple[float, float]:
    try:
        from PIL.ExifTags import Base, GPSTags
        with Image.open(path) as im:
            gps = im.getexif().get_ifd(Base.GPSInfo)
            if not gps:
                return float("nan"), float("nan")
            def dms_to_deg(val, ref):
                d = float(val[0]); m = float(val[1]); s = float(val[2])
                deg = d + m / 60.0 + s / 3600.0
                return -deg if ref in ("S", "W") else deg
            lat_ref = gps.get(GPSTags.GPSLatitudeRef, "N")
            lng_ref = gps.get(GPSTags.GPSLongitudeRef, "E")
            lat = dms_to_deg(gps[GPSTags.GPSLatitude], lat_ref)
            lng = dms_to_deg(gps[GPSTags.GPSLongitude], lng_ref)
            return lat, lng
    except Exception:
        return float("nan"), float("nan")


def thumbnail(path: str, max_side: int = 320) -> np.ndarray | None:
    return decode(path, max_side)

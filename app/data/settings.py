"""设置：JSON 持久化，含新增的相似度百分比与全库跨时间开关。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, fields

SETTINGS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json")


@dataclass
class AppSettings:
    scan_dir: str = ""
    # 原有
    gap_sec: int = 120
    strictness: int = 1
    keep_per_group: int = 1
    blur_sensitivity: int = 1
    screenshot_days: int = 30
    big_video_mb: int = 300
    use_trash: bool = True
    auto_analyze: bool = True
    monthly_reminder: bool = True
    # Windows 版新增
    similarity_percent: int = 65
    cross_time: bool = False
    recursive: bool = True
    max_workers: int = 4
    aesthetic_enabled: bool = True
    ocr_enabled: bool = True
    face_enabled: bool = True
    include_video: bool = True
    exif_time: bool = True

    def save(self) -> None:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls) -> "AppSettings":
        if not os.path.exists(SETTINGS_FILE):
            return cls()
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            valid = {x.name for x in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in valid})
        except Exception:
            return cls()

    def update(self, **kwargs) -> "AppSettings":
        for k, v in kwargs.items():
            if hasattr(self, k):
                setattr(self, k, v)
        return self

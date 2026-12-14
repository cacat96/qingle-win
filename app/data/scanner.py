"""目录扫描：替代安卓的 MediaStore。读取指定目录里的照片和视频。"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".heif", ".gif", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".wmv", ".flv", ".webm"}

SCREEN_KEYWORDS = [
    "screenshot", "screen_shot", "screencap", "screenrecord", "screen_record", "screen recorder",
    "截屏", "截图", "录屏", "屏幕录制",
]
CAMERA_NAME = re.compile(r"^(IMG|VID|PXL|MVIMG|DSC|DSCN|PHOTO)_?\d", re.I)
SOURCES = [
    ("微信", ["weixin", "micromsg", "wechat", "微信"]),
    ("QQ", ["qq_images", "qqfile", "/qq", "QQ图片"]),
    ("小红书", ["xhs", "xiaohongshu", "小红书"]),
    ("得到", ["getnotes", "get_note", "得到"]),
    ("抖音", ["douyin", "aweme", "抖音"]),
    ("剪映", ["jianying", "剪映", "capcut"]),
    ("美图", ["meitu", "美图"]),
    ("浏览器", ["browser", "下载", "download"]),
]


@dataclass
class MediaFile:
    id: int
    path: str
    name: str
    size: int
    modified: int       # 秒
    is_video: bool
    mime: str
    rel_path: str
    duration_ms: int = 0

    @property
    def is_screenshot(self) -> bool:
        hay = f"{self.rel_path}|{self.name}".lower()
        return any(k in hay for k in SCREEN_KEYWORDS)

    @property
    def is_camera(self) -> bool:
        p = self.rel_path.replace("\\", "/").lower()
        if not re.search(r"(^|/)(dcim|camera|photos?|100media)/", p) and not CAMERA_NAME.match(self.name):
            return False
        return not any(k in p for k in ["xhs", "xiaohongshu", "jianying", "meitu"])

    @property
    def source(self) -> str:
        if self.is_screenshot:
            return "截图"
        if self.is_camera:
            return "相机"
        hay = f"{self.rel_path}|{self.name}".lower()
        return next((name for name, keys in SOURCES if any(k in hay for k in keys)), "其他")


def scan(directory: str, recursive: bool = True, include_video: bool = True,
         exclude_dirs: set[str] | None = None) -> list[MediaFile]:
    """扫描目录，返回按修改时间倒序的媒体文件列表。"""
    exclude_dirs = exclude_dirs or {"thumbs.db", ".git", "__pycache__", "node_modules"}
    out: list[MediaFile] = []
    counter = 0

    if not os.path.isdir(directory):
        return out

    def walk(root: str):
        nonlocal counter
        try:
            entries = list(os.scandir(root))
        except (PermissionError, OSError):
            return
        for entry in entries:
            if entry.name.lower() in exclude_dirs:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if recursive:
                        walk(entry.path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                ext = os.path.splitext(entry.name)[1].lower()
                is_video = ext in VIDEO_EXT
                if ext not in IMAGE_EXT and not (include_video and is_video):
                    continue
                st = entry.stat()
                if st.st_size < 1024:      # 忽略太小的图标/缩略图
                    continue
                counter += 1
                rel = os.path.relpath(entry.path, directory)
                mime = "video/mp4" if is_video else "image/" + ext.lstrip(".")
                out.append(MediaFile(
                    id=counter,
                    path=entry.path,
                    name=entry.name,
                    size=st.st_size,
                    modified=int(st.st_mtime),
                    is_video=is_video,
                    mime=mime,
                    rel_path=rel,
                ))
            except (PermissionError, OSError):
                continue

    walk(directory)
    return sorted(out, key=lambda m: -m.modified)

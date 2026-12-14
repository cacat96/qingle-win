"""数据模型：从 Kotlin core/ 与 data/ 移植，去掉 Android 依赖。"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ImageFeatures:
    """从 512px 缩图算出的特征。字段与 Kotlin ImageFeatures 一一对应。"""
    dhash: int
    vhash: int
    color: bytes               # 4x4 网格 x RGB = 48 字节
    sharpness: float
    global_sharpness: float
    mean: float
    std: float
    dark_frac: float
    bright_frac: float
    p95: float
    peak_sharpness: float
    focus_ratio: float
    anisotropy: float

    def without_sharpness(self) -> "ImageFeatures":
        return ImageFeatures(
            self.dhash, self.vhash, self.color, self.sharpness, self.global_sharpness,
            self.mean, self.std, self.dark_frac, self.bright_frac, self.p95,
            -1.0, 0.0, 1.0,
        )


@dataclass
class FaceInfo:
    count: int
    min_eyes_open: float = -1.0   # -1 = 无法判断
    avg_smile: float = -1.0


@dataclass
class PhotoInfo:
    id: int
    path: str
    time_ms: int
    width: int
    height: int
    size: int
    favorite: bool
    features: ImageFeatures
    faces: Optional[FaceInfo] = None
    aesthetic: Optional[float] = None      # 1..10
    text_sig: Optional[list[int]] = None
    lat: float = math.nan
    lng: float = math.nan
    mime: str = ""
    name: str = ""
    rel_path: str = ""
    is_screenshot: bool = False
    is_camera: bool = False
    source: str = ""
    modified: int = 0

    @property
    def aesthetic_known(self) -> bool:
        return self.aesthetic is not None and self.aesthetic > 0

    @property
    def has_location(self) -> bool:
        return not (math.isnan(self.lat) or math.isnan(self.lng))

    @property
    def max_side(self) -> int:
        return max(self.width, self.height)


@dataclass
class GroupParams:
    """分组参数。新增 percentage/ignore_time 两个 Windows 版扩展。"""
    max_gap_ms: int = 120_000
    strict_bits: int = 14
    loose_bits: int = 30
    max_color_dist: float = 0.06
    keep_count: int = 1
    # Windows 版新增
    ignore_time: bool = False
    cross_time: bool = False

    @staticmethod
    def for_strictness(level: int, gap_sec: int, keep: int) -> "GroupParams":
        if level == 0:
            return GroupParams(gap_sec * 1000, 10, 22, 0.045, keep)
        if level == 2:
            return GroupParams(gap_sec * 1000, 18, 38, 0.08, keep)
        return GroupParams(gap_sec * 1000, 14, 30, 0.06, keep)

    @staticmethod
    def for_percent(percent: int, gap_sec: int, keep: int,
                    ignore_time: bool = False, cross_time: bool = False) -> "GroupParams":
        """30%..99% → 连续阈值。

        映射依据原三档：
          很像   30% → strict 10 / loose 22 / color .045
          标准   65% → strict 14 / loose 30 / color .060
          宽松   99% → strict 18 / loose 38 / color .080
        在两点间线性插值，保证滑杆任何位置都有单调递增的相似度。
        """
        p = max(30, min(99, percent))
        if p <= 65:
            t = (p - 30) / 35.0
            strict = 10 + 4 * t
            loose = 22 + 8 * t
            color = 0.045 + 0.015 * t
        else:
            t = (p - 65) / 34.0
            strict = 14 + 4 * t
            loose = 30 + 8 * t
            color = 0.060 + 0.020 * t
        return GroupParams(
            max_gap_ms=gap_sec * 1000,
            strict_bits=round(strict),
            loose_bits=round(loose),
            max_color_dist=round(color, 4),
            keep_count=keep,
            ignore_time=ignore_time,
            cross_time=cross_time,
        )

    @property
    def label(self) -> str:
        return f"{self.strict_bits}/{self.loose_bits}/{self.max_color_dist:.3f}"


@dataclass
class RankedPhoto:
    photo: PhotoInfo
    score: int
    keep: bool
    best: bool
    tags: list[str] = field(default_factory=list)
    tech: float = 0.0


@dataclass
class RankedGroup:
    key: int
    members: list[RankedPhoto]
    duplicate: bool
    near_identical: bool = False

    CLOSE_TAG = "差不多"

    @property
    def start_time(self) -> int:
        return min(m.photo.time_ms for m in self.members)

    @property
    def suggested_delete(self) -> list[RankedPhoto]:
        return [m for m in self.members if not m.keep]

    @property
    def close_call(self) -> bool:
        return any(self.CLOSE_TAG in m.tags for m in self.members)


@dataclass
class Taste:
    aesthetic_weight: float = 0.35
    DEFAULT = 0.35

    @staticmethod
    def from_votes(aes: int, tech: int) -> "Taste":
        total = aes + tech
        if total == 0:
            return Taste()
        lean = (aes - tech) / (total + 6)
        return Taste(max(0.15, min(0.6, Taste.DEFAULT + 0.3 * lean)))


@dataclass
class TextBox:
    l: int
    t: int
    r: int
    b: int
    n: int

    def encode(self) -> str:
        return f"{self.l}.{self.t}.{self.r}.{self.b}.{self.n}"

    @staticmethod
    def decode(s: str) -> Optional["TextBox"]:
        parts = [int(x) for x in s.split(".") if x.lstrip("-").isdigit()]
        return TextBox(*parts) if len(parts) == 5 else None


@dataclass
class TextLayout:
    blocks: int
    left: int
    right: int
    switches: int = 0
    coverage: float = -1.0
    times: int = -1
    boxes: list[TextBox] = field(default_factory=list)
    wechat_green: int = -1
    background: int = -1

    @property
    def wechat_chat(self) -> bool:
        return self.wechat_green >= 5 and self.background >= 30

    @property
    def bubbles(self) -> bool:
        body = [b for b in self.boxes if b.t > 80 and b.b < 920]
        left = [b for b in body if b.l < 300 and b.r < 780]
        right = [b for b in body if b.l > 220 and b.r > 700 and not (b.l < 300 and b.r < 780)]
        if len(left) + len(right) < 3:
            return False
        side = any(
            min(a.b, c.b) - max(a.t, c.t) > 0.3 * min(a.b - a.t, c.b - c.t)
            for a in left for c in right
        )
        return not side and max(_aligned([b.l for b in left]), _aligned([b.r for b in right])) >= 0.75

    def encode(self) -> str:
        s = f"b={self.blocks};l={self.left};r={self.right};s={self.switches};a={int(self.coverage*100)}"
        if self.times >= 0:
            s += f";t={self.times}"
        if self.wechat_green >= 0:
            s += f";wg={self.wechat_green}"
        if self.background >= 0:
            s += f";bg={self.background}"
        if self.boxes:
            s += ";g=" + "|".join(b.encode() for b in self.boxes)
        return s

    @staticmethod
    def decode(s: Optional[str]) -> Optional["TextLayout"]:
        if not s:
            return None
        kv = {}
        for part in s.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v

        def gi(k: str, default: int = -1) -> int:
            try:
                return int(kv.get(k, default))
            except (ValueError, TypeError):
                return default

        boxes = [TextBox.decode(x) for x in kv.get("g", "").split("|") if x]
        return TextLayout(
            blocks=gi("b"), left=gi("l", 0), right=gi("r", 0), switches=gi("s", 0),
            coverage=gi("a") / 100.0 if "a" in kv else -1.0,
            times=gi("t", -1),
            boxes=[b for b in boxes if b is not None],
            wechat_green=gi("wg", -1), background=gi("bg", -1),
        )


def _aligned(v: list[int]) -> float:
    if len(v) < 2:
        return 0.0
    m = sorted(v)[len(v) // 2]
    return sum(1 for x in v if abs(x - m) <= 40) / len(v)


class ShotKind:
    ID = "证件"
    CHAT = "聊天记录"
    LONG_TEXT = "文章文字"
    DOC = "文件照片"
    TICKET = "票据行程"
    ORDER = "订单物流"
    PAY = "付款码"
    CODE = "验证码"
    PICKUP = "取件码"
    QR = "二维码"
    DISPOSABLE = {PAY, CODE, PICKUP, QR}
    IMPORTANT = {ID}


@dataclass
class ShotSession:
    ids: list[int]
    start_ms: int
    end_ms: int


@dataclass
class VideoFeatures:
    frames: int
    dark_frames: int
    plain_frames: int
    blurry_frames: int
    hashes: list[int]
    color: bytes
    aesthetic: Optional[float] = None


@dataclass
class VideoInfo:
    id: int
    time_ms: int
    duration_ms: int
    size: int
    width: int
    height: int
    camera: bool
    favorite: bool
    f: VideoFeatures
    path: str = ""
    name: str = ""


class VideoReason:
    DARK = ("黑屏或挡住了", True)
    PLAIN = ("误录：没拍到东西", True)
    DUPLICATE = ("重复保存", True)
    SHORT = ("不到 3 秒", True)
    BLURRY = ("可能全程模糊", False)
    TAKES = ("同一场景拍了好几段", False)


@dataclass
class VideoScene:
    key: int
    members: list[VideoInfo]
    keep: list[int]
    keep_count: int
    favorites: list[int] = field(default_factory=list)

    @property
    def start_time(self) -> int:
        return self.members[0].time_ms

    @property
    def end_time(self) -> int:
        return self.members[-1].time_ms + self.members[-1].duration_ms

    @property
    def total_duration_ms(self) -> int:
        return sum(v.duration_ms for v in self.members)


@dataclass
class Scene:
    key: int
    members: list[PhotoInfo]
    highlights: list[int]
    keep_count: int
    favorites: list[int] = field(default_factory=list)

    @property
    def start_time(self) -> int:
        return self.members[0].time_ms

    @property
    def end_time(self) -> int:
        return self.members[-1].time_ms

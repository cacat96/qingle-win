"""ScreenText：从 Kotlin core/ScreenText.kt 移植。"""
from __future__ import annotations

import re

from .models import TextLayout, ShotKind, ShotSession

ID_STRONG = ["居民身份证", "公民身份号码"]
ID_NUMBER = re.compile(r"(?<![0-9])([1-9][0-9]{16}[0-9Xx]|[0-9]{2}\*{12,16}[0-9Xx]{2})(?![0-9])")
ID_WEAK = [
    "银行卡号", "护照", "驾驶证", "行驶证", "社会保障卡", "居民户口簿", "常住人口登记卡",
    "营业执照", "统一社会信用代码", "不动产权证", "房屋所有权证", "结婚证", "出生医学证明", "学生证", "工作证",
]
PAY_WORDS = ["付款码", "收款码", "向商家付款", "付款给商家"]
CODE_WORDS = ["验证码", "校验码", "动态码", "动态密码"]
PICKUP_STRONG = ["取件码", "取餐码", "提货码", "取货码"]
PICKUP_PLACES = ["驿站", "丰巢", "快递柜", "快递超市"]
PICKUP_CODE = re.compile(r"\d{1,3}-\d{1,3}-\d{3,5}")
TICKET_STRONG = ["登机牌", "电子客票", "检票口", "12306", "价税合计", "电子发票", "行程单"]
TICKET_WEAK = ["车次", "座位号", "航班", "门票", "入场", "演出", "酒店", "发票", "小票", "收据", "合计金额", "出发", "到达"]
CAMERA_TICKET_WORDS = ["发票", "价税合计", "小票", "收据", "合计金额", "登机牌", "电子客票", "检票口", "门票"]
ORDER_STRONG = ["订单号", "订单编号", "运单号", "快递单号"]
ORDER_WEAK = ["实付", "退款", "物流", "已签收", "已发货", "待收货", "确认收货", "商品总价"]
CHAT_WORDS = ["撤回了一条消息", "[语音]", "[图片]", "[表情]", "[动画表情]", "拍了拍", "以下为新消息"]
VOICE_LINE = re.compile(r"^[^\w\d]{0,4}\d{1,2}\s*[\"“”″＂'’]{1,2}$")
WECHAT_CHAT_SCREEN = re.compile(r"com[._]tencent[._]mm[._].*(LauncherUI|ChattingUI)", re.I)
CHAT_TIME = re.compile(r"^(昨天|前天|星期[一二三四五六日天]|周[一二三四五六日天]|上午|下午|晚上|凌晨|中午|早上)\s*\d{1,2}[:：]\d{2}$")
CHAT_STAMP = re.compile(
    r"^((\d{4}年)?\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2}|昨天|前天|星期[一二三四五六日天]|周[一二三四五六日天])?"
    r"(上午|下午|晚上|凌晨|中午|早上)?\d{1,2}[:：]\d{2}$"
)
NOISE = re.compile(r"^(\d{1,2}[:：]\d{2}|\d{1,3}%|[45]G|HD|WiFi|Wi-Fi|\W{1,3})$", re.I)
STATUS_BAR = re.compile(r"^\d{1,2}[:：]\d{2}")
MIN_SIG = 24


def pixel_stats(px: list[int]) -> tuple[int, int]:
    if not px:
        return -1, -1
    green = 0
    buckets: dict[int, int] = {}
    for c in px:
        r, g, b = (c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF
        if g >= 215 and 125 <= r <= 185 and 85 <= b <= 130 and g - r >= 45:
            green += 1
        k = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4)
        buckets[k] = buckets.get(k, 0) + 1
    return green * 1000 // len(px), max(buckets.values()) * 100 // len(px)


def paper_fraction(color: bytes) -> float:
    if len(color) < 48:
        return -1.0
    n = 0
    for i in range(16):
        r, g, b = color[i * 3] & 0xFF, color[i * 3 + 1] & 0xFF, color[i * 3 + 2] & 0xFF
        if min(r, g, b) >= 140 and max(r, g, b) - min(r, g, b) <= 45:
            n += 1
    return n / 16.0


def _count_in(words: list[str], text: str) -> int:
    return sum(1 for w in words if w in text)


def clean_lines(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if len(line) < 2 or NOISE.fullmatch(line):
            continue
        if STATUS_BAR.search(line) and len(line) <= 14:
            continue
        good = sum(1 for c in line if c.isalnum())
        if good >= len(line) * 0.5:
            out.append(line)
    return out


def classify(text: str, codes: list[str] | None = None, layout: TextLayout | None = None,
             camera: bool = False, paper: float = -1.0, name: str = "") -> str | None:
    codes = codes or []
    t = text.replace(" ", "").replace("\n", "")
    coverage = layout.coverage if layout else -1.0
    lines = clean_lines(text)
    chars = sum(len(x) for x in lines)
    long_chars = sum(len(x) for x in lines if len(x) >= 10)
    paragraph = chars >= 150 and long_chars >= chars * 0.6
    is_id = (
        any(w in t for w in ID_STRONG) or bool(ID_NUMBER.search(t))
        or (any(w in t for w in ID_WEAK) and chars < 400 and not paragraph)
    )

    if camera:
        if is_id:
            return ShotKind.ID
        if any(w in t for w in CAMERA_TICKET_WORDS) and chars >= 30 and not paragraph and paper >= 0.3:
            return ShotKind.TICKET
        if chars >= 100 and (paragraph or len(lines) >= 8) and paper >= 0.45 and coverage >= 0.12:
            return ShotKind.DOC
        return None

    if is_id:
        return ShotKind.ID
    if any(w in t for w in PAY_WORDS):
        return ShotKind.PAY
    if any(w in t for w in CODE_WORDS) and re.search(r"\d{4,8}", t) and chars < 300:
        return ShotKind.CODE
    if any(w in t for w in PICKUP_STRONG) or (any(w in t for w in PICKUP_PLACES) and PICKUP_CODE.search(t)):
        return ShotKind.PICKUP
    if any(w in t for w in TICKET_STRONG) or (_count_in(TICKET_WEAK, t) >= 2 and not paragraph):
        return ShotKind.TICKET
    if any(w in t for w in ORDER_STRONG) or _count_in(ORDER_WEAK, t) >= 2:
        return ShotKind.ORDER
    if any(w in t for w in CHAT_WORDS):
        return ShotKind.CHAT
    if layout and layout.wechat_chat:
        return ShotKind.CHAT
    if sum(1 for line in text.splitlines() if VOICE_LINE.fullmatch(line.strip())) >= 2:
        return ShotKind.CHAT
    if WECHAT_CHAT_SCREEN.search(name):
        return ShotKind.CHAT
    if layout and (layout.times > 0 or any(CHAT_TIME.fullmatch(x) for x in lines)) and layout.bubbles:
        return ShotKind.CHAT
    if codes and chars < 150:
        return ShotKind.QR
    if paragraph and chars >= 200 and (coverage < 0 or coverage >= 0.2):
        return ShotKind.LONG_TEXT
    return None


def mask_numbers(text: str) -> str:
    return re.sub(r"[0-9Xx]{6,}",
                  lambda m: m.group(0)[:2] + "*" * (len(m.group(0)) - 4) + m.group(0)[-2:],
                  text)


def signature(text: str) -> list[int]:
    chars = [c for c in text if c.isalnum()]
    if len(chars) < 2:
        return []
    s = {ord(chars[i]) * 65599 + ord(chars[i + 1]) for i in range(len(chars) - 1)}
    return sorted(s)


def similarity(a: list[int], b: list[int]) -> float:
    if not a or not b:
        return 0.0
    i = j = common = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            common += 1
            i += 1
            j += 1
        elif a[i] < b[j]:
            i += 1
        else:
            j += 1
    return common / (len(a) + len(b) - common)


def different_pages(a: list[int] | None, b: list[int] | None) -> bool:
    if a is None or b is None or len(a) < MIN_SIG or len(b) < MIN_SIG:
        return False
    return similarity(a, b) < 0.3


def build_note(title: str, pages: list[str]) -> str:
    seen: set[str] = set()
    out = [title, ""]
    for i, text in enumerate(pages):
        lines = [x for x in clean_lines(text) if x not in seen]
        for line in lines:
            seen.add(line)
        if not lines:
            continue
        out.extend([f"— {i + 1} —", *lines, ""])
    return "\n".join(out).rstrip() + "\n"


def headline(text: str) -> str | None:
    return next((x for x in clean_lines(text) if 4 <= len(x) <= 30), None)


def split_sessions(shots: list[tuple[int, int, int, int]], gap_ms: int = 10 * 60_000,
                   min_count: int = 3) -> list[ShotSession]:
    """shots: (id, time_ms, width, height)"""
    ordered = sorted(shots, key=lambda s: s[1])
    out: list[ShotSession] = []
    cur: list[tuple[int, int, int, int]] = []

    def flush():
        nonlocal cur
        if len(cur) >= min_count:
            out.append(ShotSession([s[0] for s in cur], cur[0][1], cur[-1][1]))
        cur = []

    for s in ordered:
        prev = cur[-1] if cur else None
        if prev and (s[1] - prev[1] > gap_ms or s[2] != prev[2] or s[3] != prev[3]):
            flush()
        cur.append(s)
    flush()
    return sorted(out, key=lambda x: -x.start_ms)

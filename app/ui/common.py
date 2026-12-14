"""UI 公共组件与常量。"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt, QSize, QObject, Signal, QRunnable, QThreadPool
from PySide6.QtGui import QPixmap, QImage, QColor
from PySide6.QtWidgets import (
    QFrame, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QCheckBox,
    QSizePolicy, QWidget,
)

try:
    from shiboken6 import isValid as _qt_valid
except ImportError:  # pragma: no cover
    def _qt_valid(obj) -> bool:
        return True

GREEN = "#2FC4A0"
YELLOW = "#F6CC45"
BG = "#FFFFFF"
TEXT = "#1A1C1E"
SUBTEXT = "#8A9099"
BORDER = "#E8EBEF"

_thumb_cache: dict[tuple[str, int], QPixmap] = {}

# Qt 自身不支持 HEIC/HEIF（Windows 上没有任何插件），必须用 Pillow + pillow-heif 解码。
_heif_ready = False
_heif_lock = threading.Lock()


def _ensure_heif():
    global _heif_ready
    if not _heif_ready:
        with _heif_lock:
            if not _heif_ready:
                try:
                    import pillow_heif
                    pillow_heif.register_heif_opener()
                except Exception:
                    pass
                _heif_ready = True


def decode_thumb(path: str, size: int) -> QImage | None:
    """解码为正方形缩略图（居中裁剪 cover），含 HEIC/HEIF 与 EXIF 方向。可在后台线程调用。"""
    _ensure_heif()
    try:
        from PIL import Image, ImageOps, ImageFile
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)          # 处理手机照片横躺问题
            w, h = im.size
            if w <= 0 or h <= 0:
                return None
            # cover：先等比放大到短边 >= size，再居中裁成正方形，避免宽幅图只剩顶部一条
            scale = max(size / w, size / h)
            nw, nh = max(size, round(w * scale)), max(size, round(h * scale))
            im = im.resize((nw, nh), Image.LANCZOS)
            left, top = (nw - size) // 2, (nh - size) // 2
            im = im.crop((left, top, left + size, top + size))
            has_alpha = "A" in im.getbands()
            im = im.convert("RGBA" if has_alpha else "RGB")
            fmt = QImage.Format_RGBA8888 if has_alpha else QImage.Format_RGB888
            # QImage 不持有 bytes，必须 copy()
            return QImage(im.tobytes(), im.width, im.height, fmt).copy()
    except Exception:
        return None


def pixmap(path: str, size: int = 160) -> QPixmap:
    """同步取缩略图（兼容旧调用点）；优先走缓存，HEIC 也能正确显示。"""
    key = (path, size)
    pm = _thumb_cache.get(key)
    if pm is not None:
        return pm
    qimg = decode_thumb(path, size)
    pm = QPixmap.fromImage(qimg) if qimg is not None and not qimg.isNull() else _placeholder(size)
    _thumb_cache[key] = pm
    return pm


def _placeholder(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(QColor("#F0F2F5"))
    return pm


class _ThumbSignals(QObject):
    ready = Signal(str, int, QImage)


class _ThumbTask(QRunnable):
    def __init__(self, path: str, size: int, signals: _ThumbSignals):
        super().__init__()
        self.path, self.size, self.signals = path, size, signals

    def run(self):
        try:
            qimg = decode_thumb(self.path, self.size)
            if qimg is None:
                qimg = QImage()
            # 总是回传（含失败），让 _dispatch 清理 pending，避免永久占位
            self.signals.ready.emit(self.path, self.size, qimg)
        except RuntimeError:
            pass  # 应用退出时信号源已销毁，忽略即可


class ThumbLoader(QObject):
    """全局缩略图加载器：后台解码，避免几百张 HEIC 卡住界面。"""
    _instance: ThumbLoader | None = None

    @classmethod
    def instance(cls) -> ThumbLoader:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self._signals = _ThumbSignals()
        self._signals.ready.connect(self._dispatch)
        self._callbacks: dict[tuple[str, int], list] = {}
        self._pending: set[tuple[str, int]] = set()
        self._lock = threading.Lock()
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(max(2, min(8, os.cpu_count() or 4)))

    def load(self, path: str, size: int, callback):
        """callback(pixmap) 在 GUI 线程调用；已缓存则立即回调。"""
        key = (path, size)
        pm = _thumb_cache.get(key)
        if pm is not None:
            callback(pm)
            return
        with self._lock:
            self._callbacks.setdefault(key, []).append(callback)
            first = key not in self._pending
            if first:
                self._pending.add(key)
        if first:
            self.pool.start(_ThumbTask(path, size, self._signals))

    def _dispatch(self, path: str, size: int, qimg: QImage):
        key = (path, size)
        pm = None if qimg.isNull() else QPixmap.fromImage(qimg)
        with self._lock:
            if pm is not None:
                _thumb_cache[key] = pm
            callbacks = self._callbacks.pop(key, [])
            self._pending.discard(key)
        if pm is not None:
            for cb in callbacks:
                try:
                    cb(pm)
                except RuntimeError:
                    pass  # 目标 widget 已被销毁


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setStyleSheet(f"""
            QFrame#Card {{
                background: {BG};
                border: 1px solid {BORDER};
                border-radius: 10px;
            }}
        """)


def hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setStyleSheet(f"color: {BORDER};")
    return line


def section_title(text: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    t = QLabel(text)
    t.setStyleSheet(f"font-size: 20px; font-weight: 700; color: {TEXT};")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setStyleSheet(f"font-size: 12px; color: {SUBTEXT};")
        lay.addWidget(s)
    return w


class PhotoGrid(QFrame):
    """可选中的图片网格，支持拖拽框选。"""
    def __init__(self, items: list, on_click=None, thumb_size: int = 150, parent=None):
        super().__init__(parent)
        self.items = items
        self.selected: set[int] = set()
        self.on_click = on_click
        self.thumb_size = thumb_size
        self._cells: dict[int, QFrame] = {}
        self._pic_labels: dict[int, QLabel] = {}
        self._build()

    def _build(self):
        from PySide6.QtWidgets import QGridLayout
        lay = QGridLayout(self)
        lay.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.setSpacing(6)
        cols = max(1, 700 // self.thumb_size)
        for i, item in enumerate(self.items):
            cell = self._make_cell(i, item)
            lay.addWidget(cell, i // cols, i % cols)
            self._cells[i] = cell

    def _make_cell(self, index: int, item) -> QFrame:
        cell = QFrame()
        cell.setFixedSize(self.thumb_size, self.thumb_size)
        cell.setCursor(Qt.PointingHandCursor)
        cell.setStyleSheet(f"border: 2px solid {BORDER}; border-radius: 6px; background: #F7F8FA;")
        lay = QVBoxLayout(cell)
        lay.setContentsMargins(2, 2, 2, 2)
        pic = QLabel()
        pic.setAlignment(Qt.AlignCenter)
        self._pic_labels[index] = pic
        path = item.path if hasattr(item, "path") else item[0]
        ts = self.thumb_size - 12
        cached = _thumb_cache.get((path, ts))
        if cached is not None:
            pic.setPixmap(cached)
        else:
            pic.setPixmap(_placeholder(ts))
            ThumbLoader.instance().load(
                path, ts,
                lambda pm, lbl=pic: self._apply_thumb(lbl, pm),
            )
        lay.addWidget(pic)
        chk = QCheckBox(cell)
        chk.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        chk.setStyleSheet("QCheckBox::indicator { width: 18px; height: 18px; }")
        chk.setGeometry(6, 6, 20, 20)
        chk.show()
        cell._check = chk
        if hasattr(item, "tags") and item.tags:
            tag = QLabel("/".join(item.tags[:2]))
            tag.setStyleSheet(f"color: {GREEN}; font-size: 10px;")
            lay.addWidget(tag)
        cell.mousePressEvent = lambda e, idx=index: self.toggle(idx)
        return cell

    def _apply_thumb(self, label: QLabel, pm: QPixmap):
        if _qt_valid(label):
            label.setPixmap(pm)

    def toggle(self, index: int):
        if index in self.selected:
            self.selected.remove(index)
        else:
            self.selected.add(index)
        cell = self._cells.get(index)
        if cell:
            cell._check.setChecked(index in self.selected)
            cell.setStyleSheet(
                f"border: 2px solid {GREEN}; border-radius: 6px; background: #EAF8F4;"
                if index in self.selected else
                f"border: 2px solid {BORDER}; border-radius: 6px; background: #F7F8FA;"
            )
        if self.on_click:
            self.on_click(index)

    def select_all(self, value: bool = True):
        for i in list(self.selected):
            self.toggle(i)
        if value:
            for i in range(len(self.items)):
                if i not in self.selected:
                    self.toggle(i)


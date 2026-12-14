"""功能页面：相似照片、重复图片、无人脸、废片、场景精选等。"""
from __future__ import annotations

import os
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QListWidget, QListWidgetItem, QAbstractItemView, QCheckBox, QMessageBox,
    QFileDialog, QComboBox, QSplitter, QFrame,
)

from .common import GREEN, TEXT, SUBTEXT, BORDER, PhotoGrid, hline
from ..core.models import PhotoInfo, RankedGroup


class BasePage(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {BORDER if False else '#F7F8FA'};")
        self.app = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel(title)
        t.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {TEXT};")
        head.addWidget(t)
        head.addStretch()
        self.actions = QHBoxLayout()
        head.addLayout(self.actions)
        lay.addLayout(head)

        if subtitle:
            s = QLabel(subtitle)
            s.setStyleSheet(f"font-size: 12px; color: {SUBTEXT};")
            s.setWordWrap(True)
            lay.addWidget(s)

        self.content = QVBoxLayout()
        lay.addLayout(self.content, 1)

    def add_action(self, text: str, slot, primary=False):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {GREEN if primary else '#FFFFFF'};
                color: {'white' if primary else TEXT};
                border: 1px solid {GREEN if primary else BORDER};
                border-radius: 6px; padding: 7px 14px; font-weight: 600;
            }}
            QPushButton:hover {{ background: {'#28AE8E' if primary else '#F0F2F5'}; }}
        """)
        btn.clicked.connect(slot)
        self.actions.addWidget(btn)
        return btn

    def add_select_all(self):
        """给使用 PhotoGrid 的页面加“全选 / 全不选”切换按钮。"""
        self._select_all_btn = self.add_action("全选", self._on_select_all)
        return self._select_all_btn

    def _grids(self):
        grid = getattr(self, "grid", None)
        if grid is not None:
            return [grid]
        entries = getattr(self, "_entries", None)
        if entries:
            return [g for _, g in entries if hasattr(g, "select_all")]
        return []

    def _on_select_all(self):
        grids = self._grids()
        if not grids:
            return
        all_selected = all(len(g.selected) == len(g.items) for g in grids)
        for g in grids:
            g.select_all(not all_selected)
        self._sync_select_btn()

    def _sync_select_btn(self):
        btn = getattr(self, "_select_all_btn", None)
        if btn is None:
            return
        grids = self._grids()
        all_selected = bool(grids) and all(len(g.selected) == len(g.items) for g in grids)
        btn.setText("全不选" if all_selected else "全选")

    def info(self, text: str):
        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(f"color: {SUBTEXT}; font-size: 14px; padding: 40px;")
        self.content.addWidget(label)
        return label

    def set_app(self, app):
        self.app = app

    @property
    def library(self):
        return self.app.library if self.app else None


class SimilarPage(BasePage):
    def __init__(self):
        super().__init__("相似照片", "每组挑一张最好的；点照片切换删/留。拖动下方滑杆可调相似度。")
        self.add_action("全选建议删除", self._select_suggested)
        self.add_action("另存所选", self._save_selected)
        self.add_action("删除所选", self._delete_selected, primary=True)

    def refresh(self):
        self._clear()
        lib = self.library
        if not lib or not lib.groups:
            self.info("没有找到相似照片。可在设置里调高相似度百分比后重新分析。")
            return
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        lay = QVBoxLayout(container)

        for gi, group in enumerate(lib.groups):
            box = QFrame()
            box.setStyleSheet(f"border: 1px solid {BORDER}; border-radius: 8px; background: white;")
            bl = QVBoxLayout(box)
            head = QHBoxLayout()
            label = f"第 {gi+1} 组 · {len(group.members)} 张 · {'重复' if group.duplicate else '相似'}"
            lbl = QLabel(label)
            lbl.setStyleSheet(f"font-weight: 600; color: {TEXT};")
            head.addWidget(lbl)
            head.addStretch()
            delcount = QLabel(f"建议删除 {len(group.suggested_delete)} 张")
            delcount.setStyleSheet(f"color: {GREEN}; font-size: 11px;")
            head.addWidget(delcount)
            bl.addLayout(head)

            grid = QWidget()
            gl = QHBoxLayout(grid)
            gl.setAlignment(Qt.AlignLeft)
            for rp in group.members:
                cell = self._photo_cell(rp)
                gl.addWidget(cell)
            bl.addWidget(grid)
            lay.addWidget(box)

        scroll.setWidget(container)
        self.content.addWidget(scroll)

    def _photo_cell(self, rp):
        from .common import pixmap
        w = QFrame()
        w.setFixedWidth(160)
        w.setCursor(Qt.PointingHandCursor)
        border = GREEN if rp.keep else "#E74C3C"
        w.setStyleSheet(f"border: 2px solid {border}; border-radius: 6px; margin: 4px;")
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        pic = QLabel()
        pic.setPixmap(pixmap(rp.photo.path, 150))
        pic.setAlignment(Qt.AlignCenter)
        v.addWidget(pic)
        tags = QLabel(" / ".join(rp.tags[:2]) or f"{rp.score}分")
        tags.setStyleSheet(f"font-size: 10px; color: {GREEN if rp.keep else '#E74C3C'};")
        tags.setWordWrap(True)
        v.addWidget(tags)
        w.mousePressEvent = lambda e: self._toggle(rp)
        return w

    def _toggle(self, rp):
        rp.keep = not rp.keep
        if self.app:
            self.app.store.set_review(rp.photo.path, rp.keep)
        self.refresh()

    def _selected(self):
        lib = self.library
        if not lib:
            return []
        return [rp.photo for g in lib.groups for rp in g.members if not rp.keep]

    def _select_suggested(self):
        self.info("已按推荐选择；点击照片可改变删/留。")

    def _save_selected(self):
        self.app.save_as(self._selected())

    def _delete_selected(self):
        self.app.delete_files(self._selected())

    def _clear(self):
        while self.content.count():
            item = self.content.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()


class SimpleListPage(BasePage):
    """重复图片 / 无人脸 / 废片 / 美感排行 共用。"""
    def __init__(self, title, subtitle, kind):
        super().__init__(title, subtitle)
        self.kind = kind
        self.entries: list[tuple] = []
        self.add_select_all()
        self.add_action("另存所选", self._save_selected)
        self.add_action("删除所选", self._delete_selected, primary=True)

    def refresh(self):
        self._clear()
        self._sync_select_btn()
        lib = self.library
        if not lib:
            self.info("请先选择目录并分析。")
            return
        if self.kind == "duplicate":
            groups = lib.duplicates
            self.entries = [(g[0], g) for g in groups]
            if not groups:
                self.info("没有找到完全重复的图片。")
                return
        elif self.kind == "faceless":
            self.entries = [(p, [p]) for p in lib.faceless]
            if not lib.faceless:
                self.info("没有人脸的图片为 0，或尚未做人脸分析。")
                return
        elif self.kind == "bad":
            self.entries = [(p, [p]) for p, reasons in lib.bad]
            if not lib.bad:
                self.info("没有发现明显废片。")
                return
        elif self.kind == "aesthetic":
            self.entries = [(p, [p]) for p in lib.aesthetic_ranking]
            if not lib.aesthetic_ranking:
                self.info("还没有美感评分。")
                return
        else:
            self.entries = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        lay = QVBoxLayout(container)
        self.grid = PhotoGrid([p for p, _ in self.entries], thumb_size=150)
        lay.addWidget(self.grid)
        scroll.setWidget(container)
        self.content.addWidget(scroll)

    def _selected(self):
        return [self.entries[i][0] for i in self.grid.selected if i < len(self.entries)]

    def _save_selected(self):
        self.app.save_as(self._selected())

    def _delete_selected(self):
        self.app.delete_files(self._selected())

    def _clear(self):
        while self.content.count():
            item = self.content.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

"""图中其余功能页：刚拍的、分类相册、好评、截图笔记、视频整理、最近删除。"""
from __future__ import annotations

import os
from collections import defaultdict
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QMessageBox,
    QScrollArea, QWidget, QFrame, QFileDialog, QListWidget, QListWidgetItem,
    QTextEdit, QSplitter, QCheckBox,
)

from .common import GREEN, TEXT, SUBTEXT, BORDER, PhotoGrid
from .pages import BasePage
from ..core.models import ShotKind
from ..core.screen_text import build_note
from ..analysis.videos import make_long_image


class RecentPage(BasePage):
    """刚拍的：按时间排序的最新照片，低分/模糊标出。"""
    def __init__(self):
        super().__init__("刚拍的", "最近的照片按时间倒序；模糊、低分的排在后面供你扫一眼。")
        self.add_select_all()
        self.add_action("另存所选", self._save)
        self.add_action("删除所选", self._delete, primary=True)

    def refresh(self):
        self._clear()
        self._sync_select_btn()
        lib = self.library
        if not lib:
            self.info("请先分析目录。")
            return
        photos = sorted(lib.photos, key=lambda p: -p.time_ms)[:200]
        if not photos:
            self.info("没有照片。")
            return
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        c = QWidget()
        lay = QVBoxLayout(c)
        self.grid = PhotoGrid(photos, thumb_size=140)
        lay.addWidget(self.grid)
        scroll.setWidget(c)
        self.content.addWidget(scroll)

    def _selected(self):
        lib = self.library
        photos = sorted(lib.photos, key=lambda p: -p.time_ms)[:200] if lib else []
        return [photos[i] for i in self.grid.selected if i < len(photos)]

    def _save(self): self.app.save_as(self._selected())
    def _delete(self): self.app.delete_files(self._selected())

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


class ScenePage(BasePage):
    """场景精选：一组场景里挑 3-5 张精华。"""
    def __init__(self):
        super().__init__("场景精选", "同一地点连续拍的几十张，每个场景挑几张不重复的精华。")
        self.add_select_all()
        self.add_action("另存所选", self._save)
        self.add_action("删除所选", self._delete, primary=True)

    def refresh(self):
        self._clear()
        self._sync_select_btn()
        lib = self.library
        if not lib or not lib.scenes:
            self.info("没有发现场景（同一地点连续 10 张以上）。")
            return
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        c = QWidget()
        lay = QVBoxLayout(c)
        self._entries = []
        for si, sc in enumerate(lib.scenes):
            box = QFrame()
            box.setStyleSheet(f"border: 1px solid {BORDER}; border-radius: 8px; background: white;")
            bl = QVBoxLayout(box)
            bl.addWidget(QLabel(f"场景 {si+1} · {len(sc.members)} 张 · 保留 {len(sc.highlights)} 张"))
            grid = PhotoGrid(sc.members, thumb_size=130)
            bl.addWidget(grid)
            lay.addWidget(box)
            self._entries.append((sc, grid))
        scroll.setWidget(c)
        self.content.addWidget(scroll)

    def _selected(self):
        out = []
        for sc, grid in getattr(self, "_entries", []):
            for i in grid.selected:
                if i < len(sc.members) and sc.members[i].id not in sc.highlights:
                    out.append(sc.members[i])
        return out

    def _save(self): self.app.save_as(self._selected())
    def _delete(self): self.app.delete_files(self._selected())

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


class CategoriesPage(BasePage):
    """分类相册：证件、聊天记录、文章与文件、票据行程、订单物流、付款码等。"""
    def __init__(self):
        super().__init__("分类相册", "截图按识别出的文字自动分类；证件与好评不会被建议删除。")
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(lambda: self.refresh())
        self.actions.addWidget(self.combo)
        self.add_select_all()
        self.add_action("另存所选", self._save)
        self.add_action("删除所选", self._delete, primary=True)

    def refresh(self):
        self._clear()
        self._sync_select_btn()
        lib = self.library
        if not lib:
            self.info("请先分析目录（需开启 OCR）。")
            return
        kinds = defaultdict(list)
        for p in lib.photos:
            k = lib.shot_kinds.get(p.id)
            if k:
                kinds[k].append(p)
        if not kinds:
            self.info("还没有分类结果。确认已在设置里开启 OCR 并重新分析。")
            return
        current = self.combo.currentText()
        self.combo.blockSignals(True)
        self.combo.clear()
        order = [ShotKind.ID, ShotKind.CHAT, ShotKind.DOC, ShotKind.LONG_TEXT,
                 ShotKind.TICKET, ShotKind.ORDER, ShotKind.CODE, ShotKind.PAY,
                 ShotKind.PICKUP, ShotKind.QR]
        self.combo.addItems([f"{k} ({len(kinds[k])})" for k in order if k in kinds])
        if current in [self.combo.itemText(i) for i in range(self.combo.count())]:
            self.combo.setCurrentText(current)
        self.combo.blockSignals(False)

        sel = self.combo.currentText().split(" (")[0]
        photos = kinds.get(sel, [])
        if not photos:
            self.info("该分类为空。")
            return
        self._photos = photos
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        c = QWidget()
        lay = QVBoxLayout(c)
        lay.addWidget(QLabel(f"共 {len(photos)} 张"))
        self.grid = PhotoGrid(photos, thumb_size=150)
        lay.addWidget(self.grid)
        scroll.setWidget(c)
        self.content.addWidget(scroll)

    def _selected(self):
        return [getattr(self, "_photos", [])[i] for i in self.grid.selected]

    def _save(self): self.app.save_as(self._selected())
    def _delete(self): self.app.delete_files(self._selected())

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


class NotesPage(BasePage):
    """截图笔记：把连续截图整理成文字，并可拼成长图。"""
    def __init__(self):
        super().__init__("截图笔记", "连续截的一串图，整理成文字并拼成长图。")
        self.add_action("生成笔记文字", self._make_note)
        self.add_action("拼长图", self._make_long, primary=True)

    def refresh(self):
        self._clear()
        lib = self.library
        if not lib or not lib.sessions:
            self.info("没有发现连续截图串（至少 3 张、10 分钟内、同尺寸）。")
            return
        self.session_list = QListWidget()
        for i, sess in enumerate(lib.sessions):
            QListWidgetItem(
                f"第 {i+1} 串 · {len(sess.ids)} 张 · "
                f"{_fmt_time(sess.start_ms)} → {_fmt_time(sess.end_ms)}",
                self.session_list,
            )
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.session_list)
        split.addWidget(self.preview)
        split.setSizes([350, 600])
        self.content.addWidget(split)

    def _current(self):
        lib = self.library
        if not lib or not hasattr(self, "session_list"):
            return None, []
        row = self.session_list.currentRow()
        if row < 0 or row >= len(lib.sessions):
            return None, []
        sess = lib.sessions[row]
        texts = [lib.ocr_texts.get(i, "") for i in sess.ids]
        by_id = {p.id: p for p in lib.photos}
        photos = [by_id[i] for i in sess.ids if i in by_id]
        return texts, photos

    def _make_note(self):
        texts, _ = self._current()
        if not texts:
            QMessageBox.information(self, "提示", "请先选择一串截图。")
            return
        note = build_note("截图笔记", texts)
        self.preview.setPlainText(note)
        path, _ = QFileDialog.getSaveFileName(self, "保存笔记", "截图笔记.txt", "文本文件 (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(note)
            QMessageBox.information(self, "完成", f"已保存到 {path}")

    def _make_long(self):
        texts, photos = self._current()
        if not photos:
            QMessageBox.information(self, "提示", "请先选择一串截图。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存长图", "长图.jpg", "JPEG (*.jpg)")
        if not path:
            return
        ok = make_long_image([p.path for p in photos], path)
        QMessageBox.information(self, "完成" if ok else "失败",
                                f"已保存长图到 {path}" if ok else "拼图失败")

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


class VideosPage(BasePage):
    """视频整理：可删视频、重复、压缩、视频场景精选。"""
    def __init__(self):
        super().__init__("视频整理", "黑屏、误录、重复、短视频建议删除；4K 可压成 1080p H.265。")
        self.add_select_all()
        self.add_action("另存所选", self._save)
        self.add_action("删除所选", self._delete, primary=True)
        self.add_action("压缩选中视频", self._compress)

    def refresh(self):
        self._clear()
        self._sync_select_btn()
        lib = self.library
        if not lib or not lib.videos:
            self.info("没有发现视频。请确认目录中有视频并已分析。")
            return
        entries = []
        for item in lib.video_suggest:
            if isinstance(item, tuple) and len(item) == 2 and hasattr(item[0], "id"):
                v, reasons = item
                entries.append((v, "/".join(r[0] for r in reasons)))
        if not entries:
            self.info("没有可删的视频。")
            return
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        c = QWidget()
        lay = QVBoxLayout(c)
        lay.addWidget(QLabel(f"发现 {len(entries)} 个可整理视频"))
        self.grid = PhotoGrid([v for v, _ in entries], thumb_size=150)
        lay.addWidget(self.grid)
        scroll.setWidget(c)
        self.content.addWidget(scroll)
        self._entries = entries

    def _selected(self):
        return [self._entries[i][0] for i in self.grid.selected]

    def _save(self): self.app.save_as(self._selected())
    def _delete(self): self.app.delete_files(self._selected())

    def _compress(self):
        from ..analysis.videos import compress
        from ..core.videos import estimate_size, target_bitrate
        selected = self._selected()
        if not selected:
            QMessageBox.information(self, "提示", "请先选择视频。")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择压缩输出目录", self.app.settings.scan_dir)
        if not out_dir:
            return
        ok = 0
        for v in selected:
            out = os.path.join(out_dir, os.path.splitext(os.path.basename(v.path))[0] + "_压缩.mp4")
            if compress(v.path, out):
                ok += 1
        QMessageBox.information(self, "完成", f"成功压缩 {ok}/{len(selected)} 个视频")

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


class TrashPage(BasePage):
    """最近删除：列出删除记录，可恢复。"""
    def __init__(self):
        super().__init__("最近删除", "默认删除到 Windows 回收站；这里记录删除路径，支持恢复应用内回收站文件。")
        self.add_action("恢复选中", self._restore, primary=True)

    def refresh(self):
        self._clear()
        rows = self.app.store.all_trash()
        if not rows:
            self.info("回收站记录为空。")
            return
        self.rows = rows
        self.list = QListWidget()
        for r in rows:
            QListWidgetItem(f"{r['original']}  ·  {_fmt_time(int(r['deleted_at']) * 1000)}", self.list)
        self.content.addWidget(self.list)

    def _restore(self):
        if not hasattr(self, "list"):
            return
        row = self.list.currentRow()
        if row < 0:
            QMessageBox.information(self, "提示", "请先选择一条记录。")
            return
        ok, msg = self.app.actions.restore(self.rows[row]["path"])
        QMessageBox.information(self, "完成" if ok else "提示", msg)
        if ok:
            self.app.start_analysis()

    def _clear(self):
        while self.content.count():
            it = self.content.takeAt(0)
            if it.widget(): it.widget().deleteLater()


def _fmt_time(ms: int) -> str:
    import datetime
    try:
        return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ms)

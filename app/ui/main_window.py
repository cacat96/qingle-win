"""主窗口：侧边导航 + 功能页 + 分析进度。"""
from __future__ import annotations

import os
from PySide6.QtCore import Qt, QThread, Signal, QObject, QTimer
from PySide6.QtGui import QFont, QColor, QIcon
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QListWidget, QListWidgetItem, QFileDialog, QMessageBox,
    QProgressBar, QFrame, QInputDialog,
)

from .common import GREEN, YELLOW, TEXT, SUBTEXT, BORDER
from .pages import SimilarPage, SimpleListPage, BasePage
from .pages_extra import RecentPage, ScenePage, CategoriesPage, NotesPage, VideosPage, TrashPage
from .settings_page import SettingsPage
from ..data.settings import AppSettings
from ..data.store import AnalysisStore
from ..data.actions import FileActions
from ..analysis.analyzer import Analyzer, Library


class AnalysisWorker(QObject):
    progress = Signal(object)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, analyzer: Analyzer):
        super().__init__()
        self.analyzer = analyzer

    def run(self):
        try:
            lib = self.analyzer.analyze(lambda p: self.progress.emit(p))
            self.finished.emit(lib)
        except Exception as e:
            import traceback
            self.error.emit(traceback.format_exc())


class HomePage(BasePage):
    def __init__(self):
        super().__init__("轻了相册 · Windows", "所有分析在本机完成，照片不上传。选一个文件夹开始整理。")
        self.add_action("选择文件夹", self._choose_dir, primary=True)
        self.add_action("开始分析", self._analyze, primary=True)
        self.stat = QLabel("尚未选择目录")
        self.stat.setStyleSheet(f"font-size: 14px; color: {SUBTEXT};")
        self.content.addWidget(self.stat)

    def _choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择照片文件夹", self.app.settings.scan_dir or "")
        if d:
            self.app.settings.scan_dir = d
            self.app.settings.save()
            self.app.dir_label.setText(f"目录：{d}")
            self.refresh()

    def _analyze(self):
        self.app.start_analysis()

    def refresh(self):
        lib = self.library
        s = self.app.settings
        if not s.scan_dir:
            self.stat.setText("尚未选择目录 — 点右上角“选择文件夹”")
            return
        if not lib:
            self.stat.setText(f"目录：{s.scan_dir}\n点“开始分析”扫描照片。")
            return
        p = lib.params
        self.stat.setText(
            f"目录：{s.scan_dir}\n"
            f"照片 {len(lib.photos)} 张 · 总大小 {self.app.fmt_size(lib.photo_bytes)}\n"
            f"相似度 {s.similarity_percent}%（严格 {p.strict_bits}/宽松 {p.loose_bits}）· "
            f"{'全库跨时间' if s.cross_time else '时间窗内'}分组\n"
            f"相似组 {len(lib.groups)} · 重复组 {len(lib.duplicates)} · "
            f"无人脸 {len(lib.faceless)} · 废片 {len(lib.bad)} · 场景 {len(lib.scenes)}"
        )


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("轻了相册 · Windows 版")
        self.resize(1180, 780)
        self.settings = AppSettings.load()
        self.store = AnalysisStore()
        self.actions = FileActions(self.store)
        self.library: Library | None = None
        self.worker_thread = None
        self.worker = None
        self._build()

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        main = QHBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)

        # 侧边栏
        side = QFrame()
        side.setStyleSheet(f"background: #FFFFFF; border-right: 1px solid {BORDER};")
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 16, 10, 16)
        logo = QLabel("轻了相册")
        logo.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {GREEN}; padding: 4px 8px;")
        sl.addWidget(logo)
        self.dir_label = QLabel(f"目录：{self.settings.scan_dir or '未选择'}")
        self.dir_label.setStyleSheet(f"font-size: 11px; color: {SUBTEXT}; padding: 0 8px 12px;")
        self.dir_label.setWordWrap(True)
        sl.addWidget(self.dir_label)

        self.nav = QListWidget()
        self.nav.setStyleSheet(f"""
            QListWidget {{ border: none; font-size: 14px; }}
            QListWidget::item {{ padding: 11px 12px; border-radius: 6px; color: {TEXT}; }}
            QListWidget::item:selected {{ background: #E8F8F3; color: {GREEN}; font-weight: 700; }}
            QListWidget::item:hover {{ background: #F4F6F8; }}
        """)
        pages = [
            ("首页", "home"),
            ("刚拍的", "recent"),
            ("相似照片", "similar"),
            ("重复图片", "duplicate"),
            ("无人脸图片", "faceless"),
            ("废片", "bad"),
            ("场景精选", "scenes"),
            ("分类相册", "categories"),
            ("截图笔记", "notes"),
            ("美感排行", "aesthetic"),
            ("视频整理", "videos"),
            ("最近删除", "trash"),
            ("设置", "settings"),
        ]
        self.page_keys = []
        for label, key in pages:
            item = QListWidgetItem(label)
            self.nav.addItem(item)
            self.page_keys.append(key)
        self.nav.currentRowChanged.connect(self._switch_page)
        sl.addWidget(self.nav)
        main.addWidget(side)

        # 页面区
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()

        self.pages: dict[str, QWidget] = {}
        self.pages["home"] = HomePage()
        self.pages["recent"] = RecentPage()
        self.pages["similar"] = SimilarPage()
        self.pages["duplicate"] = SimpleListPage("重复图片", "内容相同的照片归为一组，可另存或删除。", "duplicate")
        self.pages["faceless"] = SimpleListPage("无人脸图片", "没有检测到人脸的照片。可另存或删除。", "faceless")
        self.pages["bad"] = SimpleListPage("废片", "模糊、太暗、过曝、误拍的照片。", "bad")
        self.pages["scenes"] = ScenePage()
        self.pages["categories"] = CategoriesPage()
        self.pages["notes"] = NotesPage()
        self.pages["aesthetic"] = SimpleListPage("美感排行", "美感分从低到高排列。", "aesthetic")
        self.pages["videos"] = VideosPage()
        self.pages["trash"] = TrashPage()
        self.pages["settings"] = SettingsPage()

        for key, page in self.pages.items():
            if hasattr(page, "set_app"):
                page.set_app(self)
            self.stack.addWidget(page)

        # 进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setStyleSheet(f"""
            QProgressBar {{ border: none; height: 6px; background: {BORDER}; border-radius: 3px; }}
            QProgressBar::chunk {{ background: {GREEN}; border-radius: 3px; }}
        """)
        self.status = QLabel("就绪")
        self.status.setStyleSheet(f"font-size: 11px; color: {SUBTEXT}; padding: 4px 12px;")
        rl.addWidget(self.progress_bar)
        rl.addWidget(self.status)
        rl.addWidget(self.stack, 1)
        main.addWidget(right, 1)

        self.nav.setCurrentRow(0)

    def _switch_page(self, row: int):
        if row < 0 or row >= len(self.page_keys):
            return
        key = self.page_keys[row]
        self.stack.setCurrentWidget(self.pages[key])
        if hasattr(self.pages[key], "refresh"):
            self.pages[key].refresh()

    def start_analysis(self):
        if not self.settings.scan_dir or not os.path.isdir(self.settings.scan_dir):
            QMessageBox.warning(self, "提示", "请先在设置或首页选择照片目录。")
            return
        if self.worker_thread and self.worker_thread.isRunning():
            return
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        analyzer = Analyzer(self.settings, self.store)
        analyzer.cancelled = False
        self.worker_thread = QThread(self)
        self.worker = AnalysisWorker(analyzer)
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.error.connect(self._on_error)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.error.connect(self.worker_thread.quit)
        self.worker_thread.start()

    def _on_progress(self, p):
        self.status.setText(f"{p.phase}  {p.done}/{p.total}")
        self.progress_bar.setMaximum(max(1, p.total))
        self.progress_bar.setValue(p.done)

    def _on_finished(self, lib: Library):
        self.library = lib
        self.progress_bar.setVisible(False)
        self.status.setText("分析完成")
        for page in self.pages.values():
            if hasattr(page, "refresh"):
                try:
                    page.refresh()
                except Exception:
                    pass

    def _on_error(self, msg: str):
        self.progress_bar.setVisible(False)
        self.status.setText("分析失败")
        QMessageBox.critical(self, "分析失败", msg[:2000])

    def save_as(self, photos: list):
        if not photos:
            QMessageBox.information(self, "提示", "请先选择图片。")
            return
        d = QFileDialog.getExistingDirectory(self, "选择另存到的文件夹", self.settings.scan_dir or "")
        if not d:
            return
        n, msg = self.actions.save_as([p.path for p in photos], d, "copy")
        QMessageBox.information(self, "完成", msg)

    def delete_files(self, photos: list):
        if not photos:
            QMessageBox.information(self, "提示", "请先选择图片。")
            return
        total = sum(getattr(p, "size", 0) or 0 for p in photos)
        msg = (f"即将删除 {len(photos)} 个文件（{self.fmt_size(total)}）。\n"
               f"方式：{'回收站（可恢复）' if self.settings.use_trash else '彻底删除（不可恢复）'}\n\n"
               "此操作不可逆，请确认已备份重要照片。是否继续？")
        reply = QMessageBox.warning(
            self, "删除确认", msg,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        n, freed, result = self.actions.delete([p.path for p in photos], self.settings.use_trash)
        QMessageBox.information(self, "完成", result)
        self.start_analysis()

    @staticmethod
    def fmt_size(n: float) -> str:
        for unit in ["B", "KB", "MB", "GB"]:
            if n < 1024:
                return f"{n:.1f} {unit}"
            n /= 1024.0
        return f"{n:.1f} TB"

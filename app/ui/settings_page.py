"""设置页：相似度百分比滑杆（30%-99%）、全库跨时间开关、其它阈值。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
    QCheckBox, QComboBox, QFileDialog, QScrollArea, QFrame, QSpinBox,
)

from .common import GREEN, TEXT, SUBTEXT, BORDER
from ..core.models import GroupParams


class SettingsPage(QWidget):
    settings_changed = Signal()

    def __init__(self):
        super().__init__()
        self.app = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)

        title = QLabel("设置")
        title.setStyleSheet(f"font-size: 24px; font-weight: 700; color: {TEXT};")
        lay.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        v = QVBoxLayout(container)
        v.setSpacing(14)

        # --- 相似度百分比（新增核心功能）---
        sim = self._group("相似度百分比（连续可调）", v)
        row = QHBoxLayout()
        self.pct_label = QLabel("65%")
        self.pct_label.setStyleSheet(f"font-size: 20px; font-weight: 700; color: {GREEN}; min-width: 60px;")
        self.thresh_label = QLabel("")
        self.thresh_label.setStyleSheet(f"font-size: 11px; color: {SUBTEXT};")
        row.addWidget(self.pct_label)
        row.addWidget(self.thresh_label, 1)
        sim.addLayout(row)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(30, 99)
        self.slider.setSingleStep(1)
        self.slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{ height: 6px; background: {BORDER}; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {GREEN}; width: 18px; height: 18px;
                margin: -6px 0; border-radius: 9px; }}
            QSlider::sub-page:horizontal {{ background: {GREEN}; border-radius: 3px; }}
        """)
        self.slider.valueChanged.connect(self._on_slider)
        sim.addWidget(self.slider)

        hint = QLabel("30% 最严格（只找几乎一样的），99% 最宽松（角度不同也算）。拖动即时映射到指纹阈值。")
        hint.setStyleSheet(f"font-size: 11px; color: {SUBTEXT};")
        hint.setWordWrap(True)
        sim.addWidget(hint)

        # --- 全库跨时间（新增核心功能）---
        time = self._group("全库跨时间找相似", v)
        self.cross = QCheckBox("开启后：不限于连拍时间窗，按相似度百分比把全相册所有相似图归组")
        self.cross.setStyleSheet(f"color: {TEXT};")
        self.cross.stateChanged.connect(self._on_changed)
        time.addWidget(self.cross)

        self.recursive = QCheckBox("扫描子文件夹")
        self.recursive.setStyleSheet(f"color: {TEXT};")
        self.recursive.stateChanged.connect(self._on_changed)
        time.addWidget(self.recursive)

        self.exif = QCheckBox("优先用 EXIF 拍摄时间（无则文件修改时间）")
        self.exif.setStyleSheet(f"color: {TEXT};")
        self.exif.stateChanged.connect(self._on_changed)
        time.addWidget(self.exif)

        # --- 分析能力 ---
        feat = self._group("分析能力", v)
        self.face = QCheckBox("人脸检测（用于“无人脸图片”与相似组推荐）")
        self.aes = QCheckBox("美感评分（规则/可选 NIMA 模型）")
        self.ocr = QCheckBox("中文 OCR 识字（截图分类、拼长图）")
        for cb in (self.face, self.aes, self.ocr):
            cb.setChecked(True)
            cb.setStyleSheet(f"color: {TEXT};")
            cb.stateChanged.connect(self._on_changed)
            feat.addWidget(cb)

        # --- 保留原有设置 ---
        other = self._group("其它", v)
        self.keep = QComboBox()
        self.keep.addItems(["1 张", "2 张", "3 张"])
        self.keep.currentIndexChanged.connect(self._on_changed)
        other.addWidget(self._row("每组保留", self.keep))

        self.blur = QComboBox()
        self.blur.addItems(["宽松", "标准", "严格"])
        self.blur.setCurrentIndex(1)
        self.blur.currentIndexChanged.connect(self._on_changed)
        other.addWidget(self._row("模糊判定", self.blur))

        self.days = QSpinBox()
        self.days.setRange(1, 365)
        self.days.valueChanged.connect(self._on_changed)
        other.addWidget(self._row("截图预选天数", self.days))

        self.trash = QCheckBox("删除时先进回收站（可恢复）")
        self.trash.setChecked(True)
        self.trash.setStyleSheet(f"color: {TEXT};")
        self.trash.stateChanged.connect(self._on_changed)
        other.addWidget(self.trash)

        # --- 扫描数据：导出/导入，跨版本复用 ---
        data = self._group("扫描数据（备份 / 换版本复用）", v)
        hint = QLabel("分析结果保存在本机 cache.db。导出成独立文件后，重装或换版本时导入，"
                      "已分析过的照片无需重新扫描；算法升级只补算变化的部分。")
        hint.setStyleSheet(f"font-size: 11px; color: {SUBTEXT};")
        hint.setWordWrap(True)
        data.addWidget(hint)
        self.data_stat = QLabel("")
        self.data_stat.setStyleSheet(f"font-size: 11px; color: {TEXT};")
        data.addWidget(self.data_stat)
        row = QHBoxLayout()
        self.btn_export = QPushButton("导出扫描数据…")
        self.btn_import = QPushButton("导入扫描数据…")
        for b in (self.btn_export, self.btn_import):
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"""
                QPushButton {{ background: white; color: {TEXT}; border: 1px solid {GREEN};
                    border-radius: 6px; padding: 7px 12px; font-weight: 600; }}
                QPushButton:hover {{ background: #F0F2F5; }}
            """)
        self.btn_export.clicked.connect(self._export_data)
        self.btn_import.clicked.connect(self._import_data)
        row.addWidget(self.btn_export)
        row.addWidget(self.btn_import)
        data.addLayout(row)

        v.addStretch()
        scroll.setWidget(container)
        lay.addWidget(scroll)

    def _group(self, title: str, parent) -> QVBoxLayout:
        box = QFrame()
        box.setStyleSheet(f"background: white; border: 1px solid {BORDER}; border-radius: 10px;")
        gl = QVBoxLayout(box)
        gl.setContentsMargins(14, 12, 14, 12)
        t = QLabel(title)
        t.setStyleSheet(f"font-weight: 700; font-size: 14px; color: {TEXT};")
        gl.addWidget(t)
        parent.addWidget(box)
        return gl

    def _row(self, label: str, widget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        l = QLabel(label)
        l.setStyleSheet(f"color: {TEXT};")
        h.addWidget(l)
        h.addStretch()
        h.addWidget(widget)
        return w

    def _on_slider(self, value: int):
        p = GroupParams.for_percent(value, 120, 1)
        self.pct_label.setText(f"{value}%")
        self.thresh_label.setText(f"严格 {p.strict_bits} bit / 宽松 {p.loose_bits} bit / 颜色 {p.max_color_dist:.3f}")
        self._on_changed()

    def _on_changed(self):
        if not self.app or not self.app.settings:
            return
        s = self.app.settings
        s.similarity_percent = self.slider.value()
        s.cross_time = self.cross.isChecked()
        s.recursive = self.recursive.isChecked()
        s.exif_time = self.exif.isChecked()
        s.face_enabled = self.face.isChecked()
        s.aesthetic_enabled = self.aes.isChecked()
        s.ocr_enabled = self.ocr.isChecked()
        s.keep_per_group = self.keep.currentIndex()
        s.blur_sensitivity = self.blur.currentIndex()
        s.screenshot_days = self.days.value()
        s.use_trash = self.trash.isChecked()
        s.save()
        self.settings_changed.emit()
        if self.app and hasattr(self.app, "status"):
            self.app.status.setText("设置已保存；相似度/分析选项改动后请点「开始分析」重新分组")

    def refresh(self):
        self._refresh_data_stat()

    def _export_data(self):
        from PySide6.QtWidgets import QMessageBox
        if not self.app or not self.app.store:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出扫描数据", "qingle-scan-data.db", "扫描数据 (*.db)"
        )
        if not path:
            return
        try:
            photos, videos = self.app.store.export_data(path)
            QMessageBox.information(self, "导出完成",
                                    f"已导出 {photos} 张照片、{videos} 个视频的分析结果。\n{path}")
            self._refresh_data_stat()
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))

    def _import_data(self):
        from PySide6.QtWidgets import QMessageBox
        if not self.app or not self.app.store:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "导入扫描数据", "", "扫描数据 (*.db)"
        )
        if not path:
            return
        try:
            photos, videos = self.app.store.import_data(path, merge=True)
            QMessageBox.information(
                self, "导入完成",
                f"已合并数据，当前共 {photos} 张照片、{videos} 个视频。\n"
                "已分析过的照片直接复用；算法版本有变化的部分会在下次“开始分析”时自动补算。")
            self._refresh_data_stat()
            if self.app.status:
                self.app.status.setText("数据已导入；点「开始分析」加载结果")
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e))

    def _refresh_data_stat(self):
        if not self.app or not self.app.store:
            return
        st = self.app.store.data_stats()
        self.data_stat.setText(
            f"当前缓存：照片 {st.get('photos', 0)} · 视频 {st.get('videos', 0)} · "
            f"评价 {st.get('reviews', 0)} · 删除记录 {st.get('trash', 0)}"
        )

    def set_app(self, app):
        self.app = app
        s = app.settings
        self.slider.setValue(s.similarity_percent)
        self._on_slider(s.similarity_percent)
        self.cross.setChecked(s.cross_time)
        self.recursive.setChecked(s.recursive)
        self.exif.setChecked(s.exif_time)
        self.face.setChecked(s.face_enabled)
        self.aes.setChecked(s.aesthetic_enabled)
        self.ocr.setChecked(s.ocr_enabled)
        self.keep.setCurrentIndex(max(0, min(2, s.keep_per_group - 1)))
        self.blur.setCurrentIndex(max(0, min(2, s.blur_sensitivity)))
        self.days.setValue(s.screenshot_days)
        self.trash.setChecked(s.use_trash)
        self._refresh_data_stat()

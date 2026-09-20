# Copyright (C) 2026 张小鱼
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import shutil
from PyPDF2 import PdfReader, PdfWriter
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox, 
    QComboBox, QSizePolicy
)
from core.utils import get_group_key, get_unique_file_path


class MergePanel(QWidget):
    changed = Signal()

    def __init__(self):
        """初始化设置面板"""
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        row_group = QHBoxLayout()
        self.group_combo = QComboBox()
        self.group_combo.addItems(["按文件名前缀长度", "每 N 个一组", "按文件夹", "所有文件"])
        self.group_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.prefix_spin = QSpinBox()
        self.prefix_spin.setRange(1, 50)
        self.prefix_spin.setValue(9)
        self.prefix_spin.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(2, 9999)
        self.interval_spin.setValue(5)
        self.interval_spin.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        row_group.addWidget(QLabel("分组方式:"))
        row_group.addWidget(self.group_combo, 1)
        row_group.addWidget(self.prefix_spin, 1)
        row_group.addWidget(self.interval_spin, 1)
        layout.addLayout(row_group)

        row_bookmark = QHBoxLayout()
        self.bookmark_combo = QComboBox()
        self.bookmark_combo.addItems(["添加文件名为书签", "保留源文档书签", "无书签"])
        self.bookmark_combo.setCurrentIndex(0)
        self.bookmark_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_bookmark.addWidget(QLabel("书签选项:"))
        row_bookmark.addWidget(self.bookmark_combo, 1)
        layout.addLayout(row_bookmark)

        layout.addStretch()

        self.group_combo.currentIndexChanged.connect(self._toggle_options)
        self.group_combo.currentIndexChanged.connect(self.changed)
        self.prefix_spin.valueChanged.connect(self.changed)
        self.interval_spin.valueChanged.connect(self.changed)
        self.bookmark_combo.currentIndexChanged.connect(self.changed)

        self._toggle_options()

    def _toggle_options(self):
        """分组方式切换"""
        mode = self.group_combo.currentIndex()
        self.prefix_spin.setVisible(mode == 0)
        self.interval_spin.setVisible(mode == 1)


def build_panel() -> QWidget:
    """构建面板实例"""
    return MergePanel()


def collect_settings(panel: MergePanel) -> dict:
    """收集面板设置"""
    return {
        "group": panel.group_combo.currentIndex(),
        "prefix": panel.prefix_spin.value(),
        "interval": panel.interval_spin.value(),
        "bookmark_mode": panel.bookmark_combo.currentIndex(),
    }


def prepare_preview(items, settings):
    """生成预览信息"""
    group = settings.get("group", 0)
    prefix = settings.get("prefix", 9)
    interval = settings.get("interval", 5)
    bookmark_mode = settings.get("bookmark_mode", 0)
    bookmark_names = ["添加文件名为书签", "保留源文档书签", "无书签"]
    file_paths = [it.input_path for it in items]
    groups = {}
    for it in items:
        key = get_group_key(it.input_path, group, prefix, interval, file_paths)
        groups.setdefault(key, []).append(it.input_path)
    
    for it in items:
        key = get_group_key(it.input_path, group, prefix, interval, file_paths)
        display_key = "全部" if key == "__all__" else (os.path.basename(key) if group == 2 else key)
        it.preview_extra = {
            "A": f"合并：组「{display_key}」共 {len(groups[key])} 个PDF，书签：{bookmark_names[bookmark_mode]}"
        }
        it.preview_extra["group_key"] = display_key


def _copy_bookmarks(reader, writer, offset, parent=None):
    """递归复制源PDF所有书签到目标PDF，页码自动偏移"""
    outline = reader.outline
    if callable(outline):
        outline = outline()
    if not outline:
        return
    for item in outline:
        try:
            page_num = reader.get_destination_page_number(item)
            if page_num is not None:
                page_num += offset
            else:
                page_num = offset
        except Exception:
            page_num = offset
        title = getattr(item, 'title', None)
        if title is None:
            title = item.get('/Title', '未命名') if isinstance(item, dict) else '未命名'
        bookmark = writer.add_outline_item(title, page_num, parent=parent)
        children = getattr(item, 'children', None)
        if children:
            if callable(children):
                children = children()
            for child in children:
                _copy_bookmarks(reader, writer, offset, parent=bookmark)


def _add_filename_bookmarks(writer, file_paths, page_starts):
    """为每个文件添加文件名书签（一级）"""
    for i, file_path in enumerate(file_paths):
        base_name = os.path.splitext(os.path.basename(file_path))[0]
        writer.add_outline_item(base_name, page_starts[i], parent=None)


def run_batch(items, settings, get_output_dir, get_output_name_for_group,
              log_callback=None, progress_callback=None, stop_check=None):
    """批量合并 PDF（支持三种书签模式）"""
    if not items:
        return []
    group = settings.get("group", 0)
    prefix = settings.get("prefix", 9)
    interval = settings.get("interval", 5)
    bookmark_mode = settings.get("bookmark_mode", 0)
    output_files = []
    file_paths = [it.input_path for it in items]
    groups = {}
    for item in items:
        key = get_group_key(item.input_path, group, prefix, interval, file_paths)
        groups.setdefault(key, []).append(item)
    processed = 0
    for group_key, group_items in groups.items():
        if stop_check and stop_check():
            if log_callback:
                log_callback("⛔ 用户终止任务")
            break
        if progress_callback:
            progress_callback(int(processed / len(groups) * 100))
        out_dir = get_output_dir(group_items[0])
        if group_key == "__all__":
            base_name = get_output_name_for_group("全部")
        elif group == 2:
            base_name = get_output_name_for_group(os.path.basename(group_key))
        else:
            base_name = get_output_name_for_group(group_key)
        if not base_name.endswith(".pdf"):
            base_name = f"{base_name}.pdf"
        base, ext = os.path.splitext(base_name)
        out_path = get_unique_file_path(out_dir, base, ext)
        if len(group_items) == 1:
            shutil.copy2(group_items[0].input_path, out_path)
            for fi in group_items:
                fi.status = "完成"
                fi.output_name = os.path.basename(out_path)
                fi.output_dir = out_dir
            output_files.append(out_path)
            processed += 1
            continue
        writer = PdfWriter()
        page_offset = 0
        page_starts = [] 
        file_paths_for_bookmark = [] 
        try:
            for fi in group_items:
                if stop_check and stop_check():
                    if log_callback:
                        log_callback("⛔ 用户终止任务")
                    break
                reader = PdfReader(fi.input_path)
                file_paths_for_bookmark.append(fi.input_path)
                page_starts.append(page_offset)
                for page in reader.pages:
                    writer.add_page(page)
                page_offset += len(reader.pages)
            if bookmark_mode == 0:
                _add_filename_bookmarks(writer, file_paths_for_bookmark, page_starts)
            elif bookmark_mode == 1:
                offset = 0
                for fi in group_items:
                    reader = PdfReader(fi.input_path)
                    _copy_bookmarks(reader, writer, offset, parent=None)
                    offset += len(reader.pages)
            with open(out_path, "wb") as f:
                writer.write(f)
            for fi in group_items:
                fi.status = "完成"
                fi.output_name = os.path.basename(out_path)
                fi.output_dir = out_dir
            output_files.append(out_path)
            if log_callback:
                log_callback(f"✅ 组「{group_key}」合并完成（{len(group_items)} 个文件）")
        except Exception as e:
            if log_callback:
                log_callback(f"❌ 组「{group_key}」合并失败：{e}")
            for fi in group_items:
                fi.status = "错误"
            raise
        processed += 1
    if log_callback:
        log_callback("✅ 全部合并完成！")
    return output_files


def run_task(file_item, settings):
    """合并不支持单任务模式"""
    raise NotImplementedError("合并功能请使用 run_batch，不要使用 run_task")
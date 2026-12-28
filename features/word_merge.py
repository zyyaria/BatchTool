# Copyright (C) 2026 张小鱼
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import sys
import time
import shutil
import tempfile
import subprocess
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QSpinBox, QSizePolicy
)

from core.utils import get_group_key, get_unique_file_path


class WordMergePanel(QWidget):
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

        layout.addStretch()

        self.group_combo.currentIndexChanged.connect(self._toggle_options)
        self.group_combo.currentIndexChanged.connect(self.changed)
        self.prefix_spin.valueChanged.connect(self.changed)
        self.interval_spin.valueChanged.connect(self.changed)

        self._toggle_options()

    def _toggle_options(self):
        """分组方式切换"""
        mode = self.group_combo.currentIndex()
        self.prefix_spin.setVisible(mode == 0)
        self.interval_spin.setVisible(mode == 1)


def build_panel() -> QWidget:
    """构建面板实例"""
    return WordMergePanel()


def collect_settings(panel: WordMergePanel) -> dict:
    """收集面板设置"""
    return {
        "group": panel.group_combo.currentIndex(),
        "prefix": panel.prefix_spin.value(),
        "interval": panel.interval_spin.value(),
    }


def prepare_preview(items, settings):
    """生成预览信息"""
    group = settings.get("group", 0)
    prefix = settings.get("prefix", 9)
    interval = settings.get("interval", 5)
    file_paths = [it.input_path for it in items]
    groups = {}
    for it in items:
        key = get_group_key(it.input_path, group, prefix, interval, file_paths)
        groups.setdefault(key, []).append(it.input_path)
    for it in items:
        key = get_group_key(it.input_path, group, prefix, interval, file_paths)
        display_key = "全部" if key == "__all__" else (os.path.basename(key) if group == 2 else key)
        desc = f"合并：组「{display_key}」共 {len(groups[key])} 个文档"
        it.preview_extra = {"A": desc}
        it.preview_extra["group_key"] = display_key


def _doc_to_docx_with_word(word, input_path, out_path):
    """使用已打开的 Word 实例将 .doc 转换为 .docx"""
    input_path = os.path.abspath(os.path.normpath(input_path))
    out_path = os.path.abspath(os.path.normpath(out_path))
    doc = None
    try:
        doc = word.Documents.Open(input_path, ReadOnly=True)
        doc.SaveAs(out_path, 16)  # wdFormatDocx
        doc.Close()
    finally:
        if doc is not None:
            try:
                doc.Close()
            except:
                pass


def _doc_to_docx_libreoffice(input_path, out_path):
    """使用 LibreOffice 将 .doc 转换为 .docx（降级方案）"""
    from shutil import which
    input_path = os.path.normpath(input_path)
    soffice = which("soffice") or which("libreoffice")
    if not soffice:
        raise RuntimeError("未检测到 LibreOffice")
    out_dir = os.path.dirname(out_path) or os.getcwd()
    os.makedirs(out_dir, exist_ok=True)
    subprocess.run(
        [soffice, "--headless", "--convert-to", "docx", "--outdir", out_dir, input_path],
        check=True, capture_output=True, text=True, encoding='utf-8', errors='ignore'
    )
    base = os.path.splitext(os.path.basename(input_path))[0]
    produced = os.path.join(out_dir, base + ".docx")
    if os.path.abspath(produced) != os.path.abspath(out_path):
        if os.path.exists(out_path):
            os.remove(out_path)
        os.replace(produced, out_path)


def _trim_extra_paragraphs(target_range, src_range):
    """删除目标页眉/页脚末尾多余的空段落，使其与源文档段落数一致"""
    try:
        target_count = target_range.Paragraphs.Count
        src_count = src_range.Paragraphs.Count
        if target_count > src_count:
            for _ in range(target_count - src_count):
                if target_range.Paragraphs.Count <= 1:
                    break
                last = target_range.Paragraphs(target_range.Paragraphs.Count)
                last.Range.Delete()
    except Exception:
        pass


def _merge_docx_files_windows(word, file_paths, out_path, log_callback=None):
    """
    使用已打开的 Word 实例合并文档，完美保留每个文档的：
    - 页面方向（横向/纵向）、页面尺寸、页边距
    - 页眉页脚内容（包括页码）
    - 图片和文字格式
    每个文档作为独立的节插入。
    """
    master = None
    try:
        master = word.Documents.Add()
        try:
            master.Content.Delete()
        except:
            pass
        total = len(file_paths)
        for i, fp in enumerate(file_paths):
            fp_abs = os.path.abspath(fp)
            if not os.path.exists(fp_abs):
                raise RuntimeError(f"文件不存在: {fp_abs}")
            if log_callback:
                log_callback(f"  插入第 {i+1}/{total} 个：{os.path.basename(fp)}")
            src = None
            try:
                src = word.Documents.Open(fp_abs, ReadOnly=True)
                src_ps = src.Sections(1).PageSetup
                page_settings = {
                    "orientation": src_ps.Orientation,
                    "page_width": src_ps.PageWidth,
                    "page_height": src_ps.PageHeight,
                    "top_margin": src_ps.TopMargin,
                    "bottom_margin": src_ps.BottomMargin,
                    "left_margin": src_ps.LeftMargin,
                    "right_margin": src_ps.RightMargin,
                    "header_distance": src_ps.HeaderDistance,
                    "footer_distance": src_ps.FooterDistance,
                }
                header_has_content = {}
                footer_has_content = {}
                for idx in (1, 2, 3):
                    try:
                        h = src.Sections(1).Headers(idx)
                        text = h.Range.Text.strip()
                        header_has_content[idx] = bool(text) or h.Range.InlineShapes.Count > 0 or h.Range.Tables.Count > 0
                    except Exception:
                        header_has_content[idx] = False
                    try:
                        f = src.Sections(1).Footers(idx)
                        text = f.Range.Text.strip()
                        footer_has_content[idx] = bool(text) or f.Range.InlineShapes.Count > 0 or f.Range.Tables.Count > 0
                    except Exception:
                        footer_has_content[idx] = False
                if i > 0:
                    rng = master.Content
                    rng.Collapse(0)
                    rng.InsertBreak(2)

                target_section_index = master.Sections.Count
                src.Content.Copy()
                rng = master.Content
                rng.Collapse(0)
                rng.Paste()
                new_section = master.Sections(target_section_index)
                new_ps = new_section.PageSetup
                new_ps.Orientation = page_settings["orientation"]
                new_ps.PageWidth = page_settings["page_width"]
                new_ps.PageHeight = page_settings["page_height"]
                new_ps.TopMargin = page_settings["top_margin"]
                new_ps.BottomMargin = page_settings["bottom_margin"]
                new_ps.LeftMargin = page_settings["left_margin"]
                new_ps.RightMargin = page_settings["right_margin"]
                new_ps.HeaderDistance = page_settings["header_distance"]
                new_ps.FooterDistance = page_settings["footer_distance"]
                for idx in (1, 2, 3):
                    try:
                        src_h = src.Sections(1).Headers(idx)
                        new_h = new_section.Headers(idx)
                        new_h.LinkToPrevious = False
                        new_h.Range.Delete()
                        if header_has_content[idx]:
                            new_h.Range.FormattedText = src_h.Range.FormattedText
                            _trim_extra_paragraphs(new_h.Range, src_h.Range)
                    except Exception:
                        pass
                    try:
                        src_f = src.Sections(1).Footers(idx)
                        new_f = new_section.Footers(idx)
                        new_f.LinkToPrevious = False
                        new_f.Range.Delete()
                        if footer_has_content[idx]:
                            new_f.Range.FormattedText = src_f.Range.FormattedText
                            _trim_extra_paragraphs(new_f.Range, src_f.Range)
                    except Exception:
                        pass
            except Exception as e:
                raise RuntimeError(
                    f"Word 处理第 {i+1} 个文件失败：{os.path.basename(fp)}\n"
                    f"错误信息：{repr(e)}"
                )
            finally:
                if src is not None:
                    try:
                        src.Close(False)
                    except:
                        pass
        master.SaveAs2(os.path.abspath(out_path), FileFormat=16)
    finally:
        if master is not None:
            try:
                master.Close(False)
            except:
                pass


def _merge_docx_files(word, file_paths, out_path, log_callback=None):
    """合并多个 docx 文件（使用外部 Word 实例）"""
    if not sys.platform.startswith("win"):
        raise RuntimeError("Word 合并仅支持 Windows + Microsoft Office")
    _merge_docx_files_windows(word, file_paths, out_path, log_callback)


def _create_temp_dir(src_dir, timestamp):
    """在源目录下创建一个唯一的临时文件夹"""
    base_name = f"_merge_temp_{timestamp}"
    temp_dir = os.path.join(src_dir, base_name)
    counter = 1
    while os.path.exists(temp_dir):
        temp_dir = os.path.join(src_dir, f"{base_name}_{counter}")
        counter += 1
    os.makedirs(temp_dir, exist_ok=True)
    return temp_dir


def run_batch(items, settings, get_output_dir, get_output_name_for_group,
              log_callback=None, progress_callback=None, stop_check=None):
    """批量合并 Word 文档（支持 .doc / .docx 混合）"""
    if not items:
        return []
    group = settings.get("group", 0)
    prefix = settings.get("prefix", 9)
    interval = settings.get("interval", 5)
    file_paths = [it.input_path for it in items]
    groups = {}
    for item in items:
        key = get_group_key(item.input_path, group, prefix, interval, file_paths)
        groups.setdefault(key, []).append(item)
    output_files = []
    processed = 0
    total_groups = len(groups)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    src_dir_temp_map = {}
    fallback_dirs = []
    temp_map = {}

    import pythoncom
    import comtypes.client
    need_uninit = False
    word = None
    anchor_doc = None
    try:
        try:
            pythoncom.CoGetInterfaceAndReleaseStream(pythoncom.IID_IDispatch, 0)
        except:
            pythoncom.CoInitialize()
            need_uninit = True
        word = comtypes.client.CreateObject("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        anchor_doc = word.Documents.Add()
        for it in items:
            src = it.input_path
            lower = src.lower()
            if lower.endswith(".docx"):
                temp_map[src] = src
            elif lower.endswith(".doc"):
                if log_callback:
                    log_callback(f"正在转换：{os.path.basename(src)}")
                src_dir = os.path.dirname(src)
                base = os.path.splitext(os.path.basename(src))[0]
                if src_dir not in src_dir_temp_map:
                    try:
                        temp_dir = _create_temp_dir(src_dir, timestamp)
                        src_dir_temp_map[src_dir] = temp_dir
                    except Exception as e:
                        if log_callback:
                            log_callback(f"⚠️ 源目录不可写，改用系统临时目录：{repr(e)}")
                        temp_dir = tempfile.mkdtemp(prefix="office_merge_")
                        fallback_dirs.append(temp_dir)
                        src_dir_temp_map[src_dir] = temp_dir
                temp_dir = src_dir_temp_map[src_dir]
                temp_out = os.path.join(temp_dir, f"{base}.docx")
                counter = 1
                while os.path.exists(temp_out):
                    temp_out = os.path.join(temp_dir, f"{base}_{counter}.docx")
                    counter += 1
                try:
                    _doc_to_docx_with_word(word, src, temp_out)
                except Exception as e:
                    if log_callback:
                        log_callback(f"⚠️ Word 转换 .doc 失败，尝试 LibreOffice：{repr(e)}")
                    _doc_to_docx_libreoffice(src, temp_out)
                if not os.path.exists(temp_out):
                    raise RuntimeError(f"转换后文件未生成: {temp_out}")
                temp_map[src] = temp_out
            else:
                raise RuntimeError(f"不支持的格式：{os.path.basename(src)}")
        for group_key, group_items in groups.items():
            if stop_check and stop_check():
                if log_callback:
                    log_callback("⛔ 用户终止任务")
                break
            if progress_callback:
                progress_callback(int(processed / total_groups * 100))
            out_dir = get_output_dir(group_items[0])
            if group_key == "__all__":
                base_name = get_output_name_for_group("全部")
            elif group == 2:
                base_name = get_output_name_for_group(os.path.basename(group_key))
            else:
                base_name = get_output_name_for_group(group_key)
            if not base_name.endswith(".docx"):
                base_name = f"{base_name}.docx"
            base, ext = os.path.splitext(base_name)
            out_path = get_unique_file_path(out_dir, base, ext)
            paths = [temp_map[it.input_path] for it in group_items]
            if log_callback:
                display_key = "全部" if group_key == "__all__" else (os.path.basename(group_key) if group == 2 else group_key)
                log_callback(f"正在合并组「{display_key}」（共 {len(paths)} 个文档）...")
            try:
                if len(paths) == 1:
                    shutil.copy2(paths[0], out_path)
                else:
                    _merge_docx_files(word, paths, out_path, log_callback)
            except Exception as e:
                if log_callback:
                    log_callback(f"❌ 组「{group_key}」合并失败：{repr(e)}")
                for it in group_items:
                    it.status = "错误"
                raise
            for it in group_items:
                it.status = "完成"
                it.output_name = os.path.basename(out_path)
                it.output_dir = out_dir
            output_files.append(out_path)
            if log_callback:
                log_callback(f"✅ 组「{group_key}」合并完成：{os.path.basename(out_path)}")
            processed += 1
    finally:
        for src_dir, temp_dir in src_dir_temp_map.items():
            if temp_dir in fallback_dirs:
                continue
            if os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir)
                except Exception as e:
                    if log_callback:
                        log_callback(f"⚠️ 临时文件夹未删除，请手动删除：{temp_dir}（{repr(e)}）")
        for d in fallback_dirs:
            if os.path.exists(d):
                shutil.rmtree(d, ignore_errors=True)
        if anchor_doc is not None:
            try:
                anchor_doc.Close(False)
            except:
                pass
        if word is not None:
            try:
                word.Quit()
            except:
                pass
        if need_uninit:
            pythoncom.CoUninitialize()
    if log_callback:
        log_callback("✅ 全部合并完成！")
    return output_files


def run_task(file_item, settings):
    """合并不支持单任务模式"""
    raise NotImplementedError("合并功能请使用 run_batch，不要使用 run_task")
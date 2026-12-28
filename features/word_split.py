# Copyright (C) 2026 张小鱼
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import sys
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QSizePolicy
)

from core.utils import sanitize_base_name


class WordSplitPanel(QWidget):
    changed = Signal()

    def __init__(self):
        """初始化设置面板"""
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        row_mode = QHBoxLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["按分节符", "按一级标题"])
        self.mode_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_mode.addWidget(QLabel("拆分方式:"))
        row_mode.addWidget(self.mode_combo, 1)
        layout.addLayout(row_mode)

        layout.addStretch()

        self.mode_combo.currentIndexChanged.connect(self.changed)


def build_panel() -> QWidget:
    """构建面板实例"""
    return WordSplitPanel()


def collect_settings(panel: WordSplitPanel) -> dict:
    """收集面板设置"""
    return {
        "mode": panel.mode_combo.currentIndex(),  # 0=分节符, 1=一级标题
    }


def prepare_preview(items, settings):
    """生成预览信息"""
    mode = settings.get("mode", 0)
    mode_names = ["按分节符", "按一级标题"]
    desc = f"拆分：{mode_names[mode]}"

    for it in items:
        it.preview_extra = {"A": desc}
        it.preview_extra["group_key"] = os.path.basename(it.input_path)


# ==================== 通用辅助函数 ====================

def _copy_headers_footers(src_section, new_doc):
    """把源节的页眉页脚复制到新文档（1=Primary, 2=FirstPage, 3=EvenPages）"""
    for idx in (1, 2, 3):
        # 页眉
        try:
            src_h = src_section.Headers(idx)
            has_content = (bool(src_h.Range.Text.strip())
                           or src_h.Range.InlineShapes.Count > 0
                           or src_h.Range.Tables.Count > 0)
            new_h = new_doc.Sections(1).Headers(idx)
            new_h.LinkToPrevious = False
            new_h.Range.Delete()
            if has_content:
                new_h.Range.FormattedText = src_h.Range.FormattedText
        except Exception:
            pass
        # 页脚
        try:
            src_f = src_section.Footers(idx)
            has_content = (bool(src_f.Range.Text.strip())
                           or src_f.Range.InlineShapes.Count > 0
                           or src_f.Range.Tables.Count > 0)
            new_f = new_doc.Sections(1).Footers(idx)
            new_f.LinkToPrevious = False
            new_f.Range.Delete()
            if has_content:
                new_f.Range.FormattedText = src_f.Range.FormattedText
        except Exception:
            pass


def _copy_page_setup(src_ps, new_doc):
    """复制页面设置"""
    try:
        new_ps = new_doc.PageSetup
        new_ps.Orientation = src_ps.Orientation
        new_ps.TopMargin = src_ps.TopMargin
        new_ps.BottomMargin = src_ps.BottomMargin
        new_ps.LeftMargin = src_ps.LeftMargin
        new_ps.RightMargin = src_ps.RightMargin
        new_ps.PageWidth = src_ps.PageWidth
        new_ps.PageHeight = src_ps.PageHeight
        new_ps.HeaderDistance = src_ps.HeaderDistance
        new_ps.FooterDistance = src_ps.FooterDistance
    except Exception:
        pass


# ==================== 拆分方式 ====================

def _split_by_sections(word, src_doc, base_name, out_dir, log_callback=None):
    """按分节符拆分（保留页面设置 + 页眉页脚）"""
    total = src_doc.Sections.Count
    files = []
    for i in range(1, total + 1):
        section = src_doc.Sections(i)
        rng = section.Range.Duplicate

        # 排除末尾分节符
        if i < total:
            rng.End = rng.End - 1

        if len(rng.Text.strip()) <= 1:
            if log_callback:
                log_callback(f"    第 {i} 节为空，跳过")
            continue

        out_name = f"{base_name}_第{i}节.docx"
        out_path = os.path.join(out_dir, out_name)

        new_doc = None
        try:
            new_doc = word.Documents.Add()
            rng.Copy()
            new_doc.Content.PasteAndFormat(16)  # wdFormatOriginalFormatting

            _copy_page_setup(section.PageSetup, new_doc)
            _copy_headers_footers(section, new_doc)

            new_doc.SaveAs2(os.path.abspath(out_path), FileFormat=16)
            files.append(out_path)
            if log_callback:
                log_callback(f"    第 {i}/{total} 节 → {out_name}")
        finally:
            if new_doc is not None:
                try:
                    new_doc.Close(False)
                except:
                    pass

    return files


def _split_by_heading1(word, src_doc, base_name, out_dir, log_callback=None):
    """按一级标题拆分"""
    headings = []
    for para in src_doc.Paragraphs:
        try:
            style_name = para.Style.NameLocal
        except Exception:
            continue
        if style_name in ("标题 1", "Heading 1", "标题1"):
            title = para.Range.Text.strip()
            start_pos = para.Range.Start
            headings.append((start_pos, title, para.Range.End))

    if not headings:
        raise ValueError("文档中未找到一级标题（样式：标题 1 / Heading 1）")

    files = []
    doc_end = src_doc.Content.End

    for i, (start, title, _heading_end) in enumerate(headings):
        if i + 1 < len(headings):
            end = headings[i + 1][0]
        else:
            end = doc_end

        if end <= start:
            continue

        clean_title = sanitize_base_name(title) if title else f"第{i+1}部分"
        if not clean_title:
            clean_title = f"第{i+1}部分"
        if len(clean_title) > 50:
            clean_title = clean_title[:50]

        out_name = f"{base_name}_{clean_title}.docx"
        out_path = os.path.join(out_dir, out_name)

        new_doc = None
        try:
            new_doc = word.Documents.Add()
            src_rng = src_doc.Range(start, end)
            src_rng.Copy()
            new_doc.Content.PasteAndFormat(16)

            # 用第一节的页面设置和页眉页脚（标题拆分一般跨节，取首节保持一致）
            first_section = src_doc.Sections(1)
            _copy_page_setup(first_section.PageSetup, new_doc)
            _copy_headers_footers(first_section, new_doc)

            new_doc.SaveAs2(os.path.abspath(out_path), FileFormat=16)
            files.append(out_path)
            if log_callback:
                log_callback(f"    {clean_title} → {out_name}")
        finally:
            if new_doc is not None:
                try:
                    new_doc.Close(False)
                except:
                    pass

    return files


def _split_docx(word, src_path, base_name, out_dir, settings, log_callback=None):
    """拆分主函数"""
    mode = settings.get("mode", 0)

    os.makedirs(out_dir, exist_ok=True)

    src_doc = None
    try:
        src_doc = word.Documents.Open(os.path.abspath(src_path), ReadOnly=True)

        if mode == 0:
            return _split_by_sections(word, src_doc, base_name, out_dir, log_callback)
        elif mode == 1:
            return _split_by_heading1(word, src_doc, base_name, out_dir, log_callback)
        else:
            raise ValueError(f"未知的拆分方式：{mode}")
    finally:
        if src_doc is not None:
            try:
                src_doc.Close(False)
            except:
                pass


# ==================== 批处理入口 ====================

def run_batch(items, settings, get_output_dir, get_output_name_for_group,
              log_callback=None, progress_callback=None, stop_check=None):
    """批量拆分 Word 文档"""
    if not items:
        return []

    output_files = []
    processed = 0
    total = len(items)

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
            if stop_check and stop_check():
                if log_callback:
                    log_callback("⛔ 用户终止任务")
                break

            if progress_callback:
                progress_callback(int(processed / total * 100))

            src = it.input_path
            if not src.lower().endswith(".docx"):
                if log_callback:
                    log_callback(f"⚠️ 跳过（仅支持 .docx）：{os.path.basename(src)}")
                it.status = "错误"
                processed += 1
                continue

            base_name = os.path.splitext(os.path.basename(src))[0]
            out_dir = get_output_dir(it)

            if log_callback:
                log_callback(f"正在拆分：{os.path.basename(src)}")

            try:
                files = _split_docx(word, src, base_name, out_dir, settings, log_callback)
                it.output_paths = files
                it.output_name = os.path.basename(files[0]) if files else ""
                it.output_dir = out_dir
                it.status = f"完成（生成 {len(files)} 个文件）"
                output_files.extend(files)
            except Exception as e:
                it.status = "错误"
                if log_callback:
                    log_callback(f"❌ {os.path.basename(src)} 拆分失败：{repr(e)}")
                raise

            processed += 1

    finally:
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
        log_callback("✅ 全部拆分完成！")

    return output_files


def run_task(file_item, settings):
    """拆分不支持单任务模式"""
    raise NotImplementedError("拆分功能请使用 run_batch，不要使用 run_task")
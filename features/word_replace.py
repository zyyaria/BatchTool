# Copyright (C) 2026 张小鱼
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, 
    QComboBox, QCheckBox, QSizePolicy
)

try:
    from docx import Document
except ImportError:
    Document = None


class WordReplacePanel(QWidget):
    changed = Signal()

    def __init__(self):
        """初始化设置面板"""
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        row_find = QHBoxLayout()
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("输入要查找的内容")
        self.find_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_find.addWidget(QLabel("查找文本:"))
        row_find.addWidget(self.find_edit, 1)
        layout.addLayout(row_find)

        row_replace = QHBoxLayout()
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("输入替换内容（留空则删除）")
        self.replace_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_replace.addWidget(QLabel("替换文本:"))
        row_replace.addWidget(self.replace_edit, 1)
        layout.addLayout(row_replace)

        row_scope = QHBoxLayout()
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["全部", "仅正文", "仅表格", "仅页眉页脚"])
        self.scope_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.case_check = QCheckBox("区分大小写")
        self.case_check.setChecked(False)
        self.case_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        row_scope.addWidget(QLabel("替换范围:"))
        row_scope.addWidget(self.scope_combo, 1)
        row_scope.addWidget(self.case_check)
        layout.addLayout(row_scope)

        layout.addStretch()

        self.find_edit.textChanged.connect(self.changed)
        self.replace_edit.textChanged.connect(self.changed)
        self.scope_combo.currentIndexChanged.connect(self.changed)
        self.case_check.stateChanged.connect(self.changed)


def build_panel() -> QWidget:
    """构建面板实例"""
    return WordReplacePanel()


def collect_settings(panel: WordReplacePanel) -> dict:
    """收集面板设置"""
    return {
        "find_text": panel.find_edit.text(),
        "replace_text": panel.replace_edit.text(),
        "scope": panel.scope_combo.currentIndex(),
        "case_sensitive": panel.case_check.isChecked(),
    }


def prepare_preview(items, settings):
    """生成预览信息"""
    find_text = settings.get("find_text", "")
    replace_text = settings.get("replace_text", "")
    scope = settings.get("scope", 0)
    case_sensitive = settings.get("case_sensitive", False)
    scope_names = ["全部", "仅正文", "仅表格", "仅页眉页脚"]
    if not find_text:
        desc = "⚠️ 请填写要查找的文本"
    else:
        find_display = find_text if len(find_text) <= 20 else find_text[:20] + "..."
        if replace_text:
            replace_display = replace_text if len(replace_text) <= 20 else replace_text[:20] + "..."
            desc = f"查找「{find_display}」替换为「{replace_display}」"
        else:
            desc = f"查找「{find_display}」并删除"
        desc += f"，范围：{scope_names[scope]}"
        if case_sensitive:
            desc += "，区分大小写"
    for it in items:
        it.preview_extra = {"A": desc}


def _replace_in_paragraph(paragraph, find_text, replace_text, case_sensitive):
    """在单个段落中替换文本，优先保留格式"""
    if not find_text:
        return 0
    count = 0
    if case_sensitive:
        for run in paragraph.runs:
            if find_text in run.text:
                run.text = run.text.replace(find_text, replace_text)
                count += 1
    else:
        find_lower = find_text.lower()
        for run in paragraph.runs:
            if find_lower in run.text.lower():
                text = run.text
                new_text = ""
                i = 0
                while i < len(text):
                    if text[i:i+len(find_text)].lower() == find_lower:
                        new_text += replace_text
                        i += len(find_text)
                    else:
                        new_text += text[i]
                        i += 1
                run.text = new_text
                count += 1
    if count > 0:
        return count
    full_text = "".join(run.text for run in paragraph.runs)
    if not full_text:
        return 0
    if case_sensitive:
        if find_text not in full_text:
            return 0
        new_text = full_text.replace(find_text, replace_text)
    else:
        find_lower = find_text.lower()
        if find_lower not in full_text.lower():
            return 0
        new_text = ""
        i = 0
        while i < len(full_text):
            if full_text[i:i+len(find_text)].lower() == find_lower:
                new_text += replace_text
                i += len(find_text)
            else:
                new_text += full_text[i]
                i += 1
    if paragraph.runs:
        paragraph.runs[0].text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""
        return 1
    return 0


def _replace_in_table(table, find_text, replace_text, case_sensitive):
    """替换表格中的文本（递归支持嵌套表格）"""
    count = 0
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                count += _replace_in_paragraph(paragraph, find_text, replace_text, case_sensitive)
            for nested_table in cell.tables:
                count += _replace_in_table(nested_table, find_text, replace_text, case_sensitive)
    return count


def run_task(file_item, settings):
    """执行 Word 替换文本任务"""
    if Document is None:
        raise RuntimeError("缺少 python-docx 库，请执行: pip install python-docx")
    find_text = settings.get("find_text", "")
    replace_text = settings.get("replace_text", "")
    scope = settings.get("scope", 0)
    case_sensitive = settings.get("case_sensitive", False)
    if not find_text:
        raise ValueError("请填写要查找的文本")
    src = file_item.input_path
    if not src.lower().endswith(".docx"):
        raise RuntimeError(f"仅支持 .docx 格式：{os.path.basename(src)}")
    out_dir = file_item.output_dir or os.path.dirname(src)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, file_item.output_name)
    doc = Document(src)
    total_count = 0
    if scope in (0, 1):
        for paragraph in doc.paragraphs:
            total_count += _replace_in_paragraph(paragraph, find_text, replace_text, case_sensitive)
    if scope in (0, 2):
        for table in doc.tables:
            total_count += _replace_in_table(table, find_text, replace_text, case_sensitive)
    if scope in (0, 3):
        for section in doc.sections:
            for header in (section.header, section.footer):
                for paragraph in header.paragraphs:
                    total_count += _replace_in_paragraph(paragraph, find_text, replace_text, case_sensitive)
                for table in header.tables:
                    total_count += _replace_in_table(table, find_text, replace_text, case_sensitive)
    doc.save(out_path)
    file_item.status = f"完成（替换 {total_count} 处）"
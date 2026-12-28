# Copyright (C) 2026 张小鱼
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import sys
from PySide6.QtGui import QIcon, QFont
from PySide6.QtWidgets import QApplication
from core.base import BaseMainWindow
from core.utils import resource_path
from core.version import OFFICE_VERSION
from core.help import get_office_help_text
from features import OFFICE_FEATURES


class OfficeMainWindow(BaseMainWindow):
    def __init__(self):
        """初始化主窗口"""
        super().__init__(
            app_title=f"Office 批量处理工具  v{OFFICE_VERSION}    ©张小鱼",
            feature_modules=OFFICE_FEATURES,
            icon_path="assets/logo_office.ico",
            help_text=get_office_help_text()
        )


if __name__ == "__main__":
    app = QApplication(sys.argv)
    icon_path = resource_path("assets/logo_office.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    app.setFont(QFont("Microsoft YaHei" if sys.platform.startswith("win") else "Arial", 10))
    window = OfficeMainWindow()
    window.show()
    sys.exit(app.exec())
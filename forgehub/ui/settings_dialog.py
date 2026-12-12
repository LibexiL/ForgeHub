from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout)

from .. import __version__
from ..config import Settings, apps_dir
from ..installer import open_folder

INTERVALS = [(15, "Every 15 minutes"), (30, "Every 30 minutes"), (60, "Every hour"), (180, "Every 3 hours"), (720, "Every 12 hours")]


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("ForgeHub settings")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)

        def section(text):
            lab = QLabel(text)
            lab.setObjectName("section")
            lay.addSpacing(8)
            lay.addWidget(lab)

        section("STARTUP")
        self.start_win = QCheckBox("Start ForgeHub when Windows starts")
        self.start_win.setChecked(settings.start_with_windows)
        self.start_min = QCheckBox("Start minimized to the tray")
        self.start_min.setChecked(settings.start_minimized)
        self.close_tray = QCheckBox("Keep running in the tray when the window is closed")
        self.close_tray.setChecked(settings.close_to_tray)
        for w in (self.start_win, self.start_min, self.close_tray):
            lay.addWidget(w)

        section("UPDATES")
        row = QHBoxLayout()
        row.addWidget(QLabel("Check for updates"))
        self.interval = QComboBox()
        for minutes, label in INTERVALS:
            self.interval.addItem(label, minutes)
        idx = next((i for i, (m, _) in enumerate(INTERVALS) if m == settings.check_interval_min), 1)
        self.interval.setCurrentIndex(idx)
        row.addStretch()
        row.addWidget(self.interval)
        lay.addLayout(row)
        self.notify = QCheckBox("Show a notification when an app has an update")
        self.notify.setChecked(settings.notify_updates)
        self.auto_hub = QCheckBox("Update ForgeHub itself automatically")
        self.auto_hub.setChecked(settings.auto_update_hub)
        self.pre = QCheckBox("Include pre-releases")
        self.pre.setChecked(settings.show_prereleases)
        for w in (self.notify, self.auto_hub, self.pre):
            lay.addWidget(w)

        section("GITHUB TOKEN (OPTIONAL)")
        hint = QLabel("GitHub allows 60 checks an hour without a token, which is plenty for normal use. "
                      "A read-only token raises the limit to 5,000.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.token = QLineEdit(settings.github_token)
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("github_pat_…")
        lay.addWidget(self.token)

        section("STORAGE")
        row = QHBoxLayout()
        where = QLabel(str(apps_dir()))
        where.setObjectName("muted")
        where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(where, 1)
        open_btn = QPushButton("Open")
        open_btn.clicked.connect(lambda: open_folder(str(apps_dir())))
        row.addWidget(open_btn)
        lay.addLayout(row)

        lay.addSpacing(12)
        bottom = QHBoxLayout()
        ver = QLabel(f"ForgeHub {__version__}")
        ver.setObjectName("faint")
        bottom.addWidget(ver)
        bottom.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        lay.addLayout(bottom)

    def apply(self) -> None:
        s = self.settings
        s.start_with_windows = self.start_win.isChecked()
        s.start_minimized = self.start_min.isChecked()
        s.close_to_tray = self.close_tray.isChecked()
        s.check_interval_min = int(self.interval.currentData())
        s.notify_updates = self.notify.isChecked()
        s.auto_update_hub = self.auto_hub.isChecked()
        s.show_prereleases = self.pre.isChecked()
        s.github_token = self.token.text().strip()
        s.save()

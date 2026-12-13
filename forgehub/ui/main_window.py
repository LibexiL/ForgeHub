from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from pathlib import Path

from .. import __version__
from ..detect import version_from_path
from ..hub import BUSY, UPDATE, Hub
from ..system import set_start_with_windows, is_frozen
from . import theme
from .settings_dialog import SettingsDialog
from .widgets import AppCard, DetailsPanel, fmt_bytes


class CardGrid(QWidget):
    """Cards laid out in as many columns as fit."""

    SPACING = 16

    def __init__(self):
        super().__init__()
        self.setObjectName("gridHost")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(28, 8, 28, 28)
        self.grid.setSpacing(self.SPACING)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.cards: list[AppCard] = []
        self.empty = QLabel()
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self._cols = 0

    def set_cards(self, cards: list[AppCard], empty_text: str = "") -> None:
        for c in self.cards:
            self.grid.removeWidget(c)
            c.hide()
        self.grid.removeWidget(self.empty)
        self.empty.hide()
        self.cards = cards
        self._cols = 0
        self.relayout(force=True)
        if not cards:
            self.empty.setText(empty_text)
            self.grid.addWidget(self.empty, 0, 0)
            self.empty.show()

    def relayout(self, force: bool = False) -> None:
        avail = self.width() - 56
        cols = max(1, (avail + self.SPACING) // (AppCard.W + self.SPACING))
        if cols == self._cols and not force:
            return
        self._cols = cols
        for c in self.cards:
            self.grid.removeWidget(c)
        for i, c in enumerate(self.cards):
            self.grid.addWidget(c, i // cols, i % cols)
            c.show()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()


class MainWindow(QMainWindow):
    def __init__(self, hub: Hub):
        super().__init__()
        self.hub = hub
        self.cards: dict[str, AppCard] = {}
        self.selected: str | None = None
        self.filter = "all"
        self._quitting = False
        self._told_about_tray = False

        self.setWindowTitle("ForgeHub")
        self.setWindowIcon(theme.hub_icon())
        self.resize(1180, 760)
        self.setMinimumSize(760, 520)

        root = QWidget()
        root.setObjectName("body")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        v.addLayout(body, 1)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        left.addWidget(self._build_banner())
        left.addWidget(self._build_tabs())
        self.grid = CardGrid()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.grid)
        left.addWidget(scroll, 1)
        left.addWidget(self._build_footer())
        lw = QWidget()
        lw.setLayout(left)
        body.addWidget(lw, 1)

        self.details = DetailsPanel(hub)
        self.details.uninstall_requested.connect(self.confirm_uninstall)
        self.details.locate_requested.connect(self.locate)
        body.addWidget(self.details)

        self.tray = self._build_tray()

        hub.apps_changed.connect(self.rebuild)
        hub.app_changed.connect(self.on_app_changed)
        hub.checking_changed.connect(self.on_checking)
        hub.hub_update.connect(self.on_hub_update)
        hub.notify.connect(self.show_notification)
        hub.error.connect(lambda title, text: QMessageBox.warning(self, title, text))
        hub.quit_requested.connect(self.quit)

        f5 = QAction(self)
        f5.setShortcut(QKeySequence("F5"))
        f5.triggered.connect(hub.check)
        self.addAction(f5)
        find = QAction(self)
        find.setShortcut(QKeySequence.Find)
        find.triggered.connect(self.search.setFocus)
        self.addAction(find)

        self.footer_timer = QTimer(self)
        self.footer_timer.timeout.connect(self.update_footer)
        self.footer_timer.start(30_000)
        self.rebuild()

    # -- building -----------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("header")
        h = QHBoxLayout(header)
        h.setContentsMargins(24, 14, 24, 14)
        h.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(theme.hub_logo(30, self.devicePixelRatioF() or 1.0))
        h.addWidget(logo)
        title = QLabel("ForgeHub")
        title.setObjectName("title")
        h.addWidget(title)
        h.addSpacing(18)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search apps")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(320)
        self.search.textChanged.connect(lambda _: self.apply_filter())
        h.addWidget(self.search, 1)
        h.addStretch()
        self.update_all_btn = QPushButton("Update all")
        self.update_all_btn.setObjectName("primary")
        self.update_all_btn.setCursor(Qt.PointingHandCursor)
        self.update_all_btn.clicked.connect(self.hub.update_all)
        h.addWidget(self.update_all_btn)
        self.check_btn = QPushButton("Check for updates")
        self.check_btn.setCursor(Qt.PointingHandCursor)
        self.check_btn.clicked.connect(self.hub.check)
        h.addWidget(self.check_btn)
        settings = QPushButton("Settings")
        settings.setCursor(Qt.PointingHandCursor)
        settings.clicked.connect(self.open_settings)
        h.addWidget(settings)
        return header

    def _build_banner(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(28, 16, 28, 0)
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        b = QHBoxLayout(self.banner)
        b.setContentsMargins(16, 10, 10, 10)
        self.banner_text = QLabel()
        self.banner_text.setStyleSheet("background: transparent;")
        b.addWidget(self.banner_text, 1)
        self.banner_btn = QPushButton("Update and restart")
        self.banner_btn.setObjectName("primary")
        self.banner_btn.setCursor(Qt.PointingHandCursor)
        self.banner_btn.clicked.connect(self.hub.update_hub)
        b.addWidget(self.banner_btn)
        lay.addWidget(self.banner)
        wrap.setVisible(False)
        self.banner_wrap = wrap
        return wrap

    def _build_tabs(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(28, 14, 28, 8)
        self.tab_group = QButtonGroup(self)
        self.tabs: dict[str, QPushButton] = {}
        for key in ("all", "installed", "updates"):
            b = QPushButton()
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.tab_group.addButton(b)
            self.tabs[key] = b
            h.addWidget(b)
        self.tabs["all"].setChecked(True)
        h.addStretch()
        return w

    def _build_footer(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(28, 8, 28, 10)
        self.footer = QLabel()
        self.footer.setObjectName("faint")
        self.footer.setStyleSheet("font-size: 12px;")
        h.addWidget(self.footer, 1)
        ver = QLabel(f"v{__version__}")
        ver.setObjectName("faint")
        ver.setStyleSheet("font-size: 12px;")
        h.addWidget(ver)
        return w

    def _build_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(theme.hub_icon(), self)
        tray.setToolTip("ForgeHub")
        menu = QMenu()
        menu.addAction("Open ForgeHub", self.bring_to_front)
        self.tray_updates = menu.addAction("Update all", self.hub.update_all)
        menu.addAction("Check for updates", self.hub.check)
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        tray.setContextMenu(menu)
        self._tray_menu = menu
        tray.activated.connect(lambda reason: self.bring_to_front() if reason in (
            QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        tray.messageClicked.connect(self.bring_to_front)
        tray.show()
        return tray

    # -- state --------------------------------------------------------------
    def rebuild(self) -> None:
        ids = [a.id for a in self.hub.apps]
        for app_id in list(self.cards):
            if app_id not in ids:
                self.cards.pop(app_id).deleteLater()
        for app_id in ids:
            if app_id not in self.cards:
                card = AppCard(self.hub, app_id)
                card.clicked.connect(self.select)
                self.cards[app_id] = card
            else:
                self.cards[app_id].refresh()
        if self.selected not in ids:
            self.selected = ids[0] if ids else None
        self.apply_filter()
        self.select(self.selected, rerender=True)
        self.update_counts()
        self.update_footer()

    def update_counts(self) -> None:
        installed = sum(1 for a in self.hub.apps if self.hub.installed(a.id))
        updates = len(self.hub.updates())
        self.tabs["all"].setText(f"All apps  {len(self.hub.apps)}")
        self.tabs["installed"].setText(f"Installed  {installed}")
        self.tabs["updates"].setText(f"Updates  {updates}" if updates else "Updates")
        self.update_all_btn.setVisible(updates > 1)
        self.update_all_btn.setText(f"Update all ({updates})")
        if self.tray:
            self.tray_updates.setVisible(updates > 0)
            self.tray_updates.setText(f"Update all ({updates})")
            self.tray.setToolTip(f"ForgeHub — {updates} update{'s' if updates != 1 else ''} available" if updates else "ForgeHub")

    def set_filter(self, key: str) -> None:
        self.filter = key
        self.tabs[key].setChecked(True)
        self.apply_filter()

    def apply_filter(self) -> None:
        q = self.search.text().strip().lower()
        shown = []
        for app in self.hub.apps:
            st = self.hub.status(app.id)
            if self.filter == "installed" and not self.hub.installed(app.id):
                continue
            if self.filter == "updates" and st != UPDATE and not (st == BUSY and self.hub.installed(app.id)):
                continue
            hay = f"{app.name} {app.tagline} {app.category} {app.description}".lower()
            if q and q not in hay:
                continue
            shown.append(self.cards[app.id])
        empty = {"installed": "Nothing installed yet. Pick an app from All apps to get started.",
                 "updates": "Everything is up to date."}.get(self.filter, "No apps match your search.")
        if not self.hub.apps:
            empty = "Loading the app list…"
        self.grid.set_cards(shown, empty if not q else "No apps match your search.")

    def select(self, app_id: str | None, rerender: bool = False) -> None:
        changed = app_id != self.details.app_id
        self.selected = app_id
        for k, c in self.cards.items():
            c.set_selected(k == app_id)
        if changed or rerender:
            self.details.show_app(app_id)

    def on_app_changed(self, app_id: str) -> None:
        if app_id == "__hub__":
            job = self.hub.jobs.get("__hub__")
            self.banner_btn.setEnabled(job is None)
            if job:
                self.banner_btn.setText(f"{job.stage} {fmt_bytes(job.done)}" if job.total else f"{job.stage}…")
            else:
                self.banner_btn.setText("Update and restart")
            return
        card = self.cards.get(app_id)
        if card:
            card.refresh()
        if app_id == self.selected:
            self.details.refresh()
        self.update_counts()

    def on_checking(self, checking: bool) -> None:
        self.check_btn.setEnabled(not checking)
        self.check_btn.setText("Checking…" if checking else "Check for updates")
        self.update_footer()

    def update_footer(self) -> None:
        h = self.hub
        if h.checking:
            text = "Checking GitHub for updates…"
        elif h.last_checked:
            t = time.localtime(h.last_checked)
            text = f"Last checked {time.strftime('%I:%M %p', t).lstrip('0')}"
        else:
            text = "Not checked yet"
        if h.manifest_source and h.manifest_source != "online" and h.last_checked:
            text += "  ·  Using the saved app list (offline)"
        if h.last_error:
            text += f"  ·  {h.last_error}"
        self.footer.setText(text)

    def on_hub_update(self, rel) -> None:
        self.banner_wrap.setVisible(rel is not None)
        if rel is not None:
            self.banner_text.setText(f"<b>ForgeHub {rel.tag}</b> is available. You're on v{__version__}.")
            self.banner_btn.setVisible(is_frozen())

    # -- actions ------------------------------------------------------------
    def locate(self, app_id: str) -> None:
        """Adopt a copy of an app the user already has (for portable builds Windows doesn't list)."""
        app = self.hub.app(app_id)
        if not app:
            return
        exe, _ = QFileDialog.getOpenFileName(self, f"Where is {app.name}?", str(Path.home()), "Programs (*.exe)")
        if not exe:
            return
        tags = [r.tag for r in self.hub.releases.get(app_id, [])]
        guess = version_from_path(Path(exe))
        options = list(tags)
        if guess and guess not in options:
            options.insert(0, guess)
        options.append("I'm not sure")
        start = options.index(guess) if guess in options else len(options) - 1
        tag, ok = QInputDialog.getItem(self, app.name, f"Which version of {app.name} is this?", options, start, False)
        if not ok:
            return
        self.hub.adopt(app_id, exe, "unknown" if tag == "I'm not sure" else tag)

    def confirm_uninstall(self, app_id: str) -> None:
        app = self.hub.app(app_id)
        inst = self.hub.installed(app_id)
        if not app or not inst:
            return
        if inst.kind == "external":
            self.hub.uninstall(app_id)  # just forgets it; nothing is deleted
            return
        box = QMessageBox(self)
        box.setWindowTitle("Uninstall")
        box.setText(f"Uninstall {app.name}?")
        if inst.kind == "system":
            box.setInformativeText(f"This runs {app.name}'s own uninstaller.")
        else:
            box.setInformativeText("Its program files are removed. Settings it keeps elsewhere on your PC stay.")
        yes = box.addButton("Uninstall", QMessageBox.DestructiveRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.hub.uninstall(app_id)

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.hub.settings, self)
        old_pre = self.hub.settings.show_prereleases
        old_token = self.hub.settings.github_token
        if dlg.exec():
            dlg.apply()
            s = self.hub.settings
            if is_frozen():
                try:
                    set_start_with_windows(s.start_with_windows)
                except OSError as e:
                    QMessageBox.warning(self, "ForgeHub", f"Couldn't change the startup setting: {e}")
            self.hub.apply_interval()
            if s.github_token != old_token:
                self.hub.set_token(s.github_token)
            if s.show_prereleases != old_pre or s.github_token != old_token:
                self.hub.check()

    def show_notification(self, title: str, text: str) -> None:
        if self.tray and self.tray.supportsMessages():
            self.tray.showMessage(title, text or title, theme.hub_icon(), 6000)

    def bring_to_front(self) -> None:
        self.show()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e: QCloseEvent) -> None:
        if not self._quitting and self.tray and self.hub.settings.close_to_tray:
            e.ignore()
            self.hide()
            if not self._told_about_tray:
                self._told_about_tray = True
                self.show_notification("ForgeHub is still running", "It keeps checking for updates from the tray.")
            return
        if not self._quitting and self.hub.jobs:
            if QMessageBox.question(self, "ForgeHub", "An install is still running. Quit anyway?") != QMessageBox.Yes:
                e.ignore()
                return
        self._quitting = True
        e.accept()
        QApplication.quit()

    def quit(self) -> None:
        self._quitting = True
        if self.tray:
            self.tray.hide()
        QApplication.quit()

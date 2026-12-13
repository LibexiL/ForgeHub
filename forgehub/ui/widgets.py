"""App cards and the details panel."""

from __future__ import annotations

import re
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QTextCharFormat, QTextCursor
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from ..hub import BUSY, INSTALLED, NOT_INSTALLED, UNAVAILABLE, UPDATE, Hub
from . import theme


def fmt_date(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return f"{d:%b} {d.day}, {d.year}"


def fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def chip(text: str, fg: str, bg: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("chip")
    lab.setStyleSheet(f"color: {fg}; background: {bg};")
    return lab


def primary_action(hub: Hub, app_id: str) -> tuple[str, str]:
    """(button text, object name) for an app's main button."""
    st = hub.status(app_id)
    if st == UPDATE:
        return "Update", "primary"
    if st == INSTALLED:
        return "Play", "play"
    if st == NOT_INSTALLED:
        return "Install", "primary"
    if st == BUSY:
        return ("Cancel", "") if can_cancel(hub, app_id) else ("Working…", "")
    return "Unavailable", ""


def can_cancel(hub: Hub, app_id: str) -> bool:
    job = hub.jobs.get(app_id)
    return bool(job) and job.stage in ("Starting", "Downloading")


def run_primary(hub: Hub, app_id: str) -> None:
    st = hub.status(app_id)
    if st in (UPDATE, NOT_INSTALLED):
        hub.install(app_id)
    elif st == INSTALLED:
        hub.launch(app_id)
    elif st == BUSY:
        hub.cancel(app_id)


def set_button(btn: QPushButton, text: str, name: str) -> None:
    btn.setText(text)
    if btn.objectName() != name:
        btn.setObjectName(name)
        btn.style().unpolish(btn)
        btn.style().polish(btn)


def progress_text(job) -> str:
    if job.total:
        return f"{job.stage} {fmt_bytes(job.done)} of {fmt_bytes(job.total)}"
    return f"{job.stage}…"


class AppCard(QFrame):
    clicked = Signal(str)
    W, H = 288, 178

    def __init__(self, hub: Hub, app_id: str):
        super().__init__()
        self.hub, self.app_id = hub, app_id
        self.setObjectName("card")
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(48, 48)
        top.addWidget(self.icon, 0, Qt.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(1)
        self.name = QLabel()
        self.name.setStyleSheet("font-size: 15px; font-weight: 700; background: transparent;")
        self.cat = QLabel()
        self.cat.setObjectName("faint")
        self.cat.setStyleSheet("font-size: 11px; background: transparent;")
        names.addWidget(self.name)
        names.addWidget(self.cat)
        names.addStretch()
        top.addLayout(names, 1)
        self.badge = QLabel()
        top.addWidget(self.badge, 0, Qt.AlignTop)
        lay.addLayout(top)

        self.tagline = QLabel()
        self.tagline.setObjectName("muted")
        self.tagline.setWordWrap(True)
        self.tagline.setStyleSheet("background: transparent;")
        self.tagline.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.tagline.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        lay.addWidget(self.tagline, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setStyleSheet("font-size: 12px; background: transparent;")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        info.addWidget(self.status)
        info.addWidget(self.bar)
        bottom.addLayout(info, 1)
        self.button = QPushButton()
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setMinimumWidth(92)
        self.button.clicked.connect(lambda: run_primary(self.hub, self.app_id))
        bottom.addWidget(self.button, 0, Qt.AlignBottom)
        lay.addLayout(bottom)
        self.refresh()

    def set_selected(self, sel: bool) -> None:
        if self.property("selected") != sel:
            self.setProperty("selected", sel)
            self.style().unpolish(self)
            self.style().polish(self)

    def refresh(self) -> None:
        app = self.hub.app(self.app_id)
        if not app:
            return
        self.name.setText(app.name)
        self.cat.setText(app.category.upper() if app.category else app.repo)
        self.tagline.setText(app.tagline or app.description)
        self.icon.setPixmap(theme.app_icon(app.name, app.accent, 48, self.hub.icons.get(app.id)))

        st = self.hub.status(app.id)
        inst, latest = self.hub.installed(app.id), self.hub.latest(app.id)
        text, name = primary_action(self.hub, app.id)
        set_button(self.button, text, name)
        self.button.setEnabled(st != UNAVAILABLE and (st != BUSY or can_cancel(self.hub, app.id)))
        self.bar.setVisible(st == BUSY)
        self.badge.clear()
        self.badge.setStyleSheet("")

        if st == BUSY:
            job = self.hub.jobs[app.id]
            pct = f" {int(job.done * 100 / job.total)}%" if job.total else "…"
            self.status.setText(f"{job.stage}{pct}")
            if job.total:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(job.done * 1000 / max(1, job.total)))
            else:
                self.bar.setRange(0, 0)
        elif st == UPDATE:
            self.status.setText(f"{inst.tag}  →  {latest.tag}")
            self._badge("UPDATE", theme.ACCENT, "#3a2010")
        elif st == INSTALLED:
            self.status.setText(f"{inst.tag} installed")
        elif st == NOT_INSTALLED:
            self.status.setText(f"{latest.tag} available")
        else:
            err = self.hub.errors.get(app.id, "")
            self.status.setText("Couldn't reach GitHub" if err and "Not found" not in err else "No releases yet")
            self.status.setToolTip(err)

    def _badge(self, text, fg, bg):
        self.badge.setText(text)
        self.badge.setObjectName("chip")
        self.badge.setStyleSheet(f"QLabel {{ color: {fg}; background: {bg}; border-radius: 9px; padding: 2px 8px; font-size: 10px; font-weight: 800; }}")

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.app_id)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.hub.status(self.app_id) == INSTALLED:
            self.hub.launch(self.app_id)


class DetailsPanel(QFrame):
    uninstall_requested = Signal(str)
    locate_requested = Signal(str)

    def __init__(self, hub: Hub):
        super().__init__()
        self.hub = hub
        self.app_id: str | None = None
        self.setObjectName("details")
        self.setMinimumWidth(380)
        self.setMaximumWidth(460)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(26, 26, 26, 26)
        lay.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(16)
        self.icon = QLabel()
        self.icon.setFixedSize(72, 72)
        head.addWidget(self.icon, 0, Qt.AlignTop)
        hv = QVBoxLayout()
        hv.setSpacing(3)
        self.name = QLabel()
        self.name.setStyleSheet("font-size: 22px; font-weight: 800;")
        self.repo = QLabel()
        self.repo.setObjectName("muted")
        self.repo.setTextFormat(Qt.RichText)
        self.repo.setOpenExternalLinks(True)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        hv.addWidget(self.name)
        hv.addWidget(self.repo)
        hv.addLayout(self.chips)
        head.addLayout(hv, 1)
        lay.addLayout(head)

        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.desc.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px; line-height: 140%;")
        lay.addWidget(self.desc)

        self.versions = QLabel()
        self.versions.setObjectName("muted")
        self.versions.setWordWrap(True)
        lay.addWidget(self.versions)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.primary = QPushButton()
        self.primary.setMinimumHeight(38)
        self.primary.setCursor(Qt.PointingHandCursor)
        self.primary.clicked.connect(lambda: self.app_id and run_primary(self.hub, self.app_id))
        buttons.addWidget(self.primary, 1)
        self.more = QPushButton("•••")
        self.more.setFixedSize(46, 38)
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.clicked.connect(self._show_menu)
        buttons.addWidget(self.more)
        lay.addLayout(buttons)

        self.progress_box = QWidget()
        pb = QVBoxLayout(self.progress_box)
        pb.setContentsMargins(0, 0, 0, 0)
        pb.setSpacing(6)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        pb.addWidget(self.progress_label)
        pb.addWidget(self.bar)
        lay.addWidget(self.progress_box)

        self.error_box = QFrame()
        self.error_box.setObjectName("errorBox")
        eb = QVBoxLayout(self.error_box)
        eb.setContentsMargins(12, 10, 12, 10)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.BAD}; background: transparent;")
        eb.addWidget(self.error)
        lay.addWidget(self.error_box)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {theme.BORDER};")
        lay.addSpacing(4)
        lay.addWidget(line)
        lay.addSpacing(2)

        self.whats_new = QLabel("WHAT'S NEW")
        self.whats_new.setObjectName("section")
        lay.addWidget(self.whats_new)
        self.changelog = QTextBrowser()
        self.changelog.setOpenExternalLinks(True)
        self.changelog.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.changelog.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.changelog.document().setDocumentMargin(0)
        self.changelog.document().setDefaultStyleSheet(
            f"a {{ color: {theme.ACCENT}; }} code {{ background: {theme.CARD}; }}"
        )
        self.changelog.setStyleSheet("color: #c9ced8; font-size: 13px;")
        self.changelog.document().documentLayout().documentSizeChanged.connect(self._fit_changelog)
        lay.addWidget(self.changelog)
        lay.addStretch()

    def _fit_changelog(self, size):
        self.changelog.setFixedHeight(int(size.height()) + 8)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_changelog(self.changelog.document().size())

    def show_app(self, app_id: str | None) -> None:
        self.app_id = app_id
        self.refresh()
        self._render_changelog()

    def refresh(self) -> None:
        app = self.hub.app(self.app_id) if self.app_id else None
        self.setVisible(app is not None)
        if not app:
            return
        self.icon.setPixmap(theme.app_icon(app.name, app.accent, 72, self.hub.icons.get(app.id)))
        self.name.setText(app.name)
        url = f"https://github.com/{app.repo}"
        self.repo.setText(f'<a href="{url}" style="color:{theme.MUTED}; text-decoration:none;">{app.repo} ↗</a>')
        self.desc.setText(app.description or app.tagline)
        self.desc.setVisible(bool(app.description or app.tagline))

        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        st = self.hub.status(app.id)
        inst, latest = self.hub.installed(app.id), self.hub.latest(app.id)
        if app.category:
            self.chips.addWidget(chip(app.category, theme.MUTED, theme.CARD))
        if st == UPDATE:
            self.chips.addWidget(chip("Update available", theme.ACCENT, "#3a2010"))
        elif inst:
            self.chips.addWidget(chip("Installed", theme.GOOD, "#0f2d20"))
        self.chips.addStretch()

        parts = []
        if inst:
            parts.append(f"Installed <b style='color:{theme.TEXT}'>{inst.tag}</b>")
            self.versions.setToolTip(inst.path)
        if latest:
            parts.append(f"Latest <b style='color:{theme.TEXT}'>{latest.tag}</b> · {fmt_date(latest.published_at)}")
        self.versions.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts) if parts else "")
        self.versions.setVisible(bool(parts))

        text, name = primary_action(self.hub, app.id)
        if st == UPDATE:
            text = f"Update to {latest.tag}"
        elif st == NOT_INSTALLED:
            text = f"Install {latest.tag}"
        set_button(self.primary, text, name)
        self.primary.setEnabled(st != UNAVAILABLE and (st != BUSY or can_cancel(self.hub, app.id)))
        self.more.setEnabled(st != BUSY)

        busy = st == BUSY
        self.progress_box.setVisible(busy)
        if busy:
            job = self.hub.jobs[app.id]
            self.progress_label.setText(progress_text(job))
            if job.total:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(job.done * 1000 / max(1, job.total)))
            else:
                self.bar.setRange(0, 0)

        err = self.hub.errors.get(app.id, "")
        if st == UNAVAILABLE and not err:
            err = f"{app.repo} has no published releases yet."
        self.error.setText(err)
        self.error_box.setVisible(bool(err))

    def _render_changelog(self) -> None:
        rels = (self.hub.releases.get(self.app_id) or [])[:6] if self.app_id else []
        self.whats_new.setVisible(bool(rels))
        self.changelog.setVisible(bool(rels))
        inst = self.hub.installed(self.app_id) if self.app_id else None
        chunks = []
        for r in rels:
            title = r.tag if not r.name or r.name == r.tag else f"{r.tag} — {r.name}"
            tags = []
            if inst and inst.tag == r.tag:
                tags.append("installed")
            if r.prerelease:
                tags.append("pre-release")
            meta = fmt_date(r.published_at) + (" · " + " · ".join(tags) if tags else "")
            body = r.body.strip() or "_No release notes._"
            body = re.sub(r"^#{1,2} ", "### ", body, flags=re.M)  # keep notes' headings below the release title
            chunks.append(f"## {title}\n\n*{meta}*\n\n{body}\n")
        self.changelog.setMarkdown("\n\n".join(chunks))
        self._style_changelog()

    def _style_changelog(self) -> None:
        doc = self.changelog.document()
        doc.setIndentWidth(18)
        cur = QTextCursor(doc)
        block = doc.begin()
        first = True
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                bf = block.blockFormat()
                bf.setTopMargin(0 if (level <= 2 and first) else (22 if level <= 2 else 10))
                bf.setBottomMargin(2)
                cur.setPosition(block.position())
                cur.setPosition(block.position() + block.length() - 1, QTextCursor.KeepAnchor)
                cur.setBlockFormat(bf)
                cf = QTextCharFormat()
                cf.setFontPointSize(13 if level <= 2 else 10.5)
                cf.setFontWeight(QFont.Bold)
                cf.setForeground(QColor(theme.TEXT if level <= 2 else "#e3e6ec"))
                cur.mergeCharFormat(cf)
                if level <= 2:
                    first = False
            block = block.next()

    def _show_menu(self):
        if not self.app_id:
            return
        app, inst = self.hub.app(self.app_id), self.hub.installed(self.app_id)
        m = QMenu(self)
        if inst:
            from ..installer import open_folder
            m.addAction("Open install folder", lambda: open_folder(inst.path))
            if self.hub.status(self.app_id) == UPDATE:
                m.addAction("Play current version", lambda: self.hub.launch(self.app_id))
            if self.hub.latest(self.app_id):
                m.addAction("Reinstall", lambda: self.hub.install(self.app_id))
        else:
            m.addAction("Already have it? Locate it…", lambda: self.locate_requested.emit(self.app_id))
        m.addAction("View on GitHub", lambda: QDesktopServices.openUrl(QUrl(f"https://github.com/{app.repo}")))
        rel = self.hub.latest(self.app_id)
        if rel and rel.html_url:
            m.addAction("Release page", lambda: QDesktopServices.openUrl(QUrl(rel.html_url)))
        if inst:
            m.addSeparator()
            label = "Remove from ForgeHub" if inst.kind == "external" else "Uninstall…"
            m.addAction(label, lambda: self.uninstall_requested.emit(self.app_id))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

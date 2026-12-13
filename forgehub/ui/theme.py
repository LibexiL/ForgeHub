"""Colors, stylesheet and painted icons."""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

BG = "#111215"
SURFACE = "#17191d"
CARD = "#1d2025"
CARD_HOVER = "#23272e"
BORDER = "#2a2e36"
TEXT = "#eceef2"
MUTED = "#8f96a3"
FAINT = "#5d6470"
ACCENT = "#ff7a29"
ACCENT_HOVER = "#ff9150"
GOOD = "#3ecf8e"
WARN = "#ffb84d"
BAD = "#ff6b6b"

STYLESHEET = f"""
* {{ color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#body, QWidget#gridHost, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; border: none; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}

QFrame#header {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}
QLabel#title {{ font-size: 18px; font-weight: 700; letter-spacing: 0.3px; }}
QLabel#muted, QLabel.muted {{ color: {MUTED}; }}
QLabel#faint {{ color: {FAINT}; }}
QLabel#section {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}

QLineEdit {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 7px 10px; selection-background-color: {ACCENT};
}}
QLineEdit:focus {{ border-color: {ACCENT}; }}

QPushButton {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 7px 14px; font-weight: 600;
}}
QPushButton:hover {{ background: {CARD_HOVER}; border-color: #3a404b; }}
QPushButton:pressed {{ background: {SURFACE}; }}
QPushButton:disabled {{ color: {FAINT}; border-color: {BORDER}; background: {SURFACE}; }}
QPushButton#primary {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: #1a0e05; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: #6b3a1c; border-color: #6b3a1c; color: #c9a58e; }}
QPushButton#play {{ background: {GOOD}; border: 1px solid {GOOD}; color: #04170e; }}
QPushButton#play:hover {{ background: #5fe0a5; border-color: #5fe0a5; }}
QPushButton#danger {{ color: {BAD}; }}
QPushButton#danger:hover {{ border-color: {BAD}; }}
QPushButton#link {{ background: transparent; border: none; color: {MUTED}; padding: 4px 6px; }}
QPushButton#link:hover {{ color: {TEXT}; }}

QPushButton#tab {{
    background: transparent; border: none; border-radius: 0; color: {MUTED};
    padding: 8px 2px; margin-right: 18px; border-bottom: 2px solid transparent;
}}
QPushButton#tab:hover {{ color: {TEXT}; }}
QPushButton#tab:checked {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}

QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#card:hover {{ background: {CARD_HOVER}; border-color: #363b45; }}
QFrame#card[selected="true"] {{ border: 1px solid {ACCENT}; }}

QFrame#details {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
QFrame#details QScrollArea, QFrame#details QScrollArea > QWidget > QWidget {{ background: {SURFACE}; }}
QFrame#banner {{ background: #2a1a0f; border: 1px solid #5c3417; border-radius: 10px; }}
QFrame#errorBox {{ background: #2a1416; border: 1px solid #5a2a2e; border-radius: 8px; }}

QLabel#chip {{ border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 700; }}

QProgressBar {{ background: {BG}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QTextBrowser {{ background: transparent; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2e333c; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #3b414c; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #454b57; background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QComboBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; }}
QMenu {{ background: {CARD}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {CARD_HOVER}; }}
QMessageBox {{ background: {SURFACE}; }}
"""


_CHECK_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" '
              'fill="none" stroke="#1a0e05" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
_ARROW_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M3 4.5l3 3 3-3" '
              'fill="none" stroke="#8f96a3" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def stylesheet() -> str:
    """The stylesheet plus rules that need small image files (check mark, combo arrow)."""
    from ..config import cache_dir
    folder = cache_dir() / "ui"
    folder.mkdir(parents=True, exist_ok=True)
    check, arrow = folder / "check.svg", folder / "arrow.svg"
    for path, svg in ((check, _CHECK_SVG), (arrow, _ARROW_SVG)):
        if not path.exists() or path.read_text() != svg:
            path.write_text(svg)
    c, a = check.as_posix(), arrow.as_posix()
    return STYLESHEET + f"""
QCheckBox::indicator:checked {{ image: url("{c}"); }}
QComboBox {{ padding-right: 28px; }}
QComboBox::drop-down {{ border: none; width: 26px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url("{a}"); width: 12px; height: 12px; }}
"""


def initials(name: str) -> str:
    words = re.findall(r"[A-Z][a-z0-9]*|[a-z0-9]+", name) or [name]
    return "".join(w[0] for w in words[:2]).upper()


def app_icon(name: str, accent: str, size: int, image_path: str | None = None, dpr: float = 2.0) -> QPixmap:
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    rect = QRectF(0, 0, size, size)
    radius = size * 0.24
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)

    img = QPixmap(image_path) if image_path else QPixmap()
    if not img.isNull():
        # Draw the app's own icon as-is (round icons stay round), centered.
        scaled = img.scaled(int(size * dpr), int(size * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        w, h = scaled.width() / dpr, scaled.height() / dpr
        p.drawPixmap(QPointF((size - w) / 2, (size - h) / 2), scaled)
    else:
        c = QColor(accent)
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0, c.lighter(125))
        g.setColorAt(1, c.darker(150))
        p.fillPath(path, g)
        # soft top sheen
        sheen = QLinearGradient(0, 0, 0, size)
        sheen.setColorAt(0, QColor(255, 255, 255, 40))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
        p.fillPath(path, sheen)
        f = QFont()
        f.setPixelSize(int(size * 0.38))
        f.setWeight(QFont.Black)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 235))
        p.drawText(rect, Qt.AlignCenter, initials(name))
    p.end()
    return px


def hub_logo(size: int, dpr: float = 1.0) -> QPixmap:
    """ForgeHub mark: an ember tile with a hexagonal hub and spokes."""
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(s * 0.02, s * 0.02, s * 0.96, s * 0.96), s * 0.24, s * 0.24)
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#ffb057"))
    g.setColorAt(0.55, QColor("#ff7a29"))
    g.setColorAt(1, QColor("#c2410c"))
    p.fillPath(tile, g)

    c = QPointF(s / 2, s / 2)
    r = s * 0.30
    pts = [QPointF(c.x() + r * math.cos(math.radians(90 + 60 * i)), c.y() - r * math.sin(math.radians(90 + 60 * i))) for i in range(6)]
    pen = QPen(QColor("#1b0f07"), max(1.5, s * 0.075), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    hexagon = QPainterPath(pts[0])
    for q in pts[1:]:
        hexagon.lineTo(q)
    hexagon.closeSubpath()
    p.drawPath(hexagon)
    for i in (0, 2, 4):
        p.drawLine(c, pts[i])
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#1b0f07"))
    p.drawEllipse(c, s * 0.10, s * 0.10)
    p.setBrush(QColor("#fff1e0"))
    p.drawEllipse(c, s * 0.045, s * 0.045)
    p.end()
    return px


def hub_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(hub_logo(size))
    return icon

"""Small native Qt controls, drawn at the display's pixel density."""

import math
import time
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .paths import ART

NAVY = "#172c4f"
BLUE = "#244fc9"
GRAY = "#4e6483"
RED = "#ae2b46"
GREEN = "#077766"
WHITE = "#ffffff"

ICONS = {
    "mic": '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2m-7 9v3"/>',
    "stop": '<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor" stroke="none"/>',
    "pause": '<path d="M8 5v14m8-14v14" stroke-width="3.8"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "pin": '<path d="M14 3 21 10l-4 1-4 4-1 5-8-8 5-1 4-4Zm-6 13-5 5"/>',
    "edit": '<path d="M16 4a2.8 2.8 0 0 1 4 4L8 20l-5 1 1-5Z M14 6l4 4"/>',
    "ok": '<path d="m4 12 5 5L20 6"/>',
    "expand": '<path d="M4 10V4h6m10 10v6h-6M4 4l7 7m9 9-7-7"/>',
    "mini": '<rect x="2" y="4" width="20" height="16" rx="4"/><rect x="12" y="11" width="7" height="6" rx="1.4" fill="currentColor" stroke="none"/>',
    "close": '<path d="M6 6l12 12m0-12L6 18"/>',
    "prefs": '<path d="M3 6h5m4 0h9M3 17h9m4 0h5"/><circle cx="10" cy="6" r="2.5"/><circle cx="14" cy="17" r="2.5"/>',
    "display": '<rect x="2" y="4" width="20" height="14" rx="3"/><path d="M8 21h8m-4 0v-3"/>',
    "run": '<path d="M12 20V4m-7 7 7-7 7 7"/>',
    "number": '<path d="M10 3 6 21M18 3l-4 18M4 9h17M3 15h17"/>',
    "sound": '<path d="M3 9h4l5-5v16l-5-5H3ZM16 8q4 4 0 8m3-11q7 7 0 14"/>',
    "muted": '<path d="M3 9h4l5-5v16l-5-5H3Zm13 1 5 5m0-5-5 5"/>',
    "follow": '<circle cx="12" cy="12" r="7.7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4"/>',
    "draft": '<path d="M11 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-5M18 3a2.3 2.3 0 0 1 3 3l-9 9-4 1 1-4Z"/>',
    "eye": '<path d="M2 12c5-10 15-10 20 0-5 10-15 10-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    "keyboard": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15.5h8"/>',
    "play": '<path d="m7 4 13 8-13 8Z" fill="currentColor"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.2"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9 9a3.1 3.1 0 1 1 4.5 3L12 13.5m0 3v.1"/>',
}


@lru_cache(maxsize=100)
def icon(key, color=GRAY, size=18):
    path = ICONS[key].replace("currentColor", color)
    svg = (
        f'<svg viewBox="0 0 24 24" width="24" height="24" xmlns="http://www.w3.org/2000/svg" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        + path
        + "</svg>"
    )
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


STYLE = """
QWidget { color: #162b4d; font-family: "Segoe UI"; font-size: 14px; }
QLabel { background: transparent; border: 0; }
QFrame#card {background: white; border: 1px solid #dbe3f1; border-radius: 15px;}
QFrame#base {background:#fafcff; border: 1px solid #c1cfe4; border-radius: 21px;}
QFrame#entry {background:white; border: 1px solid #c4d1e7; border-radius: 14px;}
QLineEdit {background: transparent; border:0; selection-background-color:#315ad3; padding:2px 4px; font-size:15px;}
QPushButton { color:#253e66; border:none; background:transparent; padding: 0 7px; border-radius:9px; font-weight:500; }
QPushButton:hover { background:#e6eefb; }
QPushButton:pressed, QPushButton:checked {background:#dbe6ff; color:#2045af; }
QPushButton:focus {border:1px solid #809deb;}
QPushButton:disabled {color:#8493aa;background:#eef2fa;}
QPushButton#main {background:#2552ce; color:white; border-radius:11px; font-weight:600; padding:0 13px;}
QPushButton#main:hover {background:#1d45b7;}
QPushButton#main:pressed {background:#133a9d;}
QPushButton#main:disabled {background:#aebfdf;}
QPushButton#tiny {padding:0;}
QPushButton#chip {font-size:13px; background:#eef3fd;color:#23477c;border-radius:10px;padding:0 9px;}
QPushButton#chip:hover {background:#dee9fc;color:#1c4099;}
QPushButton#danger {color:#a62243; background:#fce8ec; font-weight:600;border-radius:10px; padding:0 9px;}
QPushButton#danger:hover {background:#ffd2da;}
QPushButton#blue {color:#1e47b7; background:#e4edff; font-weight:600;}
QPushButton#blue:hover {background:#d8e5ff;}
QPushButton#listening {color:#006651; background:#cff5e8; border-radius:11px; font-weight:600; padding:0 13px;}
QPushButton#listening:hover {background:#b9ecdc;}
QToolTip {background:#142d51; border:0; color:white; padding:5px; font-size:13px;}
QMenu {background:white; border:1px solid #cad7e7; padding:6px;}
QMenu::item {padding:7px 19px 7px 12px; border-radius:6px;}
QMenu::item:selected {background:#e8efff;}
QMenu::separator {height:1px;background:#e0e7f3;margin:5px;}
QDialog {background:#f7faff;}
QComboBox,QLineEdit#prefs {background:white; border:1px solid #ccd8eb;padding:6px 9px;border-radius:8px;min-height:21px; font-size:14px;}
QComboBox QAbstractItemView {background:white;outline:0;selection-background-color:#244fc9;selection-color:white;}
QComboBox::drop-down {border:0; width:28px; background:transparent;}
QComboBox::down-arrow {image:url(@down@);width:16px;height:16px;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:16px;height:16px; border:1px solid #9eb3d2; border-radius:5px; background:white;}
QCheckBox::indicator:checked {background:#2552ce; border:1px solid #2552ce; image:url(@check@);}
QCheckBox::indicator:hover {border:1px solid #2552ce;}
QPushButton#pet {padding:0px; border:1px solid #d1def0; border-radius:14px;background:white;}
QPushButton#pet:checked {border:2px solid #3464dc;background:#e5efff;}
QPushButton#pet:hover {background:#eaf3ff;}
QTextBrowser {background:transparent;border:0;padding:0;}
QScrollBar:vertical {width:6px;background:transparent;}
QScrollBar::handle:vertical {min-height:15px;background:#c4d2e9;border-radius:3px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
""".replace("@check@", (ART / "check.svg").as_posix()).replace(
    "@down@", (ART / "chevron.svg").as_posix()
)


def row(parent=None, margin=0, gap=6):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    layout.setSpacing(gap)
    return layout


def column(parent=None, margin=0, gap=6):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    layout.setSpacing(gap)
    return layout


def panel(kind="card"):
    f = QFrame()
    f.setObjectName(kind)
    return f


def text(content="", size=14, color=NAVY, weight=400):
    w = QLabel(content)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"font-size:{size}px; color:{color}; font-weight:{weight};")
    return w


def set_style(w, name):
    if w.objectName() != name:
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)


def button(caption="", hint="", symbol=None, kind="", color=GRAY, height=34, size=18):
    w = QPushButton(caption)
    w.setObjectName(kind)
    w.setFixedHeight(height)
    if not caption:
        w.setFixedWidth(height)
    w.setAccessibleName(hint or caption)
    w.setToolTip(hint)
    w.setCursor(Qt.PointingHandCursor)
    if symbol:
        w.setIcon(icon(symbol, color, size))
        w.setIconSize(QSize(size, size))
    w.setAutoDefault(False)
    return w


class Buddy(QWidget):
    def __init__(self, pet, side):
        super().__init__()
        self.setFixedSize(side, side)
        self.mode = "ready"
        self.pet = ""
        self.set_pet(pet)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update)
        self.clock.start(155)

    def set_pet(self, pet):
        if self.pet != pet:
            self.pet = pet
            self.sheet = QPixmap(str(ART / (pet + ".webp")))
            self.setAccessibleName(pet)
            self.update()

    def pose(self, mode):
        if self.mode == mode:
            return
        self.mode = mode
        self.clock.setInterval({"listen": 126, "speak": 72, "think": 174}.get(mode, 155))
        self.update()

    def paintEvent(self, event):
        t = time.monotonic()
        base, count, hz = {"listen": (12, 6, 7), "speak": (18, 6, 14), "think": (24, 4, 5)}.get(
            self.mode, (0, 12, 6)
        )
        k = base + int(t * hz) % count
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), self.sheet, QRect((k % 6) * 176, (k // 6) * 176, 176, 176))
        p.end()


class Sky(QWidget):
    """A quiet sky behind the character. The audio bars use actual mic levels."""

    def __init__(self):
        super().__init__()
        self.levels = [0.0] * 17
        self.live = False

    def pulse(self, level):
        self.levels.append(level)
        self.levels = self.levels[-17:]
        self.update()

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rounded = QPainterPath()
        rounded.addRoundedRect(QRectF(0, 0, w, h), 17, 17)
        p.setClipPath(rounded)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0, QColor("#d5eaff"))
        grad.setColorAt(0.73, QColor("#eaf2ff"))
        grad.setColorAt(1, QColor("#f0f2fe"))
        p.fillRect(self.rect(), grad)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 118))
        for x, y, r in (
            (-5, h - 8, 30),
            (32, h + 7, 37),
            (80, h + 16, 36),
            (116, h + 16, 27),
            (w - 24, -20, 39),
            (w - 65, -16, 27),
            (w + 2, 4, 30),
        ):
            p.drawEllipse(QPointF(x, y), r, r)
        for x, y, r, color in (
            (16, 37, 5, WHITE),
            (42, 16, 3, "#6fa5fb"),
            (127, 20, 6, "#ffbc4f"),
            (115, h - 19, 4, WHITE),
            (w - 17, 45, 4, WHITE),
        ):
            path = QPainterPath()
            path.moveTo(x, y - r)
            path.quadTo(x + 1, y - 1, x + r, y)
            path.quadTo(x + 1, y + 1, x, y + r)
            path.quadTo(x - 1, y + 1, x - r, y)
            path.quadTo(x - 1, y - 1, x, y - r)
            p.fillPath(path, QColor(color))
        if self.live:
            for index, val in enumerate(self.levels):
                amp = 3 + min(17, val * 24) * (0.75 + 0.2 * math.sin(4 * index))
                p.setBrush(QColor("#098270"))
                p.drawRoundedRect(QRectF(w - 88 + 4 * index, 33 - amp * 0.5, 2.7, amp), 1.35, 1.35)
        p.end()

"""Window preview, in-app annotations and the click-through Kite pointer."""

from __future__ import annotations

import time

import win32gui as gui
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .mascots import Buddy

STYLE = """
QWidget {font-family:'Segoe UI';font-size:14px;color:#1D2A42;}
QWidget#window, QDialog {background:#F3F6FC;}
QLabel{background:transparent;}
QFrame#surface{background:#ffffff;border:1px solid #DDE4EE;border-radius:16px;}
QFrame#well{background:#F2F6FE;border:1px solid #E0E9FA;border-radius:12px;}
QPushButton{background:#EDF2FC;color:#254481;font-weight:600;border-radius:9px;border:none;padding:9px 12px;}
QPushButton:hover{background:#DCE7FE;}
QPushButton:pressed{background:#C9DBFD;}
QPushButton:disabled{background:#edf0f6;color:#8893A7;}
QPushButton#primary{background:#2353CD;color:white;}
QPushButton#primary:hover{background:#133FB8;}
QPushButton#primary:disabled{background:#DFE6F3;color:#7286A6;}
QPushButton#live{background:#D3F7EA;color:#08654C;}
QPushButton#danger{background:#FFE5E8;color:#A82439;}
QPushButton#danger:disabled{background:#EEF1F7;color:#A1A7B3;}
QPushButton#flat{color:#475770;background:transparent;}
QPushButton#flat:hover{background:#E3EAFB;}
QPushButton#suggest{border:1px solid #DBE3F0;border-radius:13px;background:white;padding:5px 11px;color:#31446C;font-size:13px;font-weight:500;}
QPushButton#suggest:hover{background:#EBF0FF;color:#163DA5;}
QPlainTextEdit{background:transparent;color:#243551;border:none;}
QLineEdit{border:none;font-size:16px;background:white;color:#193352;selection-background-color:#2855c8;selection-color:white;}
QComboBox{background:#F0F4FB;border:1px solid #D7E0F0;border-radius:8px;padding:6px 10px;min-height:21px;color:#273E67;font-weight:500;}
QComboBox::drop-down{border:none;width:21px;}
QComboBox QAbstractItemView,QListWidget{background:white;border:1px solid #DDE5F2;outline:none;border-radius:8px;padding:3px;selection-color:#1F4ABC;selection-background-color:#DFEBFF;}
QListWidget::item{padding:10px;border-radius:7px;}
QListWidget::item:hover{background:#F1F5FD;}
QCheckBox{spacing:7px;}
QToolTip{background:#18253C;color:white;border:0;padding:5px;}
QScrollBar:vertical{background:transparent;width:7px;}
QScrollBar::handle:vertical{border-radius:3px;min-height:20px;background:#ABBBD0;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
"""
GLYPHS = {
    "mic": '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/>',
    "send": '<path d="M12 20V4m-7 7 7-7 7 7"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
    "audio": '<path d="M3 9h4l5-5v16l-5-5H3zM16 9q3 3 0 6M19 5q6 7 0 14"/>',
    "muted": '<path d="M3 9h4l5-5v16l-5-5H3zM16 10l5 5m0-5-5 5"/>',
    "mini": '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M12 12h7v5h-7Z"/>',
    "settings": '<path d="M3 7h5m4 0h9M3 17h10m4 0h4"/><circle cx="10" cy="7" r="2.5"/><circle cx="15" cy="17" r="2.5"/>',
    "refresh": '<path d="M3 4v6h6M3 10a9 9 0 1 1 2.5 8"/>',
    "window": '<rect x="2" y="3" width="20" height="18" rx="3"/><path d="M2 9h20M5 6h1M8 6h1"/>',
    "number": '<path d="M5 8h16M3 16h16M10 3l-4 18M18 3l-4 18"/>',
}


def glyph(key, color="#304E8C"):
    p = QPixmap(64, 64)
    p.fill(Qt.transparent)
    painter = QPainter(p)
    text = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
        + GLYPHS[key].replace("currentColor", color)
        + "</svg>"
    )
    QSvgRenderer(text.encode()).render(painter)
    painter.end()
    p.setDevicePixelRatio(3)
    return QIcon(p)


def box(parent=None, row=False, space=8, pad=0):
    b = (QHBoxLayout if row else QVBoxLayout)(parent)
    b.setSpacing(space)
    b.setContentsMargins(*((pad,) * 4 if isinstance(pad, int) else pad))
    return b


def surface(name="surface"):
    w = QFrame()
    w.setObjectName(name)
    return w


def label(text, style="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(wrap)
    widget.setStyleSheet(style)
    return widget


def button(title, fn, kind="", symbol="", tip=""):
    b = QPushButton(title)
    b.setObjectName(kind)
    b.clicked.connect(fn)
    b.setAccessibleName(tip or title.strip())
    b.setCursor(Qt.PointingHandCursor)
    if symbol:
        b.setIcon(
            glyph(symbol, "white" if kind == "primary" else "#B3253F" if kind == "danger" else "#284883")
        )
    if tip:
        b.setToolTip(tip)
    return b


def change(b, name):
    b.setObjectName(name)
    b.style().unpolish(b)
    b.style().polish(b)
    b.update()


def marker(p, x, y, r, label_text=""):
    p.setBrush(QColor("#1D54CF"))
    p.setPen(QPen(QColor("white"), 1.4))
    p.drawEllipse(QPointF(x, y), r, r)
    if label_text:
        f = QFont("Segoe UI")
        f.setPixelSize(12)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(x - r, y - r, 2 * r, 2 * r), Qt.AlignCenter, label_text)


def arrow(p, x, y):
    p.save()
    p.translate(x, y)
    shape = QPainterPath()
    shape.moveTo(0, 0)
    shape.lineTo(6, 24)
    shape.lineTo(11, 17)
    shape.lineTo(18, 27)
    shape.lineTo(23, 23)
    shape.lineTo(16, 14)
    shape.lineTo(25, 11)
    shape.closeSubpath()
    pen = QPen(QColor("white"), 2.0)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(QColor("#1646D8"))
    p.drawPath(shape)
    p.restore()


class Pointer(QWidget):
    """A small, non-activating visual marker with no hit testing."""

    def __init__(self):
        super().__init__(
            None,
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.resize(78, 78)
        self.end = 0.0
        self.xy = None
        self.target = None
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.advance)
        self.clock.setInterval(16)

    def mark(self, target, point, duration):
        left, top, w, h = target.verify()
        dest = (left + point[0], top + point[1])
        if self.target != target or self.xy is None or not self.isVisible():
            self.xy = dest
        self.startpos = self.xy
        self.dest = dest
        self.target = target
        self.start = time.monotonic()
        self.end = self.start + max(duration, 0.018)
        self.advance()
        self.clock.start()

    def advance(self):
        now = time.monotonic()
        if now > self.end + 0.52 or not self.target or not gui.IsWindowVisible(self.target.hwnd):
            self.clear()
            return
        a = min(1, (now - self.start) / max(0.01, self.end - self.start))
        self.xy = tuple(
            round(u + (v - u) * a * (2 - a)) for u, v in zip(self.startpos, self.dest, strict=False)
        )
        scale = 1.0
        gx, gy = self.xy
        for s in QApplication.screens():
            r = s.geometry()
            dpr = s.devicePixelRatio()
            if r.x() <= gx < r.x() + r.width() * dpr and r.y() <= gy < r.y() + r.height() * dpr:
                scale = dpr
                gx = round(r.x() + (gx - r.x()) / scale)
                gy = round(r.y() + (gy - r.y()) / scale)
                break
        self.move(gx - 35, gy - 35)
        if not self.isVisible():
            self.show()
        self.update()

    def clear(self):
        self.clock.stop()
        self.hide()
        self.xy = None
        self.target = None

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = (time.monotonic() - self.end) / 0.42
        if 0 <= f < 1:
            p.setPen(QPen(QColor(47, 105, 255, round(240 * (1 - f))), 3))
            p.setBrush(QColor(53, 108, 255, round(80 * (1 - f))))
            p.drawEllipse(QPointF(35, 35), 7 + 23 * f, 7 + 23 * f)
        arrow(p, 35, 35)
        p.end()


class Preview(QWidget):
    pick = Signal(object)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(280, 175)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.image = None
        self.rect_img = QRectF()
        self.marks = []
        self.steps = []
        self.aim = None
        self.setAccessibleName("Selected app preview")
        self.setCursor(Qt.CrossCursor)

    def load(self, pic):
        if pic is None:
            self.image = None
        else:
            # QImage retains a reference to these RGB bytes for the duration of a frame.
            self.rgb = pic.tobytes()
            self.image = QImage(self.rgb, pic.width, pic.height, pic.width * 3, QImage.Format_RGB888)
        self.update()

    def clear(self):
        self.image = None
        self.rgb = None
        self.marks = []
        self.steps = []
        self.aim = None
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.fillPath(path, QColor("#18273E"))
        p.setClipPath(path)
        if self.image:
            scale = min(r.width() / self.image.width(), r.height() / self.image.height())
            w, h = self.image.width() * scale, self.image.height() * scale
            x, y = (r.width() - w) / 2, (r.height() - h) / 2
            self.rect_img = QRectF(x, y, w, h)
            p.drawImage(self.rect_img, self.image)
            for i, n in enumerate(self.marks):
                a, b = n.point
                marker(p, x + a * scale, y + b * scale, 11, str(i + 1))
            for i, step in enumerate(self.steps):
                if step.pos:
                    a, b = step.pos
                    marker(p, x + a * scale, y + b * scale, 13, str(i + 1))
            if self.aim:
                a, b = self.aim
                arrow(p, x + a * scale, y + b * scale)
        else:
            p.setPen(QColor("white"))
            p.drawText(r, Qt.AlignCenter, "Connecting…")
        p.end()

    def mousePressEvent(self, ev):
        if self.image and self.rect_img.contains(ev.position()) and ev.button() == Qt.LeftButton:
            p = ev.position() - self.rect_img.topLeft()
            self.pick.emit(
                (
                    int(p.x() * self.image.width() / self.rect_img.width()),
                    int(p.y() * self.image.height() / self.rect_img.height()),
                )
            )


class Floating(QWidget):
    def __init__(self, home, listen, stop):
        super().__init__(
            None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE)
        self.drag = None
        self.setFixedSize(118, 46)
        outer = box(self, pad=1)
        base = surface()
        base.setStyleSheet(
            "QFrame#surface{background:#FFFFFF;border:1px solid #CBD6E6;border-radius:21px;}QPushButton{padding:0px;border-radius:14px;}"
        )
        outer.addWidget(base)
        row = box(base, True, 3, (4, 0, 7, 0))
        self.buddy = Buddy(size=40)
        row.addWidget(self.buddy)
        self.home = home
        self.audio = button("", listen, "", "mic", "Start or pause listening")
        self.audio.setFixedSize(29, 29)
        row.addWidget(self.audio)
        self.stop = button("", stop, "danger", "stop", "Stop session (F8)")
        self.stop.setFixedSize(29, 29)
        row.addWidget(self.stop)
        self.set_status("Kite Live")

    def set_status(self, text):
        from html import escape

        self.setToolTip(
            '<div style="width:240px">'
            + escape(text or "Kite Live").replace("\n", "<br>")
            + "<br><br>Click the mascot to expand. Drag to move.</div>"
        )

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.drag = (ev.globalPosition().toPoint(), self.pos())

    def mouseMoveEvent(self, ev):
        if self.drag:
            self.move(self.drag[1] + ev.globalPosition().toPoint() - self.drag[0])

    def mouseReleaseEvent(self, ev):
        if self.drag and (ev.globalPosition().toPoint() - self.drag[0]).manhattanLength() < 5:
            self.home()
        elif self.drag:
            r = self.screen().availableGeometry()
            self.move(
                max(r.x(), min(self.x(), r.right() - self.width())),
                max(r.y(), min(self.y(), r.bottom() - self.height())),
            )
        self.drag = None

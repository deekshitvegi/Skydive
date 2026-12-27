"""A bounded app preview and a click-through pointer. No continuous display snapshots."""

import threading
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QWidget

from . import perception, win
from .design import BLUE, WHITE


class Preview(QWidget):
    marked = Signal(object, object)
    numbered = Signal(int)
    arrived = Signal(int, object, object, object, object)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Live preview of the selected application")
        self.setToolTip("Select a spot to review a click. Use Show numbers to label controls.")
        self.setFixedHeight(206)
        self.setCursor(Qt.CrossCursor)
        self.arrived.connect(self.consume)
        self.target = None
        self.frame = None
        self.version = 0
        self.busy = False
        self.enabled = False
        self.marks = None
        self.spot = None
        self.label_areas = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.grab_next)

    def follow(self, w, enabled):
        if self.target == w and self.enabled == enabled:
            return
        self.version += 1
        self.target = w
        self.enabled = enabled
        self.frame = self.spot = self.marks = None
        self.label_areas.clear()
        if enabled and w:
            self.timer.start(105)
            self.grab_next()
        else:
            self.timer.stop()
        self.update()

    def grab_next(self):
        if self.busy or not self.isVisible() or not self.enabled or not self.target:
            return
        self.busy = True
        token, w = self.version, self.target

        def work():
            img = box = title = None
            try:
                box, title = w.box(), w.title
                snap = perception.capture(w)
                snap.thumbnail((890, 480), resample=perception.Image.Resampling.BILINEAR)
                raw = snap.tobytes()
                img = QImage(raw, snap.width, snap.height, snap.width * 3, QImage.Format_RGB888).copy()
            except Exception:
                pass
            try:
                self.arrived.emit(token, w, img, box, title)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def consume(self, version, w, image, box, title):
        self.busy = False
        if version == self.version and w == self.target and self.enabled:
            self.frame = (image, box, title) if image else None
            self.update()

    def flash(self, w, spot, hold=False):
        if self.target == w:
            self.spot = spot, time.monotonic() + (20 if hold else 0.85)
            self.update()

    def region(self):
        img = self.frame[0]
        size = img.size().scaled(self.size(), Qt.KeepAspectRatio)
        r = QRect(QPoint(0, 0), size)
        r.moveCenter(self.rect().center())
        return r

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 12, 12)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor("#112344"))
        self.label_areas.clear()
        if not self.frame:
            p.setPen(QColor("#d9e7ff"))
            p.drawText(
                self.rect(),
                Qt.AlignCenter,
                "Waiting for an app view" if self.target else "Bring an app to the front",
            )
            p.end()
            return
        image, box, title = self.frame
        r = self.region()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, image)

        def locate(x, y):
            return QPointF(r.left() + r.width() * x / box[2], r.top() + r.height() * y / box[3])

        if self.marks and self.marks[:3] == (self.target, title, box):
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            for number, entry in enumerate(self.marks[-1], 1):
                x, y, b, c = entry[-1]
                center = locate((x + b) / 2, (y + c) / 2)
                rect = QRectF(
                    min(max(1, center.x() - 10), self.width() - 21),
                    min(max(1, center.y() - 10), self.height() - 21),
                    20,
                    20,
                )
                if any(
                    region.intersects(rect.adjusted(4, 4, -4, -4)) for _, region in self.label_areas
                ):
                    continue
                self.label_areas.append((number, rect))
                p.setBrush(QColor(BLUE))
                p.setPen(QPen(QColor(WHITE), 1.3))
                p.drawEllipse(rect)
                p.drawText(rect, Qt.AlignCenter, str(number))
        if self.spot and time.monotonic() < self.spot[1]:
            center = locate(*self.spot[0])
            p.setPen(QPen(QColor(WHITE), 2))
            p.setBrush(QColor(38, 99, 243, 140))
            p.drawEllipse(center, 10, 10)
        p.end()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not self.frame or not self.target:
            return
        pos = event.position()
        _, box, title = self.frame
        r = self.region()
        if not r.contains(pos.toPoint()):
            return
        try:
            if self.target.box() != box or self.target.title != title:
                return
            for n, rect in self.label_areas:
                if rect.contains(pos):
                    self.numbered.emit(n)
                    return
            spot = (
                round((pos.x() - r.left()) * box[2] / r.width()),
                round((pos.y() - r.top()) * box[3] / r.height()),
            )
            self.marked.emit(self.target, spot)
        except Exception:
            self.follow(None, False)


def display_position(w, point):
    x, y, _, _ = w.box()
    mon = win.api.GetMonitorInfo(win.api.MonitorFromWindow(w.hwnd, 2))
    screen = next(
        (s for s in QGuiApplication.screens() if s.name().lower() == mon["Device"].lower()),
        QGuiApplication.primaryScreen(),
    )
    corner = screen.geometry().topLeft()
    return corner + QPoint(
        round((x + point[0] - mon["Monitor"][0]) / screen.devicePixelRatio()),
        round((y + point[1] - mon["Monitor"][1]) / screen.devicePixelRatio()),
    )


class Pointer(QWidget):
    def __init__(self):
        super().__init__(
            None,
            Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(64, 64)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.t0 = 0.0
        self.u = 0.0

    def flash(self, w, spot):
        try:
            pos = display_position(w, spot) - QPoint(26, 26)
        except Exception:
            return
        self.origin = self.pos() if self.isVisible() else pos + QPoint(-12, 14)
        self.dest = pos
        self.t0 = time.monotonic()
        self.tick()
        self.show()
        self.clock.start(16)

    def clear(self):
        self.clock.stop()
        self.hide()

    def tick(self):
        self.u = (time.monotonic() - self.t0) / 0.82
        if self.u >= 1:
            self.clear()
            return
        self.move(self.origin + (self.dest - self.origin) * (1 - (1 - min(1, self.u * 6.8)) ** 3))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(min(1.0, (1 - self.u) * 5))
        r = 8 + 13 * min(1, self.u * 2)
        p.setPen(QPen(QColor("#437bff"), 2))
        p.setBrush(QColor(69, 130, 255, 60))
        p.drawEllipse(QPointF(26, 26), r, r)
        p.setPen(QPen(QColor(WHITE), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(BLUE))
        p.drawPolygon(QPolygonF([QPointF(*x) for x in ((26, 26), (52, 37), (41, 41), (37, 52))]))
        p.end()

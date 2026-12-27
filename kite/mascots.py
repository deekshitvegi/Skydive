"""Lightweight playback for characters modeled and animated by tools/plush.py."""

import time
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

NAMES = ("Kite", "Mochi", "Maple", "Bean", "Pip", "Biscuit")
BASE = Path(__file__).parent / "assets"
POSES = {
    "ready": (0, 12, 6),
    "hello": (0, 12, 8),
    "thinking": (24, 4, 4),
    "listening": (12, 6, 7),
    "speaking": (18, 6, 15),
    "paused": (28, 1, 1),
}


@lru_cache(maxsize=2)
def sheet(name):
    return QPixmap(str(BASE / (name + ".webp")))


@lru_cache(maxsize=6)
def picture(name):
    return QPixmap(str(BASE / (name + "-icon.webp")))


def pixmap(name="Kite", size=100, *_args, **_kw):
    return picture(name).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


@lru_cache(maxsize=12)
def icon(name="Kite", mood="ready"):
    ic = QIcon()
    for size in (16, 24, 32, 48, 64, 96, 128, 256):
        ic.addPixmap(pixmap(name, size, mood))
    return ic


class Buddy(QWidget):
    clicked = Signal()

    def __init__(self, name="Kite", size=80, parent=None):
        super().__init__(parent)
        self.name = name
        self.mood = "ready"
        self.level = 0
        self.last_blink = time.monotonic()
        self.setFixedSize(size, size)
        self.motion = True
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def showEvent(self, e):
        if self.motion:
            self.timer.start(46)

    def hideEvent(self, e):
        self.timer.stop()

    def set_motion(self, active):
        self.motion = active
        if active and self.isVisible():
            self.timer.start(46)
        else:
            self.timer.stop()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        dest = QRectF(self.rect())
        if self.motion:
            offset, count, speed = POSES.get(self.mood, POSES["ready"])
            pos = int(time.monotonic() * speed)
            if self.mood == "listening" and self.level > 0.15:
                pos = int(self.level * 4)
            i = offset + pos % count
            p.drawPixmap(dest, sheet(self.name), QRectF(176 * (i % 6), 176 * (i // 6), 176, 176))
        else:
            p.drawPixmap(self.rect(), picture(self.name))
        p.end()

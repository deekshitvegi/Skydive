"""Draw the option sheet and multi-resolution Windows icon directly from the mascot rigs."""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kite.mascots import NAMES, pixmap  # noqa: E402


def windows_icon(path, name):
    frames = []
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        f = QBuffer()
        f.open(QIODevice.WriteOnly)
        pixmap(name, size, "hello", t=0.3).save(f, "PNG")
        frames.append((size, bytes(f.data())))
    offset = 6 + 16 * len(frames)
    with path.open("wb") as out:
        out.write(struct.pack("<HHH", 0, 1, len(frames)))
        for s, data in frames:
            out.write(struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset))
            offset += len(data)
        for _, data in frames:
            out.write(data)


def render():
    app = QApplication([])
    (ROOT / "docs").mkdir(exist_ok=True)
    gallery = QPixmap(1140, 670)
    gallery.fill(QColor("#f5f7fc"))
    painter = QPainter(gallery)
    painter.setRenderHint(QPainter.Antialiasing)
    for i, name in enumerate(NAMES):
        x = 22 + (i % 3) * 372
        y = 20 + (i // 3) * 325
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(["#dfedff", "#ffeaf4", "#ffe8d7", "#e0f6e9", "#e8e9ff", "#fff1d9"][i]))
        painter.drawRoundedRect(QRectF(x, y, 350, 305), 25, 25)
        pic = pixmap(
            name,
            240,
            ["hello", "ready", "listening", "thinking", "happy", "hello"][i],
            t=0.14,
            level=0.75,
        )
        painter.drawPixmap(x + 55, y + 10, pic)
        font = QFont("Segoe UI")
        font.setPixelSize(26)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#223356"))
        painter.drawText(QRectF(x, y + 244, 350, 43), Qt.AlignCenter, name)
    painter.end()
    gallery.save(str(ROOT / "docs" / "mascots.png"))
    (ROOT / "kite" / "assets").mkdir(exist_ok=True)
    windows_icon(ROOT / "kite" / "assets" / "kite.ico", "Kite")
    app.quit()


if __name__ == "__main__":
    render()

"""An optional local Windows form for trying Kite. No files, accounts or network."""

import sys
from math import sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

PALETTES = {
    "Daylight": ("#90ccff", "#fcf8e2", "#ffeba6", "#92bee5", "#5d9ed6", "#2460ad"),
    "Sunset": ("#feac94", "#fff0ae", "#fff6ce", "#ee9790", "#bd6798", "#733e86"),
    "Dusk": ("#6e75e3", "#f2bdd6", "#fff2c6", "#9584cb", "#5852a9", "#2c296c"),
}


class Card(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(215)
        self.theme = "Daylight"
        self.words = ""

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        colors = PALETTES[self.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mask = QPainterPath()
        mask.addRoundedRect(QRectF(0, 0, w, h), 16, 16)
        p.setClipPath(mask)
        grad = QLinearGradient(0, 0, 0, h * 0.7)
        grad.setColorAt(0, QColor(colors[0]))
        grad.setColorAt(1, QColor(colors[1]))
        p.fillRect(self.rect(), grad)
        p.setPen(Qt.NoPen)
        cy = {"Daylight": 77, "Sunset": 104, "Dusk": 68}[self.theme]
        p.setBrush(QColor(255, 255, 255, 42))
        p.drawEllipse(QPointF(w * 0.72, cy), 48, 48)
        p.setBrush(QColor(colors[2]))
        p.drawEllipse(QPointF(w * 0.72, cy), 33, 33)
        for x, y in ((23, 56), (109, 37), (302, 42), (196, 64)):
            p.setBrush(QColor(255, 255, 255, 105))
            p.drawRoundedRect(QRectF(x, y, 42, 4), 2, 2)
        for i in range(3):
            path = QPainterPath()
            path.moveTo(-1, h)
            for x in range(-1, w + 4, 3):
                y = h * (0.51 + i * 0.16) + 15 * sin(x / 45 + i * 2.2) + 9 * sin(x / 70 - i * 0.9)
                path.lineTo(x, y)
            path.lineTo(w, h + 2)
            path.closeSubpath()
            p.fillPath(path, QColor(colors[3 + i]))
        p.setPen(QColor("#1d2148" if self.theme != "Dusk" else "#ffffff"))
        f = p.font()
        f.setFamily("Segoe UI")
        f.setPixelSize(21)
        f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(22, 17, w - 42, 62), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.words)
        p.end()


class Practice(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Postcard")
        self.setFixedSize(432, 488)
        self.setStyleSheet("""
          QWidget {background:#ffffff;font-family:'Segoe UI';color:#172c4f;font-size:14px}
          QLineEdit {border:1px solid #c0cfe6;border-radius:10px;padding:8px 12px;font-size:16px;selection-background-color:#2454c9}
          QLineEdit:focus {border:2px solid #3466d9;padding:7px 11px;}
          QPushButton {background:#f0f4fc;border:1px solid #e5ecf6;border-radius:10px;padding:9px 15px;font-weight:500;}
          QPushButton:checked {background:#e8efff;border:1px solid #2f65d5;color:#2049b7;font-weight:600;}
          QPushButton:hover {background:#e2ebff;}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(21, 15, 21, 20)
        root.setSpacing(9)
        title = QLabel("Postcard")
        title.setStyleSheet("font-size:23px; font-weight:650")
        root.addWidget(title)
        self.picture = Card()
        root.addWidget(self.picture)
        self.entry = QLineEdit()
        self.entry.setAccessibleName("Note")
        self.entry.setMaxLength(52)
        self.entry.setPlaceholderText("Write a short note…")
        self.entry.textChanged.connect(self.update_text)
        root.addWidget(QLabel("Note"))
        root.addWidget(self.entry)
        root.addWidget(QLabel("Sky"))
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.buttons = {}
        for name in PALETTES:
            b = QPushButton(name)
            b.setCheckable(True)
            b.setChecked(name == self.picture.theme)
            b.clicked.connect(lambda checked, name=name: self.select(name))
            self.buttons[name] = b
            controls.addWidget(b, 1)
        root.addLayout(controls)

    def update_text(self, value):
        self.picture.words = value
        self.picture.update()

    def select(self, value):
        self.picture.theme = value
        for k, b in self.buttons.items():
            b.setChecked(k == value)
        self.picture.update()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Practice()
    window.show()
    sys.exit(app.exec())

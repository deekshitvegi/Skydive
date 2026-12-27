"""Disposable external window for the native integration test. No network or persistence."""

import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

app = QApplication([])
w = QWidget()
w.resize(430, 300)
w.setWindowTitle("Kite • accessibility test")
v = QVBoxLayout(w)
for text in ("Title", "Details"):
    v.addWidget(QLabel(text))
    field = QLineEdit()
    field.setAccessibleName(text)
    field.setObjectName(text.lower())
    field.textChanged.connect(lambda content, k=text: print("field", k, content, flush=True))
    v.addWidget(field)
status = QLabel("Ready")
for text in ("Blue", "Mint", "Coral"):
    b = QPushButton(text)
    b.setAccessibleName(text)
    b.setObjectName(text.lower())

    def hit(clicked=False, key=text):
        status.setText(key)
        w.setStyleSheet(
            "QWidget {background: " + dict(Blue="#bddcff", Mint="#c6efe0", Coral="#f7bbac")[key] + "}"
        )
        print("clicked", key, flush=True)

    b.clicked.connect(hit)
    v.addWidget(b)
v.addWidget(status)
w.show()
QTimer.singleShot(55000, w.close)
print("hwnd", os.getpid(), int(w.winId()), flush=True)
sys.exit(app.exec())

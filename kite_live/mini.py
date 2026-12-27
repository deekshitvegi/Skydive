"""A non-activating companion which leaves focus with the working application."""

import json

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from .design import GRAY, GREEN, RED, WHITE, Buddy, button, column, icon, panel, row, set_style, text
from .paths import DATA

FLOAT = Qt.Tool | Qt.WindowDoesNotAcceptFocus | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint


def behind_button(b, enabled, mini=False):
    set_style(b, ("listening" if enabled else "blue") if mini else ("listening" if enabled else "main"))
    b.setIcon(icon("pause" if enabled else "mic", GREEN if enabled else ("#2658cd" if mini else WHITE)))
    if not mini:
        b.setText(" Pause" if enabled else " Listen")
    b.setAccessibleName("Pause mic" if enabled else "Listen")
    b.setToolTip("Pause the microphone" if enabled else "Start listening")


class Mini(QWidget):
    expand = Signal()

    def __init__(self, session):
        super().__init__(None, FLOAT)
        self.setWindowTitle("Kite Mini")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.anchor = None
        self.moved = False
        self.session = session
        self.setFixedSize(130, 48)
        box = column(self, 0, 0)
        shell = panel("base")
        box.addWidget(shell)
        line = row(shell, (4, 3, 7, 3), 4)
        self.buddy = Buddy(session.prefs["pet"], 42)
        self.buddy.setToolTip("Click to expand or drag to move")
        self.buddy.setCursor(Qt.OpenHandCursor)
        self.mic = button("", "Listen", "mic", "blue", height=34)
        self.stop = button("", "Stop everything  ·  F8", "stop", "danger", RED, height=34)
        self.mic.clicked.connect(session.toggle)
        self.stop.clicked.connect(session.stop)
        for w in (self.buddy, self.mic, self.stop):
            line.addWidget(w)
        self.bubble = QWidget(self, FLOAT)
        self.bubble.setAttribute(Qt.WA_TranslucentBackground)
        self.bubble.setAttribute(Qt.WA_ShowWithoutActivating)
        self.bubble.setFixedWidth(265)
        base = column(self.bubble, 0)
        card = panel("base")
        base.addWidget(card)
        content = column(card, (14, 11, 14, 12), 6)
        self.heading = text("", 14, weight=600)
        self.message = text("", 13, GRAY)
        self.message.setWordWrap(True)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        content.addWidget(self.heading)
        content.addWidget(self.message)
        self.decisions = QWidget()
        actions = row(self.decisions)
        self.yes = button("Yes", kind="main", height=32)
        self.no = button("Cancel", kind="blue", height=32)
        self.yes.clicked.connect(lambda: self.answer("yes"))
        self.no.clicked.connect(lambda: self.answer("cancel"))
        actions.addWidget(self.yes)
        actions.addWidget(self.no)
        content.addWidget(self.decisions)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.bubble.hide)
        self.last_pos = None
        self.placement = DATA / "mini-position.json"
        try:
            x, y = json.loads(self.placement.read_text(encoding="utf8"))
            if type(x) is int and type(y) is int:
                self.last_pos = QPoint(x, y)
        except (ValueError, OSError, TypeError, OverflowError):
            pass

    def answer(self, word):
        from .engine import Request

        self.bubble.hide()
        self.session.submit(Request(word))

    def open_on(self, screen):
        g = screen.availableGeometry()
        point = self.last_pos
        available = QGuiApplication.screenAt(point) if point is not None else None
        if not available:
            self.move(g.right() - self.width() - 24, g.bottom() - self.height() - 28)
        else:
            g = available.availableGeometry()
            self.move(
                max(g.left(), min(point.x(), g.right() - self.width())),
                max(g.top(), min(point.y(), g.bottom() - self.height())),
            )
        self.show()

    def hideEvent(self, e):
        self.bubble.hide()
        self.last_pos = self.pos()
        super().hideEvent(e)

    def arrange(self):
        g = self.screen().availableGeometry()
        b = self.bubble
        x = max(g.left() + 5, min(g.right() - b.width() - 5, self.x() + self.width() - b.width()))
        y = self.y() - b.height() - 5
        if y < g.top():
            y = self.y() + self.height() + 5
        b.move(x, y)

    def show_result(self, r):
        if not self.isVisible():
            return
        self.timeout.stop()
        self.heading.setText(
            QFontMetrics(self.heading.font()).elidedText(r.heading, Qt.ElideRight, 232)
        )
        self.message.setText(
            r.message if len(r.message) <= 180 else r.message[:157].strip() + "… Open Kite for more."
        )
        self.yes.setVisible(bool(r.confirm))
        self.decisions.setVisible(bool(r.confirm or r.draft))
        self.bubble.adjustSize()
        self.arrange()
        self.bubble.show()
        if not r.confirm and not r.draft:
            self.timeout.start(6500)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.anchor = (event.globalPosition().toPoint(), self.pos())
            self.moved = False

    def mouseMoveEvent(self, event):
        if not self.anchor:
            return
        delta = event.globalPosition().toPoint() - self.anchor[0]
        if delta.manhattanLength() > QApplication.startDragDistance():
            self.moved = True
        if self.moved:
            g = (
                QGuiApplication.screenAt(event.globalPosition().toPoint()) or self.screen()
            ).availableGeometry()
            pos = self.anchor[1] + delta
            self.move(
                min(max(pos.x(), g.left()), g.right() - self.width()),
                min(max(pos.y(), g.top()), g.bottom() - self.height()),
            )
            if self.bubble.isVisible():
                self.arrange()

    def mouseReleaseEvent(self, event):
        if self.anchor and not self.moved:
            self.expand.emit()
        elif self.anchor and self.moved:
            try:
                self.placement.write_text(json.dumps([self.x(), self.y()]), encoding="utf8")
            except OSError:
                pass
        self.anchor = None

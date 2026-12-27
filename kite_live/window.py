"""The small desktop controller. App following and preview are independent."""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QTextBrowser,
    QWidget,
)

from . import settings, win
from .design import (
    BLUE,
    GRAY,
    NAVY,
    RED,
    WHITE,
    Buddy,
    Sky,
    button,
    column,
    icon,
    panel,
    row,
    text,
)
from .engine import Reply, Request
from .mini import Mini, behind_button
from .paths import ART
from .preferences import Preferences
from .session import Session
from .view import Pointer, Preview


def shorten(label, value, limit):
    label.setText(QFontMetrics(label.font()).elidedText(value, Qt.ElideRight, max(45, limit)))
    label.setToolTip(value if label.text() != value else "")


class Panel(QWidget):
    def __init__(self, draft="", prefs=None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Kite Live")
        self.setWindowIcon(QIcon(str(ART / "kite.ico")))
        self.setFixedWidth(438)
        self.session = s = Session(settings.read() if prefs is None else prefs)
        self.pointer = Pointer()
        self.mini = Mini(s)
        self.mini.expand.connect(self.expand)
        self.compact_mode = False
        self.last_heard = ""
        self.edit_text = ""
        self.status_tip = ""
        self.prefs_open = False
        self.result = None
        self.closed = False
        self.on_top = False
        self.mark = None
        self.model_time = 0.0
        self.last_action = 0.0
        self.memory = []
        self.clicks = 0
        self.note_until = 0.0
        outer = column(self, 0, 0)
        self.shell = panel("base")
        outer.addWidget(self.shell)
        self.ui = column(self.shell, (17, 11, 17, 13), 11)

        top = row(gap=3)
        self.title = text("Kite Live", 21, NAVY, 680)
        top.addSpacing(2)
        top.addWidget(self.title)
        top.addStretch()
        self.sound = button("", "Toggle spoken replies", "sound", "tiny")
        self.sound.clicked.connect(self.toggle_sound)
        self.prefs_btn = button("", "Settings", "prefs", "tiny")
        self.prefs_btn.clicked.connect(self.preferences)
        self.mini_btn = button("", "Mini mode", "mini", "tiny")
        self.mini_btn.clicked.connect(self.compact)
        self.close_btn = button("", "Quit Kite", "close", "tiny")
        self.close_btn.clicked.connect(self.close)
        for b in (self.sound, self.prefs_btn, self.mini_btn, self.close_btn):
            top.addWidget(b)
        self.ui.addLayout(top)

        self.sky = Sky()
        self.sky.setFixedHeight(132)
        self.ui.addWidget(self.sky)
        scene = row(self.sky, (9, 5, 16, 5), 2)
        self.buddy = Buddy(s.prefs["pet"], 122)
        scene.addWidget(self.buddy)
        scene.addSpacing(8)
        details = column(gap=3)
        details.addStretch()
        self.state = text("Ready when you are", 19, NAVY, 650)
        self.hint = text("Speak or type a request", 13, GRAY)
        details.addWidget(self.state)
        details.addWidget(self.hint)
        details.addSpacing(9)
        switches = row(gap=8)
        self.listen = button(" Listen", "Start listening", "mic", "main", WHITE, 38, 19)
        self.listen.setMinimumWidth(107)
        self.listen.clicked.connect(s.toggle)
        switches.addWidget(self.listen)
        self.stop = button(
            " Stop  F8", "Stop voice, capture and actions", "stop", "danger", RED, 38, 16
        )
        self.stop.clicked.connect(s.stop)
        switches.addWidget(self.stop)
        switches.addStretch()
        details.addLayout(switches)
        details.addStretch()
        scene.addLayout(details, 1)

        target = row(gap=3)
        self.follow_btn = button(
            " Following", "Follow active app or pin a window", "follow", "", BLUE, 33, 17
        )
        self.follow_btn.clicked.connect(self.show_targets)
        self.follow_btn.setFixedWidth(103)
        target.addWidget(self.follow_btn)
        self.target = text("Active app", 14, NAVY, 600)
        self.target.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        target.addWidget(self.target, 1)
        self.view_btn = button("", "Show live app preview", "display", "tiny", BLUE, 33)
        self.view_btn.setCheckable(True)
        self.view_btn.toggled.connect(self.toggle_preview)
        self.num_btn = button("", "Show numbered controls", "number", "tiny", BLUE, 33)
        self.num_btn.clicked.connect(self.numbers)
        target.addWidget(self.view_btn)
        target.addWidget(self.num_btn)
        self.ui.addLayout(target)

        self.preview = Preview()
        self.preview.hide()
        self.preview.marked.connect(self.select_point)
        self.preview.numbered.connect(lambda n: self.request(f"Click number {n}"))
        self.ui.addWidget(self.preview)

        self.conversation = panel()
        self.ui.addWidget(self.conversation)
        inside = column(self.conversation, (14, 11, 14, 13), 5)
        header = row(gap=5)
        self.speaker = text("Try a request", 15, NAVY, 625)
        self.speaker.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header.addWidget(self.speaker, 1)
        self.read_btn = button("", "Read this answer aloud", "play", "tiny", BLUE, 25, 14)
        self.read_btn.hide()
        self.read_btn.clicked.connect(self.read_answer)
        self.edit = button(" Edit", "Edit this request", "edit", "", BLUE, 26, 14)
        self.edit.clicked.connect(self.correct)
        self.edit.hide()
        header.addWidget(self.read_btn)
        header.addWidget(self.edit)
        inside.addLayout(header)
        self.message = QTextBrowser()
        self.message.setReadOnly(True)
        self.message.setFocusPolicy(Qt.NoFocus)
        self.message.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.message.setOpenExternalLinks(False)
        self.message.setOpenLinks(False)
        self.message.setAccessibleName("Kite’s response")
        self.message.setStyleSheet("color:#425978; font-size:14px;")
        self.message.document().setDocumentMargin(0)
        self.message.setFixedHeight(43)
        inside.addWidget(self.message)
        self.transcript = text("", 13, GRAY)
        self.transcript.setWordWrap(True)
        self.transcript.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.transcript.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.transcript.hide()
        inside.addWidget(self.transcript)
        self.actions = QWidget()
        strip = row(self.actions)
        self.yes = button("Confirm", symbol="ok", kind="main", color=WHITE, height=34)
        self.yes.clicked.connect(lambda: self.request("yes"))
        self.cancel = button("Cancel", kind="blue", height=34)
        self.cancel.clicked.connect(lambda: self.request("cancel"))
        strip.addWidget(self.yes, 1)
        strip.addWidget(self.cancel, 1)
        self.actions.hide()
        inside.addWidget(self.actions)

        self.entry = panel("entry")
        line = row(self.entry, (7, 6, 7, 6), 4)
        self.input = QLineEdit()
        self.input.setAccessibleName("Request or draft")
        self.input.setMaxLength(1500)
        self.input.setPlaceholderText("Type a request…")
        self.input.setText(draft)
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self.run_edit)
        line.addWidget(self.input, 1)
        self.send = button("", "Run request", "run", "main", WHITE, 38, 21)
        self.send.setFixedWidth(40)
        self.send.clicked.connect(self.run_edit)
        line.addWidget(self.send)
        self.ui.addWidget(self.entry)

        examples = row(gap=6)
        self.chips = []
        for label, cmd in (
            ("Draft in Codex", "Type in Codex"),
            ("Open Chrome", "Open Google Chrome"),
            ("Read screen", "What do you see?"),
        ):
            item = button(label, cmd, kind="chip", height=31)
            item.clicked.connect(lambda checked=False, c=cmd: self.request(c))
            self.chips.append(item)
            examples.addWidget(item, 1)
        self.ui.addLayout(examples)
        footer = row(gap=3)
        self.ram = button("On device", "View current memory use", kind="footer", height=26)
        self.ram.setStyleSheet("font-size:12px; color:#526886;padding:0 4px;")
        self.ram.clicked.connect(self.usage)
        self.metric_label = text("", 12, GRAY)
        self.metric_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.metric_label.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        footer.addWidget(self.ram)
        footer.addWidget(self.metric_label, 1)
        self.help = button("", "Examples and shortcuts", "help", "tiny", GRAY, 25, 16)
        self.help.clicked.connect(lambda: self.request("help"))
        footer.addWidget(self.help)
        self.ui.addLayout(footer)

        self.escape = QShortcut(QKeySequence("Esc"), self)
        self.escape.activated.connect(self.on_escape)
        self.reflow_timer = QTimer(self)
        self.reflow_timer.setSingleShot(True)
        self.reflow_timer.timeout.connect(self.reflow)
        s.changed.connect(self.on_event)
        self.on_event("prefs", s.prefs)
        self.on_event("voice", False)
        self.show_reply(
            Reply(
                "Ready to help",
                "Try “Type hello in Codex” or “Close the current Chrome tab”. Drafts stay unsent.",
            )
        )
        s.follow(True)
        s.stats()
        self.reflow()

    def reflow(self):
        g = self.screen().availableGeometry()
        if self.preview.isVisibleTo(self):
            self.preview.setFixedHeight(max(94, min(208, g.height() - 566)))
        for layout in (self.conversation.layout(), self.ui, self.layout()):
            layout.invalidate()
            layout.activate()
        self.setFixedHeight(self.layout().minimumSize().height())
        if self.isVisible():
            self.move(
                min(max(self.x(), g.left()), g.right() - self.width() + 1),
                max(g.top(), min(self.y(), g.bottom() - self.height() + 1)),
            )

    def resize_later(self):
        self.reflow_timer.start(0)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < 54:
            self.windowHandle().startSystemMove()

    def start(self, mini=False):
        g = self.screen().availableGeometry()
        self.move(g.right() - self.width() - 25, g.top() + max(4, (g.height() - self.height()) // 2))
        if mini:
            self.compact()
        else:
            self.show()
        self.resize_later()

    def closeEvent(self, e):
        if not self.closed:
            self.closed = True
            self.preview.follow(None, False)
            self.pointer.clear()
            self.mini.close()
            self.session.close()
        e.accept()
        QApplication.instance().quit()

    def expand(self):
        self.compact_mode = False
        self.showNormal()
        self.refresh_pose()
        self.mini.hide()
        self.raise_()
        self.activateWindow()
        self.sync_preview()
        self.resize_later()

    def compact(self):
        self.compact_mode = True
        self.mini.open_on(self.screen())
        self.hide()
        self.sync_preview()
        if self.session.pending or self.session.draft:
            self.mini.show_result(self.result)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "preview"):
            self.sync_preview()

    def preferences(self):
        if self.prefs_open:
            return
        self.prefs_open = True
        s = self.session
        s.accepting = False
        s.voice.send("interrupt")
        if s.busy or s.draft or s.pending:
            s.abort()
            s.reply("Cancelled", "The previous request is cleared.")
        dlg = Preferences(self, s.prefs)
        try:
            if dlg.exec() == QDialog.Accepted:
                s.apply(dlg.values())
        finally:
            dlg.deleteLater()
            self.prefs_open = False
            s.accepting = True

    def toggle_sound(self):
        s = self.session
        s.apply(dict(s.prefs, voice="Kite" if s.prefs["voice"] == "Off" else "Off"))
        self.refresh_pose()

    def on_escape(self):
        if self.session.pending or self.session.draft or self.session.busy:
            self.request("cancel")
        elif self.view_btn.isChecked():
            self.view_btn.setChecked(False)
        else:
            self.compact()

    def request(self, command):
        if self.session.draft and command not in ("yes", "cancel"):
            self.session.abort()
        self.session.submit(Request(command))

    def run_edit(self):
        value = self.input.text().strip()
        if not value or self.session.busy:
            return
        self.input.clear()
        self.session.submit(Request(value))

    def correct(self):
        if self.edit_text:
            if self.compact_mode:
                self.expand()
            if self.input.text() and self.input.text() != self.edit_text:
                self.on_event("note", "Clear the command line first to keep your text.")
                return
            self.input.setText(self.edit_text)
            self.input.setFocus()
            self.input.selectAll()

    def read_answer(self):
        if self.result:
            self.session.speak(self.result.speech or self.result.message)

    def show_targets(self):
        menu = QMenu(self)
        s = self.session
        follow = menu.addAction("Follow the active app")
        follow.setCheckable(True)
        follow.setChecked(not s.pin)
        follow.triggered.connect(lambda: s.select(None))
        menu.addSeparator()
        for w in win.catalog()[:30]:
            label = w.name + "   ·   " + w.title
            action = menu.addAction(
                QFontMetrics(self.font()).elidedText(label.replace("&", "&&"), Qt.ElideRight, 360)
            )
            action.setCheckable(True)
            action.setChecked(s.pin == w)
            action.triggered.connect(lambda checked=False, app=w: s.select(app))
        menu.exec(self.follow_btn.mapToGlobal(QPoint(0, self.follow_btn.height() + 3)))
        menu.deleteLater()

    def usage(self):
        self.session.stats()
        menu = QMenu(self)
        for label, value in zip(("Interface", "Voice", "Vision"), self.memory, strict=True):
            menu.addAction(f"{label}     {settings.human(value) if value else 'Off'}").setEnabled(False)
        menu.addSeparator()
        menu.addAction("RAM is the current Windows working set.").setEnabled(False)
        menu.addAction("GPU memory is separate.").setEnabled(False)
        if self.session.engine.brain.pid and not self.session.busy:
            menu.addAction("Unload vision").triggered.connect(lambda: self.session.engine.brain.stop())
        menu.exec(self.ram.mapToGlobal(QPoint(0, self.ram.height())))
        menu.deleteLater()

    def numbers(self):
        self.request("Hide numbers" if self.preview.marks else "Show numbers")

    def select_point(self, w, point):
        if self.session.busy or self.session.draft or self.session.pending:
            return
        self.preview.flash(w, point, True)
        self.session.submit(Request("Marked spot", "preview"), w, point)

    def sync_preview(self):
        visible = self.view_btn.isChecked() and not self.compact_mode and not self.isMinimized()
        self.preview.follow(self.session.target, visible)

    def toggle_preview(self, shown):
        self.preview.setVisible(shown)
        self.view_btn.setToolTip("Hide preview" if shown else "Show live app preview")
        self.sync_preview()
        self.resize_later()

    def show_body(self, heading, content):
        self.speaker.setText(heading)
        self.speaker.setToolTip(heading)
        self.message.setPlainText(content)
        doc = self.message.document()
        doc.setTextWidth(362)
        self.message.setFixedHeight(min(143, max(39, round(doc.size().height()) + 5)))
        self.message.verticalScrollBar().setValue(0)
        self.resize_later()

    def set_transcript(self, prefix, value=""):
        w = self.transcript
        if value:
            full = prefix + "   " + value
            w.setText(full if len(full) < 138 else full[:131] + "…")
            w.setToolTip(value)
            w.show()
        else:
            w.setText("")
            w.hide()
        self.resize_later()

    def show_reply(self, result):
        self.result = result
        s = self.session
        self.show_body(result.heading, result.message)
        self.edit_text = result.edit or self.last_heard
        self.edit.setVisible(bool(self.edit_text) and not result.confirm and not result.draft)
        self.set_transcript("Heard", self.last_heard)
        self.read_btn.setVisible(
            bool(result.speech and not result.confirm and s.prefs["voice"] != "Off")
        )
        self.actions.setVisible(bool(result.confirm or result.draft))
        self.yes.setVisible(bool(result.confirm))
        self.cancel.setText("Cancel draft" if result.draft else "Cancel")
        self.yes.setText("Close this tab" if result.confirm and result.confirm.ticket else "Confirm")
        self.input.setPlaceholderText("What should I type?" if result.draft else "Type a request…")
        self.send.setEnabled(True)
        for chip in self.chips:
            chip.setEnabled(not (result.draft or result.confirm))
        if result.duration:
            self.last_action = result.duration
            self.note_until = 0.0
        self.refresh_pose()
        self.refresh_metric()
        self.mini.show_result(result)

    def refresh_metric(self):
        if time.monotonic() < self.note_until:
            return
        bits = []
        if self.model_time:
            bits.append(f"{self.model_time * 1000:.0f} ms voice")
        if self.last_action:
            bits.append(f"{self.last_action:.2f} s")
        if self.clicks or self.last_action:
            bits.append(f"{self.clicks} click/min" if self.clicks == 1 else f"{self.clicks} clicks/min")
        if not bits:
            bits.append("F8 stops everything")
        shorten(self.metric_label, "  ·  ".join(bits), 217)

    def refresh_pose(self):
        s = self.session
        live = s.voice.listening
        # Keep follow-up questions and the mic controls reachable, without
        # activating Kite or stealing keyboard focus from an editor.
        wanted = bool(live or s.pending or s.draft)
        if (
            wanted != self.on_top
            and not self.testAttribute(Qt.WA_DontShowOnScreen)
            and self.isVisible()
        ):
            try:
                win.gui.SetWindowPos(
                    int(self.winId()),
                    win.const.HWND_TOPMOST if wanted else win.const.HWND_NOTOPMOST,
                    0,
                    0,
                    0,
                    0,
                    win.const.SWP_NOMOVE | win.const.SWP_NOSIZE | win.const.SWP_NOACTIVATE,
                )
                self.on_top = wanted
            except Exception:
                pass
        if s.recording:
            mode, heading, hint = "listen", "Listening…", "Finish the phrase naturally"
        elif s.busy:
            mode, heading, hint = "think", "Working…", s.status
        elif s.recognizing:
            mode, heading, hint = "think", "Transcribing…", "Checking the full phrase"
        elif s.speaking:
            mode, heading, hint = "speak", "Speaking", "You can interrupt me"
        elif live and not s.ready:
            mode, heading, hint = (
                "think",
                "Warming up…",
                "You can start speaking" if s.mic else "Opening the microphone",
            )
        elif s.pending:
            mode, heading, hint = (
                "ready",
                "Confirm this?",
                "Say yes or cancel" if live else "Check the target below",
            )
        elif s.draft:
            mode, heading, hint = (
                "listen" if live else "ready",
                "Ready for text",
                "Say your message" if live else "Type your message below",
            )
        elif live:
            mode, heading, hint = (
                "ready",
                "Hold F9 to talk" if s.prefs["hold"] else "Listening",
                "English   ·   " + s.ready + "   ·   On device",
            )
        else:
            mode, heading, hint = "ready", "Ready when you are", "Speak or type a request"
        self.sky.live = bool(live and s.mic)
        self.buddy.pose(mode)
        self.mini.buddy.pose(mode)
        shorten(self.state, heading, 157 if live else 232)
        shorten(self.hint, hint, 232)
        self.hint.setToolTip(s.mic or hint)
        self.sky.update()

    def on_event(self, tag, value):
        s = self.session
        if tag == "busy":
            if value.source != "voice":
                self.last_heard = ""
                self.model_time = 0.0
            self.last_action = 0.0
            self.edit.hide()
            self.read_btn.hide()
            self.yes.hide()
            self.cancel.setText("Cancel")
            self.actions.show()
            self.mini.bubble.hide()
            self.send.setEnabled(False)
            self.show_body("Working…", value.text)
            self.set_transcript("")
            for chip in self.chips:
                chip.setEnabled(False)
            self.refresh_pose()
        elif tag in ("pose", "status"):
            self.refresh_pose()
        elif tag == "target":
            self.follow_btn.setText(" Pinned" if s.pin else " Following")
            self.follow_btn.setIcon(icon("pin" if s.pin else "follow", BLUE, 17))
            shorten(self.target, value.name if value else "Active app", 197)
            self.target.setToolTip(value.title if value else "You can still open an app by name.")
            self.sync_preview()
        elif tag == "reply":
            self.show_reply(value)
        elif tag == "voice":
            behind_button(self.listen, value)
            behind_button(self.mini.mic, value, True)
            if (
                value
                and not (s.pending or s.draft or s.busy)
                and self.result
                and self.result.heading
                in (
                    "Voice stopped",
                    "Couldn’t start voice",
                    "Stopped",
                    "Microphone paused",
                    "Connecting microphone",
                )
            ):
                self.last_heard = ""
                if s.mic:
                    self.show_reply(Reply("Microphone connected", s.mic))
                else:
                    self.show_reply(Reply("Connecting microphone", "Waiting for audio from Windows."))
            elif (
                not value
                and self.result
                and self.result.heading in ("Microphone connected", "Connecting microphone")
            ):
                self.show_reply(Reply("Microphone paused", "Choose Listen to start again."))
            self.refresh_pose()
        elif tag == "meter":
            self.sky.pulse(value)
        elif tag == "stats":
            self.memory, self.clicks = value
            self.ram.setText("On device  ·  " + settings.human(sum(self.memory)))
            self.ram.setToolTip(
                "\n".join(
                    f"{n}   {settings.human(v)}"
                    for n, v in zip(("Interface", "Voice", "Vision"), self.memory, strict=True)
                )
            )
            self.refresh_metric()
        elif tag == "point":
            self.pointer.flash(*value)
            self.preview.flash(*value)
        elif tag == "click":
            self.clicks = len(s.history)
            self.refresh_metric()
        elif tag == "heard":
            self.last_heard, self.model_time = value
            self.set_transcript("Heard", self.last_heard)
        elif tag == "partial":
            self.set_transcript("Hearing", value)
        elif tag == "clear_partial":
            self.set_transcript("Heard", self.last_heard)
        elif tag == "note":
            self.note_until = time.monotonic() + 4.5
            shorten(self.metric_label, value, 215)
        elif tag == "labels":
            if value:
                if self.compact_mode:
                    self.expand()
                self.view_btn.setChecked(True)
            self.preview.marks = value
            self.num_btn.setToolTip("Hide numbers" if value else "Show numbered controls")
            self.preview.update()
        elif tag == "prefs":
            self.mini.buddy.set_pet(value["pet"])
            self.buddy.set_pet(value["pet"])
            self.sound.setIcon(icon("muted" if value["voice"] == "Off" else "sound"))
            self.sound.setToolTip("Spoken replies  ·  " + value["voice"])
        elif tag == "clear":
            self.pointer.clear()
            self.preview.spot = self.preview.marks = None
            self.last_heard = self.edit_text = ""
            self.set_transcript("")
            self.mini.bubble.hide()
            self.model_time = self.last_action = 0.0
            self.refresh_pose()
        elif tag == "stop":
            self.view_btn.setChecked(False)
            self.preview.follow(None, False)
            self.session.follow(True)
        elif tag == "local":
            if value.verb == "compact":
                self.compact()
            elif value.verb == "expand":
                self.expand()
            elif value.verb == "sound":
                if bool(value.value == "off") != bool(s.prefs["voice"] == "Off"):
                    self.toggle_sound()
            elif value.verb == "list":
                self.expand()
                self.show_targets()
            elif value.verb in ("pin", "follow"):
                s.select(s.target if value.verb == "pin" else None)
                s.reply(
                    "Following",
                    ("Pinned to " + s.pin.name + ".") if s.pin else "Following the active app.",
                )

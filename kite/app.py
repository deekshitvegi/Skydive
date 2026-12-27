"""Kite Live. All mutations are bound to one target and one cancellable command."""

from __future__ import annotations

import os
import re
import threading
import time
import traceback
from collections import deque

import win32gui as gui
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from . import access, apps, native, planner, screen, window_intent
from . import windows as win
from .actions import Driver
from .inference import ROOT
from .intent import Plan, Step, continuation, norm, open_request, strip_request
from .mascots import NAMES, Buddy, icon
from .memory import memory_mb
from .voicehost import VoiceHost
from .widgets import STYLE, Floating, Pointer, Preview, box, button, change, glyph, label, surface
from .windows import Halt

MUTED = "font-size:13px;color:#536683"
BOLD = "font-size:15px;font-weight:650;color:#1E3354"


def combo(items, value):
    c = QComboBox()
    c.addItems(items)
    c.setCurrentText(value)
    return c


def checkbox(text, value):
    c = QCheckBox(text)
    c.setChecked(value)
    return c


class Options(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.setWindowTitle("Kite preferences")
        self.setMinimumWidth(528)
        col = box(self, pad=19, space=10)
        col.addWidget(label("Choose a companion", BOLD))
        grid = QGridLayout()
        self.name = w.name
        self.options = []
        for i, name in enumerate(NAMES):
            b = button(name, lambda _=False, n=name: self.select(n))
            b.setIcon(icon(name))
            b.setIconSize(QSize(54, 54))
            b.setMinimumWidth(144)
            self.options.append((name, b))
            grid.addWidget(b, i // 3, i % 3)
        self.select(w.name)
        col.addLayout(grid)
        self.motion = checkbox("Animate mascot", w.motion)
        col.addWidget(self.motion)
        col.addWidget(label("Microphone", BOLD))
        self.devices = QComboBox()
        self.devices.setMaximumWidth(495)
        self.devices.addItem("Default microphone", None)
        try:
            from .speech import inputs

            for idx, name in inputs():
                self.devices.addItem(name, idx)
        except Exception:
            pass
        self.devices.setCurrentIndex(max(0, self.devices.findData(w.dev)))
        col.addWidget(self.devices)
        self.capture_mode = combo(["Hands-free · F9 optional", "Hold F9 only"], "")
        self.capture_mode.setCurrentIndex(int(w.voice.hold_only))
        row = box(row=True)
        row.addWidget(label("While listening"))
        row.addWidget(self.capture_mode, 1)
        col.addLayout(row)
        self.vocabulary = QLineEdit()
        self.vocabulary.setAccessibleName("Custom speech words")
        self.vocabulary.setText(w.voice.custom)
        self.vocabulary.setMaxLength(160)
        self.vocabulary.setPlaceholderText("Names separated by commas")
        self.vocabulary.setStyleSheet(
            "background:white;border:1px solid #CDDAEB;border-radius:7px;padding:6px 8px;font-size:14px;color:#223A66"
        )
        row = box(row=True)
        row.addWidget(label("Custom words"))
        row.addWidget(self.vocabulary, 1)
        col.addLayout(row)
        line = box(row=True)
        line.addWidget(label("Pause before sending"))
        self.pause = combo(
            ["Short · 450 ms", "Normal · 670 ms", "Long · 1.1 s"],
            {450: "Short · 450 ms", 670: "Normal · 670 ms", 1100: "Long · 1.1 s"}[w.pause_ms],
        )
        line.addStretch()
        line.addWidget(self.pause)
        col.addLayout(line)
        self.headphones = checkbox("Using headphones (disable playback echo filter)", w.headphones)
        col.addWidget(self.headphones)
        self.review = checkbox("Ask before every action plan", w.review_all)
        col.addWidget(self.review)
        voice_line = box(row=True)
        voice_line.addWidget(label("Spoken replies"))
        self.output = combo(["Kite voice", "Windows voice", "Off"], "")
        self.output.setCurrentIndex(2 if not w.replies else int(w.voice.native))
        voice_line.addWidget(self.output, 1)
        col.addLayout(voice_line)
        line = box(row=True)
        line.addWidget(label("Vision"))
        self.vision = combo(
            ["Auto · unload after 90s", "Unload after each answer", "Controls only · no Qwen"], ""
        )
        self.vision.setCurrentIndex(2 if w.brain.controls_only else 1 if w.light else 0)
        line.addWidget(self.vision, 1)
        col.addLayout(line)
        col.addWidget(
            label("Audio stays local. Stopping releases the microphone and speech model.", MUTED, True)
        )
        footer = box(row=True)
        footer.addStretch()
        footer.addWidget(button("Cancel", self.reject, "flat"))
        footer.addWidget(button("Apply", self.accept, "primary"))
        col.addLayout(footer)

    def select(self, name):
        self.name = name
        for n, b in self.options:
            change(b, "primary" if n == name else "")


class Live(QWidget):
    receive = Signal(int, int, str, object)
    audio = Signal(int, str, object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Kite Live")
        self.setObjectName("window")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(788, 570)
        dim = QApplication.primaryScreen().availableGeometry()
        self.resize(min(dim.width() - 40, 950), min(dim.height() - 62, 728))
        self.cfg = QSettings(str(ROOT / "preferences.ini"), QSettings.IniFormat)
        self.name = self.cfg.value("mascot", "Kite")
        if self.name not in NAMES:
            self.name = "Kite"
        self.motion = self.cfg.value("motion", True, type=bool)
        self.pause_ms = self.cfg.value("pause", 670, type=int)
        if self.pause_ms not in (450, 670, 1100):
            self.pause_ms = 670
        self.dev = None
        self.headphones = self.cfg.value("headphones", False, type=bool)
        self.review_all = self.cfg.value("review", False, type=bool)
        self.light = self.cfg.value("light", False, type=bool)
        self.replies = self.cfg.value("replies", True, type=bool)
        self.setWindowIcon(icon(self.name))
        self.brain = planner.Intelligence()
        self.brain.controls_only = self.cfg.value("direct_only", False, type=bool)
        self.voice = VoiceHost(self.audio.emit)
        self.voice.native = self.cfg.value("native", False, type=bool)
        self.voice.hold_only = self.cfg.value("hold_only", False, type=bool)
        self.voice.custom = self.cfg.value("words", "", type=str)
        self.last_heard = ""
        self.alternate = ""
        self.f9_available = False
        self.correction_active = False
        self.follow = True
        self.shared = False
        self.listing_apps = False
        self.last_foreground = None
        self.next_focus_check = 0.0
        self.ignore_switch_until = 0.0
        self.epoch = 0
        self.turn = 0
        self.target = None
        self.feed = None
        self.driver = None
        self.stop = threading.Event()
        self.cancel = threading.Event()
        self.mic_ready = False
        self.talking = False
        self.closed = False
        self.phase = "idle"
        self.pending = None
        self.pending_window = None
        self.window_feedback_until = 0.0
        self.frame_no = 0
        self.frame = None
        self.counter = deque()
        self.speech_queue = deque()
        self.last_action = ""
        self.fragment = ""
        self.utterance = 0
        self.confident = True
        self.active_voice = False
        self.report = []
        self.timestamps = []
        self.audio.connect(self.on_audio)
        self.receive.connect(self.on_event)
        self.pointer = Pointer()
        self.mini = Floating(self.restore, self.listen, self.stop_all)
        self.mini.buddy.name = self.name
        self.mini.buddy.set_motion(self.motion)
        self.render_ui()
        self.refresh()
        self.beat = QTimer(self)
        self.beat.timeout.connect(self.tick)
        self.beat.start(32)
        self.stats = QTimer(self)
        self.stats.timeout.connect(self.metrics)
        self.stats.start(1000)
        self.esc = QShortcut(QKeySequence("Escape"), self)
        self.esc.activated.connect(self.cancel_action)
        self.listener = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.listener.activated.connect(self.listen)
        self.stop_shortcut = QShortcut(QKeySequence("F8"), self)
        self.stop_shortcut.activated.connect(self.stop_all)
        self.metrics()
        self.last_interaction = time.monotonic()
        self.set_state(
            "Ready",
            "Click Listen once and speak naturally. Switch apps and Kite follows along.\n\nAsk “What do you see?” or say “Open Calculator”.",
        )
        self.update_controls()
        self.entry.setFocus()

    def render_ui(self):
        main = box(self, space=12, pad=(21, 12, 21, 16))
        head = box(row=True, space=9)
        self.buddy = Buddy(self.name, 60)
        self.buddy.set_motion(self.motion)
        head.addWidget(self.buddy)
        brand = box(space=0)
        brand.addWidget(
            label("Kite Live", "font-size:23px;font-weight:750;letter-spacing:-.7px;color:#14294B")
        )
        self.memory = label("Local on this PC", MUTED)
        brand.addWidget(self.memory)
        head.addLayout(brand)
        head.addStretch()
        self.speaker = button("", self.toggle_sound, "flat", "audio", "Toggle spoken replies")
        self.speaker.setFixedSize(39, 38)
        head.addWidget(self.speaker)
        head.addWidget(button("", self.options, "flat", "settings", "Voice, mascot and memory settings"))
        head.addWidget(button("  Mini", self.compact, "flat", "mini", "Floating companion"))
        self.halt = button(
            "  Stop   F8", self.stop_all, "danger", "stop", "End capture and listening now"
        )
        head.addWidget(self.halt)
        main.addLayout(head)
        shell = surface()
        main.addWidget(shell, 1)
        center = box(shell, space=11, pad=13)
        line = box(row=True, space=7)
        self.back = button(
            "  Pin window", self.toggle_pin, "flat", "window", "Pin one window or return to Follow screen"
        )
        line.addWidget(self.back)
        self.caption = label("Choose an app", BOLD)
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(self.caption, 1)
        self.reload = button("  Refresh", self.refresh, "flat", "refresh", "Refresh open windows")
        self.numbers = button("  Numbers", self.labels, "flat", "number", "Number the controls on screen")
        line.addWidget(self.reload)
        line.addWidget(self.numbers)
        self.input_mode = combo(["Kite pointer", "System mouse"], "Kite pointer")
        self.input_mode.setToolTip(
            "Kite uses app accessibility controls. System mouse moves your real pointer and requires review."
        )
        self.input_mode.currentIndexChanged.connect(self.mode_changed)
        self.speed = combo(["Steady", "Fast", "Turbo"], self.cfg.value("speed", "Fast"))
        self.speed.setToolTip("Pointer and input pace")
        self.speed.currentTextChanged.connect(lambda txt: self.cfg.setValue("speed", txt))
        line.addWidget(self.input_mode)
        line.addWidget(self.speed)
        center.addLayout(line)
        middle = box(row=True, space=11)
        self.pages = QStackedWidget()
        self.home = QWidget()
        choose = box(self.home, space=8, pad=0)
        self.apps = QListWidget()
        self.apps.setAccessibleName("Available apps. Click to connect.")
        self.apps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.apps.itemClicked.connect(self.choose_app)
        self.apps.itemActivated.connect(self.choose_app)
        choose.addWidget(self.apps, 1)
        quick = box(row=True, space=6)
        quick.addWidget(label("Open", MUTED))
        for name in ("Calculator", "Notepad", "Paint"):
            quick.addWidget(button(name, lambda _, n=name: self.launch(n.lower()), "suggest"))
        quick.addStretch()
        quick.addWidget(button("Pick next window", self.pick_foreground, "suggest"))
        choose.addLayout(quick)
        self.pages.addWidget(self.home)
        self.view = Preview()
        self.view.pick.connect(self.mark)
        self.pages.addWidget(self.view)
        self.welcome = surface("well")
        hero = box(self.welcome, space=6, pad=16)
        self.large_pet = Buddy(self.name, 146)
        self.large_pet.set_motion(self.motion)
        hero.addStretch()
        hero.addWidget(self.large_pet, 0, Qt.AlignCenter)
        title = label("What can I help with?", "font-weight:700;color:#1C3152;font-size:22px;")
        hero.addWidget(title, 0, Qt.AlignCenter)
        self.welcome_text = label("Speak or type to start. No screen is being captured.", MUTED, True)
        self.welcome_text.setAlignment(Qt.AlignCenter)
        hero.addWidget(self.welcome_text)
        hero.addSpacing(6)
        self.start_view = button("  Follow screen", self.enable_follow, "primary", "window")
        hero.addWidget(self.start_view, 0, Qt.AlignCenter)
        hero.addStretch()
        self.pages.addWidget(self.welcome)
        middle.addWidget(self.pages, 1)
        panel = surface("well")
        panel.setFixedWidth(253)
        rhs = box(panel, pad=13, space=9)
        self.stage = label("Ready", BOLD)
        rhs.addWidget(self.stage)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setFrameStyle(0)
        self.details.setAccessibleName("Kite response")
        rhs.addWidget(self.details, 1)
        self.yes = button("Allow plan", self.approve, "primary")
        self.no = button("Cancel", self.cancel_action, "danger")
        rhs.addWidget(self.yes)
        rhs.addWidget(self.no)
        self.speedinfo = label("", MUTED, True)
        rhs.addWidget(self.speedinfo)
        self.fps = label("", MUTED, True)
        rhs.addWidget(self.fps)
        middle.addWidget(panel)
        center.addLayout(middle, 1)
        self.note = label("", MUTED, True)
        center.addWidget(self.note)
        talk = box(row=True, space=10)
        self.mic = button(
            "  Listen", self.listen, "primary", "mic", "Continuous English commands · Ctrl+Space"
        )
        self.mic.setMinimumWidth(118)
        self.mic.setMinimumHeight(40)
        talk.addWidget(self.mic)
        self.level = QProgressBar()
        self.level.setFixedSize(66, 7)
        self.level.setTextVisible(False)
        self.level.setRange(0, 100)
        self.level.setStyleSheet(
            "QProgressBar{border:0;background:#DDE5F4;border-radius:3px} QProgressBar::chunk{background:#0FAA82;border-radius:3px}"
        )
        self.level.setValue(0)
        talk.addWidget(self.level)
        self.heard = label(
            "Click Listen once. Speak normally and pause between commands.",
            "font-size:14px;color:#32486B",
            True,
        )
        self.heard.setMaximumHeight(47)
        self.heard.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        talk.addWidget(self.heard, 1)
        self.edit_last = button(
            "Edit words",
            self.correct_words,
            "suggest",
            tip="Edit the last transcript without speaking again",
        )
        talk.addWidget(self.edit_last)
        self.edit_last.hide()
        main.addLayout(talk)
        bar = surface()
        entry = box(bar, row=True, pad=(14, 8, 10, 8), space=10)
        self.entry = QLineEdit()
        from PySide6.QtGui import QColor, QPalette

        palette = self.entry.palette()
        palette.setColor(QPalette.PlaceholderText, QColor("#637690"))
        self.entry.setPalette(palette)
        self.entry.setPlaceholderText("Type a request or ask about your window…")
        self.entry.setClearButtonEnabled(True)
        self.entry.setMaxLength(720)
        self.entry.setAccessibleName("Instruction")
        self.entry.returnPressed.connect(self.submit)
        entry.addWidget(self.entry, 1)
        self.send = button("  Run", self.submit, "primary", "send", "Run typed command")
        self.send.setMinimumHeight(40)
        entry.addWidget(self.send)
        main.addWidget(bar)
        deck = box(row=True, space=6)
        self.suggest = []
        for i in range(3):
            b = button("", lambda _, j=i: self.example(j), "suggest")
            deck.addWidget(b)
            self.suggest.append(b)
        deck.addStretch()
        main.addLayout(deck)

    def refresh(self):
        if self.target:
            return
        self.apps.clear()
        self.catalog = win.windows()
        for title, t in self.catalog:
            proc = win.process_name(t)
            if not proc:
                continue
            row = QListWidgetItem(glyph("window"), f"{self.apps.count() + 1}    {title[:78]}")
            row.setData(Qt.UserRole, (title, t))
            row.setToolTip(title + "  ·  " + proc)
            self.apps.addItem(row)
        if self.apps.count() == 0:
            row = QListWidgetItem("Open a window, then click Refresh.")
            row.setFlags(Qt.NoItemFlags)
            self.apps.addItem(row)
        self.caption.setText("Pin an app" if self.listing_apps else "Follow screen")
        self.note.setText(
            "A click shares that window with Kite on this PC. Use F8 to disconnect and stop listening."
        )
        self.examples(["What do you see?", "Open Calculator", "Can you hear me?"])

    def examples(self, items):
        for b, s in zip(self.suggest, items, strict=False):
            b.setText(s)

    def example(self, index):
        self.command(self.suggest[index].text())

    def set_state(self, heading, text=None):
        self.stage.setText(heading)
        if text is not None:
            self.details.setPlainText(text)
        self.mini.set_status(text or heading)
        self.update_mood()

    def update_mood(self):
        mood = (
            "speaking"
            if self.talking
            else "thinking"
            if self.phase in ("planning", "acting", "launching")
            else "listening"
            if self.mic_ready
            else "ready"
            if self.target
            else "paused"
        )
        for b in (self.buddy, self.mini.buddy, self.large_pet):
            if b.mood != mood:
                b.mood = mood
                b.update()

    def update_controls(self):
        linked = self.target is not None
        idle = self.phase == "idle"
        self.back.setVisible(True)
        self.back.setText("  Pin window" if self.follow and not self.listing_apps else "  Follow screen")
        self.reload.setVisible(self.listing_apps)
        if not linked and not self.listing_apps:
            self.caption.setText("Following screen" if self.shared else "Follow screen")
            self.note.setText(
                "Listen follows the front app. Screen questions use a local snapshot of your active display. F8 stops both."
            )
            self.welcome_text.setText(
                "Switch to any normal app. You can also ask me to read the screen."
                if self.shared
                else "Speak or type to start. No screen is being captured."
            )
            self.start_view.setVisible(not self.shared)
        self.numbers.setVisible(linked)
        self.halt.setEnabled(True)
        self.apps.setEnabled(idle)
        self.mic.setText("  Pause mic" if self.voice.listening else "  Listen")
        self.mic.setIcon(glyph("mic", "#056A51" if self.voice.listening else "#FFFFFF"))
        change(self.mic, "live" if self.voice.listening else "primary")
        change(self.mini.audio, "live" if self.voice.listening else "")
        self.speaker.setIcon(glyph("audio" if self.replies else "muted"))
        self.speaker.setToolTip("Spoken replies on" if self.replies else "Spoken replies off")
        self.yes.setVisible(self.phase == "review")
        self.no.setVisible(not idle)
        self.send.setText("  Run" if idle else "  Replace")
        self.input_mode.setEnabled(idle)
        self.speed.setEnabled(idle)
        self.numbers.setEnabled(idle)
        self.view.setEnabled(idle)
        self.level.setVisible(self.voice.listening)
        self.pages.setCurrentIndex(1 if linked else 0 if self.listing_apps else 2)
        if self.feed:
            self.feed.busy = not idle
        self.update_mood()

    def options(self):
        dlg = Options(self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.name = dlg.name
        self.motion = dlg.motion.isChecked()
        restart = self.voice.listening
        chosen_native = dlg.output.currentIndex() == 1
        chosen_replies = dlg.output.currentIndex() != 2
        if self.voice.native != chosen_native or self.replies != chosen_replies:
            self.mute()
        self.voice.native = chosen_native
        self.voice.hold_only = bool(dlg.capture_mode.currentIndex())
        self.voice.custom = dlg.vocabulary.text().strip()
        self.replies = chosen_replies
        self.dev = dlg.devices.currentData()
        self.pause_ms = (450, 670, 1100)[dlg.pause.currentIndex()]
        self.headphones = dlg.headphones.isChecked()
        self.review_all = dlg.review.isChecked()
        self.light = dlg.vision.currentIndex() == 1
        self.brain.controls_only = dlg.vision.currentIndex() == 2
        if self.light or self.brain.controls_only:
            self.brain.release()
        for key, val in [
            ("mascot", self.name),
            ("motion", self.motion),
            ("pause", self.pause_ms),
            ("headphones", self.headphones),
            ("review", self.review_all),
            ("light", self.light),
            ("native", self.voice.native),
            ("hold_only", self.voice.hold_only),
            ("words", self.voice.custom),
            ("replies", self.replies),
            ("direct_only", self.brain.controls_only),
        ]:
            self.cfg.setValue(key, val)
        for b in (self.buddy, self.mini.buddy, self.large_pet):
            b.name = self.name
            b.set_motion(self.motion)
            b.update()
        self.setWindowIcon(icon(self.name))
        if restart:
            self.mute()
            self.listen()
        self.update_controls()

    def toggle_sound(self):
        self.replies = not self.replies
        self.cfg.setValue("replies", self.replies)
        if not self.replies:
            self.voice.silence()
        self.update_controls()

    def compact(self):
        if not self.mini.isVisible():
            work = self.screen().availableGeometry()
            self.mini.move(work.right() - self.mini.width() - 14, work.bottom() - self.mini.height() - 14)
            self.mini.show()
        if self.feed:
            self.feed.compact = True
        self.hide()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.mini.hide()
        if self.feed:
            self.feed.compact = False

    def arm(self):
        if getattr(self, "armed", False) and not self.stop.is_set():
            return
        self.stop = threading.Event()
        self.armed = True
        current = self.stop
        win.run_thread(win.watch_stop, current, lambda: self.receive.emit(-1, -1, "stop", current))

    def toggle_pin(self):
        if self.listing_apps or not self.follow:
            self.enable_follow()
        else:
            self.shared = False
            self.follow = False
            self.listing_apps = True
            self.change_target()
            self.set_state(
                "Pin one window", "Kite will only see this window until you turn Follow screen back on."
            )

    def enable_follow(self):
        self.follow = True
        self.shared = True
        self.listing_apps = False
        self.arm()
        self.last_foreground = None
        self.track_now(force=True)
        self.update_controls()
        if not self.target:
            self.set_state(
                "Following screen",
                "Switch to the app you want to control, ask what’s on screen, or say “Open Calculator”.",
            )

    def track_now(self, force=False):
        if not self.follow or not self.shared or self.phase != "idle" or self.stop.is_set():
            return
        now = time.monotonic()
        if not force and (now < self.next_focus_check or now < self.ignore_switch_until):
            return
        self.next_focus_check = now + 0.18
        current = gui.GetForegroundWindow()
        if current == self.last_foreground and not force:
            return
        self.last_foreground = current
        if self.target and current in (self.target.hwnd, int(self.winId()), int(self.mini.winId())):
            return
        try:
            choice = screen.foreground(self.target)
        except Exception:
            choice = None
        if choice:
            title, t = choice
            if self.target != t:
                self.connect_app(title, t, automatic=True)
            return
        if self.target:
            self.change_target()
            self.set_state(
                "Following screen",
                "Switch to an app with visible controls. Screen questions are still available.",
            )

    def choose_app(self, item):
        pair = item.data(Qt.UserRole)
        if pair and not self.target:
            self.connect_app(*pair)

    def pick_foreground(self):
        """Use the active non-Kite window or wait for an explicit switch, once."""
        self.follow = False
        self.listing_apps = True
        self.change_target()
        self.arm()
        self.phase = "picking"
        self.pick_deadline = time.monotonic() + 12
        self.set_state(
            "Switch to an app",
            "Bring the window you want to the front within 12 seconds. I'll stay with it until you switch targets.",
        )
        self.update_controls()
        self.check_foreground()

    def check_foreground(self):
        if self.phase != "picking" or self.stop.is_set():
            return
        current = gui.GetForegroundWindow()
        if current and current not in (int(self.winId()), int(self.mini.winId())):
            match = next(((title, t) for title, t in win.windows() if t.hwnd == current), None)
            if match:
                self.connect_app(*match)
                return
        if time.monotonic() > self.pick_deadline:
            self.cancel_action(False)
            self.set_state("No window selected", "Try “Use window one” or say the name of the window.")
        else:
            QTimer.singleShot(180, self.check_foreground)

    def change_target(self):
        self.speech_queue.clear()
        self.voice.set_context("")
        self.cancel_action(False)
        self.epoch += 1
        if self.feed:
            self.feed.stop.set()
        self.target = self.frame = self.feed = self.driver = None
        self.view.clear()
        self.pointer.clear()
        self.refresh()
        self.update_controls()
        self.set_state(
            "Choose an app", "Click a window or say its name. The previous preview has stopped."
        )

    def connect_app(self, title, t, automatic=False):
        keep_feedback = automatic and time.monotonic() < self.window_feedback_until
        if not keep_feedback:
            self.cancel_action(False)
        try:
            win.allowed(t)
        except Exception as ex:
            self.set_state(
                "Unavailable", str(ex) if isinstance(ex, Halt) else "Refresh the list and try again."
            )
            self.refresh()
            return
        if self.feed:
            self.feed.stop.set()
        self.arm()
        self.epoch += 1
        epoch = self.epoch
        self.target = t
        self.shared = True
        self.listing_apps = False
        if not automatic:
            self.ignore_switch_until = time.monotonic() + 1.0
        self.driver = Driver(t)
        self.frame = None
        self.frame_no = 0
        self.view.clear()
        if native.app_name(t) == "Codex":
            title = "Codex"
        self.caption.setText(
            ("Live  ·  " if self.follow else "Pinned  ·  ")
            + title[:36]
            + ("…" if len(title) > 36 else "")
        )
        self.caption.setToolTip(title)
        self.feed = win.Feed(
            t, threading.Event(), lambda reason: self.receive.emit(epoch, 0, "lost", reason)
        )
        win.run_thread(self.feed.run)
        app = win.process_name(t).lower()
        term = "youtube" if native.youtube(t) else (native.app_name(t) or app).casefold()
        self.voice.set_context(term)
        if native.app_name(t) == "Codex":
            self.examples(["Minimize Codex", "Show numbers", "What do you see?"])
        elif native.youtube(t):
            self.examples(["Exit YouTube full screen", "Show numbers", "What do you see?"])
        elif app in ("calculator", "calculatorapp"):
            self.examples(["Calculate 7 plus 5", "Click Clear", "What is on screen?"])
        elif app == "notepad":
            self.examples(['Type "Hello from Kite"', "What do you see?", "Show numbers"])
        else:
            self.examples(["Show numbers", "Scroll down", "What do you see?"])
        if not keep_feedback:
            self.set_state(
                "Following screen" if self.follow else "Pinned",
                "The preview follows your active app. Ask “What do you see?” for the whole display, or say which control to click."
                if self.follow
                else "Only the pinned window is shared. Use Follow screen to switch automatically.",
            )
        self.mode_changed()
        self.update_controls()

    def mode_changed(self, *_):
        if not self.target:
            return
        self.note.setText(
            (
                "Live app preview · Whole display for screen questions · F8 stops capture and voice."
                if self.follow
                else "Pinned window only · No access to other windows · F8 stops capture and voice."
            )
            if self.input_mode.currentIndex() == 0
            else "System mouse takes over your pointer and types at the caret. Every plan requires review. F8 stops."
        )

    def launch(self, key, rest=""):
        self.cancel_action(False)
        if self.target:
            self.change_target()
        self.arm()
        self.phase = "launching"
        self.launch_key = key
        self.set_state("Opening app", apps.LABELS[key])
        self.update_controls()
        cancel, stop = self.cancel, self.stop
        self.job("launch", lambda: apps.find(key, cancel, stop, rest))

    def job(self, tag, fn):
        e, n = self.epoch, self.turn

        def execute():
            try:
                data = fn()
                kind = tag
            except InterruptedError:
                return
            except Halt as ex:
                kind = "error"
                data = str(ex)
            except Exception:
                kind = "error"
                if os.environ.get("KITE_DEBUG"):
                    traceback.print_exc()
                data = {
                    "plan": "Could not interpret that request. Try a control name or Show numbers.",
                    "acted": "The app did not confirm the action. Check it before repeating.",
                    "launch": "Could not open that app. Select it from the window list.",
                    "numbers": "Could not read those controls.",
                }.get(tag, "Window unavailable.")
            try:
                self.receive.emit(e, n, kind, data)
            except RuntimeError:
                pass

        win.run_thread(execute)

    def notify(self):
        e, n = self.epoch, self.turn
        return lambda kind, value: self.receive.emit(e, n, kind, value)

    def say(self, text):
        if self.replies and text and not self.closed:
            self.voice.speak(text)

    def cancel_action(self, announce=True):
        if announce:
            self.speech_queue.clear()
        self.cancel.set()
        self.turn += 1
        self.cancel = threading.Event()
        self.phase = "idle"
        self.pending = None
        self.pending_window = None
        self.window_feedback_until = 0.0
        self.view.steps = []
        self.view.aim = None
        self.pointer.clear()
        self.view.update()
        self.voice.silence()
        self.update_controls()
        if announce:
            self.set_state(
                "Cancelled", "No more steps will run. Anything already done remains in the app."
            )

    def stop_all(self, *_):
        if self.correction_active and self.editor:
            self.editor.reject()
        self.shared = False
        self.follow = True
        self.listing_apps = False
        self.last_foreground = None
        self.stop.set()
        self.armed = False
        self.mute()
        self.change_target()
        self.brain.release()
        self.entry.clear()
        self.counter.clear()
        self.last_action = ""
        self.input_mode.setCurrentIndex(0)
        self.set_state("Stopped", "Microphone, preview and control are off.")
        if not self.isVisible():
            self.restore()

    def submit(self):
        self.speech_queue.clear()
        command = self.entry.text().strip()
        if command:
            self.entry.clear()
            self.command(command)

    def correct_words(self):
        """Edit a recognized request without replacing the user's unsent draft."""
        if not self.last_heard or self.correction_active:
            return
        self.cancel_action(False)
        self.speech_queue.clear()
        self.correction_active = True
        dlg = QDialog(self)
        dlg.setWindowTitle("Edit voice command")
        dlg.setMinimumWidth(504)
        col = box(dlg, space=12, pad=18)
        col.addWidget(label("Check the words, then run the command.", BOLD))
        request = QLineEdit(self.last_heard)
        request.setMaxLength(720)
        request.setStyleSheet(
            "border:1px solid #C7D4E5;border-radius:8px;padding:10px;color:#1E3354;background:white;"
        )
        request.setAccessibleName("Corrected command")
        col.addWidget(request)
        if self.alternate:
            alt = self.alternate
            col.addWidget(button("Use “" + alt[:52] + "”", lambda: request.setText(alt)))
        line = box(row=True)
        line.addStretch()
        line.addWidget(button("Cancel", dlg.reject, "flat"))
        go = button("Run command", dlg.accept, "primary")
        go.setDefault(True)
        line.addWidget(go)
        col.addLayout(line)
        request.selectAll()
        prior = self.stop
        self.editor = dlg
        accepted = dlg.exec() == QDialog.Accepted
        self.editor = None
        self.correction_active = False
        if accepted and request.text().strip() and (prior is not self.stop or not prior.is_set()):
            self.command(request.text().strip())

    def labels(self):
        if self.view.marks:
            self.view.marks = []
            self.view.update()
            change(self.numbers, "flat")
            return
        if not self.target:
            return
        self.phase = "planning"
        self.update_controls()
        t = self.target
        self.job("numbers", lambda: access.numbered(access.controls(t)))

    def mark(self, pt):
        if self.phase != "idle" or not self.target or not self.frame:
            return
        self.cancel_action(False)
        self.started = time.perf_counter()
        self.request = "Click the selected position"
        self.confident = True
        self.active_voice = False
        ref = self.frame
        target = self.target
        self.phase = "planning"
        self.update_controls()

        def plan():
            pair = access.target_at([(n, None) for n in access.controls(target)], pt)
            step = (
                Step("click", node=pair[0])
                if pair and pair[0].role != "document"
                else Step("click", point=pt)
            )
            return (
                Plan([step], review=True, source="Preview").check(),
                ref,
                target.verify(),
                gui.GetWindowText(target.hwnd),
            )

        self.job("plan", plan)

    def command(self, raw, from_voice=False, confident=True):
        if self.closed:
            return
        q = strip_request(raw)
        key = norm(q)
        if not key and not raw.strip():
            return
        if key in ("stop listening", "mute microphone", "pause listening", "pause mic"):
            self.cancel_action(False)
            self.mute()
            self.set_state("Microphone off", "Select Listen to start again.")
            return
        if key in ("stop", "stop everything", "disconnect", "stop kite", "stop all"):
            self.stop_all()
            return
        if key in ("cancel", "cancel action", "cancel that", "never mind", "nevermind", "wait", "no"):
            self.cancel_action()
            return
        if key in ("mute", "be quiet", "mute replies", "stop talking"):
            if self.replies:
                self.toggle_sound()
            return
        if key in ("unmute", "speak", "talk to me", "enable replies"):
            if not self.replies:
                self.toggle_sound()
            self.say("Spoken replies are on.")
            return
        if self.phase == "review" and key in (
            "allow plan",
            "approve",
            "go ahead",
            "do it",
            "allow once",
            "confirm",
        ):
            if confident and (self.pending_window or not self.input_mode.currentIndex()):
                self.approve()
            elif self.input_mode.currentIndex():
                self.set_state("Review required", "Click Allow plan to use your physical mouse.")
            return
        self.cancel_action(False)
        self.active_voice = from_voice
        self.confident = confident
        self.started = time.perf_counter()
        self.request = q
        self.last_interaction = time.monotonic()
        control = window_intent.parse_window(raw)
        if control and confident:
            self.request_window_action(control)
            return
        if window_intent.needs_window_clarification(raw):
            self.ask_to_repeat(raw)
            return
        if key in (
            "follow screen",
            "follow my screen",
            "watch my screen",
            "follow my apps",
            "follow active window",
            "follow me",
            "unpin window",
            "unpin",
        ):
            self.enable_follow()
            return
        if key in ("pin window", "pin a window", "pin an app", "pin app"):
            if self.follow:
                self.toggle_pin()
            self.restore()
            return
        if key in (
            "can you hear me",
            "hear me",
            "hear me now",
            "can you hear me now",
            "are you listening",
            "are you there",
            "test microphone",
            "test mic",
            "test my mic",
            "microphone check",
            "mic check",
            "hello",
            "hi",
            "hello kite",
            "hi kite",
            "how are you",
            "say hello",
            "say hi",
            "are you working",
            "testing",
            "test",
        ):
            msg = (
                "Yes, I can hear you. What would you like to do?"
                if from_voice
                else (
                    "The microphone is listening."
                    if self.mic_ready
                    else "I'm here. Select Listen for voice commands."
                )
            )
            self.complete("Ready", msg, msg)
            return
        if key in (
            "help",
            "what can you do",
            "how do i use this",
            "what do you do",
            "how does this work",
            "why select a window",
            "why do i have to select a window",
            "select a window",
            "select a window first",
            "choose a window",
            "which window",
            "choose window",
        ):
            msg = "No selection is required. Click Listen and I’ll follow the front app. Ask “What do you see?” for the active display, or say “Open Calculator”."
            self.complete("Window help", msg, msg)
            return
        if key in (
            "use this window",
            "use the current window",
            "use the active window",
            "use my current window",
            "use current window",
            "use active window",
            "select this window",
            "select current window",
            "select the active window",
            "use this app",
            "use the next window",
            "choose next window",
        ):
            self.pick_foreground()
            return
        number = re.fullmatch(
            r"(?:(?:choose|select|use|open|switch to|connect to) )?(?:window|app)(?: number)? (\d+|[a-z]+)",
            key,
        )
        if number:
            from .intent import NUMBERS

            value = number[1]
            idx = NUMBERS.index(value) if value in NUMBERS else int(value) if value.isdigit() else 0
            if 0 < idx <= self.apps.count():
                item = self.apps.item(idx - 1).data(Qt.UserRole)
                if (
                    item
                    and gui.IsWindow(item[1].hwnd)
                    and gui.GetWindowText(item[1].hwnd)[:110] == item[0]
                ):
                    self.connect_app(*item)
                    if from_voice:
                        self.say("Connected.")
                    return
            self.change_target()
            self.complete(
                "Choose again",
                "I refreshed the window numbers. Choose one from this list.",
                "Choose a number from the window list.",
            )
            return
        if (
            not self.target
            and re.fullmatch(r"(?:calculate|compute|what is|what s) [a-z\d ]+", key)
            and re.search(r"\b(plus|minus|times|divided by|multiplied by|divide by)\b", key)
        ):
            self.launch("calculator", q)
            return
        if key in ("mini mode", "minimize kite", "minimize kite live", "hide kite", "compact mode"):
            self.compact()
            return
        if key in ("show kite", "show controls", "expand kite", "restore kite", "maximize kite"):
            self.restore()
            return
        if key in (
            "change window",
            "switch window",
            "switch app",
            "choose app",
            "show apps",
            "list windows",
            "show windows",
            "show me my windows",
            "list apps",
        ):
            self.follow = False
            self.shared = False
            self.listing_apps = True
            self.change_target()
            self.restore()
            return
        if key in ("show numbers", "number controls", "hide numbers", "show labels", "hide labels"):
            if self.follow:
                self.enable_follow()
            if not self.target:
                self.set_state("Choose an app", "Choose a window first.")
                return
            if key.startswith("hide"):
                self.view.marks = []
                self.view.update()
                return
            if not self.isVisible():
                self.restore()
            if not self.view.marks:
                self.labels()
            return
        launch = open_request(raw)
        if launch and confident:
            self.launch(*launch)
            return
        if (
            not self.target
            and re.match(r"^(open|launch|start|bring up|pull up)\b", key)
            and re.search(r"\b(calcu\w*|cal\w*lator)\b", key)
        ):
            self.entry.setText("Open Calculator")
            self.complete(
                "Did you mean Calculator?",
                f"I heard “{raw}”. Say “Calculator” or press Run to open it.",
                "Did you mean Calculator? Say Calculator to open it.",
            )
            return
        swap = re.fullmatch(
            r"(?:switch to|use|show me|open|go to|select window|connect to|select)\s+(.+)", q, re.I
        )
        if swap and confident:
            keyword = norm(swap[1]).removeprefix("the ").removesuffix(" window")
            keyword = {
                "google chrome": "chrome",
                "microsoft edge": "msedge",
                "visual studio code": "code",
                "file explorer": "explorer",
            }.get(keyword, keyword)
            hits = [
                (title, t)
                for title, t in win.windows()
                if keyword and (keyword in norm(win.process_name(t)) or keyword in norm(title))
            ]
            if len(hits) == 1:
                self.connect_app(*hits[0])
                return
            if len(hits) > 1:
                self.set_state("Pick a window", "Several windows match. Click the one you want.")
                return
        if from_voice and not window_intent.explicit_action(q) and not screen.wants_display(q):
            from .intent import is_question

            if not is_question(q) and key not in win.KEYS:
                self.ask_to_repeat(raw)
                return
        if self.follow:
            self.enable_follow()
            if screen.wants_display(q) and not (
                self.target
                and win.process_name(self.target).lower() in ("calculator", "calculatorapp")
                and re.search(r"\b(result|number|total)\b", key)
            ):
                self.phase = "planning"
                self.update_controls()
                self.set_state("Reading screen", "Looking at the active display locally…")
                notify = self.notify()
                cancel = self.cancel
                coords = screen.display_bounds(self.target)
                self.job(
                    "screen",
                    lambda: screen.answer(
                        self.brain, q, coords, cancel, lambda text: notify("status", text)
                    ),
                )
                return
        if not self.target or not self.feed:
            message = f"I heard “{raw}”. Say “Use window one”, “Use this window”, or “Open Calculator”."
            self.set_state("Choose by voice", message)
            if from_voice:
                self.say("I heard " + raw[:65] + ". Name the app or say use this window.")
            return
        self.phase = "planning"
        self.set_state("Finding controls…", q)
        self.update_controls()
        notify = self.notify()
        t = self.target
        feed = self.feed
        cancel = self.cancel
        marks = self.view.marks

        def build():
            bounds = t.verify()
            title = gui.GetWindowText(t.hwnd)
            frame = feed.frame()
            plan = planner.build(t, q, frame, self.brain, lambda v: notify("status", v), cancel, marks)
            return plan, frame, bounds, title

        self.job("plan", build)

    def ask_to_repeat(self, raw):
        self.speech_queue.clear()
        hint = window_intent.hint(raw)
        if self.active_voice and self.last_heard:
            self.complete(
                "Check the words",
                f"I heard “{raw}”. No action taken.\n\nChoose Edit words to fix it without repeating yourself.\n\n{hint}",
            )
        else:
            self.complete("Please repeat", f"I heard “{raw}”. No action taken.\n\n{hint}")

    def request_window_action(self, control):
        """Bind an explicit app command once. Never infer it from screenshot contents."""
        self.arm()
        self.view.marks = []
        self.view.steps = []
        self.phase = "window"
        self.set_state("Checking window", control.label)
        self.update_controls()
        pinned = not self.follow
        tracked = self.target
        if not tracked and not control.app and not pinned:
            choice = screen.foreground()
            if choice:
                tracked = choice[1]

        def bind():
            target = native.pick(control, tracked, pinned)
            return control, target

        self.job("window_bound", bind)

    def run_window_action(self):
        if not self.pending_window or self.stop.is_set():
            return
        control, target = self.pending_window
        self.pending_window = None
        cancel = self.cancel
        stop = self.stop
        self.phase = "window"
        self.set_state("Working…", control.label)
        self.update_controls()
        owners = (int(self.winId()), int(self.mini.winId()))
        self.job("window_done", lambda: native.execute(control, target, cancel, stop, owners))

    def finish_window_action(self, message, success):
        # The requested resize/minimize can intentionally invalidate a preview.
        # Reattach after the native result, without erasing it or sending another input.
        if self.target and (not native.valid(self.target, False) or self.feed.stop.is_set()):
            self.epoch += 1
            self.feed.stop.set()
            self.target = self.frame = self.feed = self.driver = None
            self.view.clear()
            self.pointer.clear()
        self.last_foreground = None
        self.window_feedback_until = time.monotonic() + 6
        self.complete(
            "Window updated" if success else "Window status",
            message,
            message if self.active_voice else "",
        )

    def propose(self, plan, frame, bounds, title):
        if plan.answer:
            self.complete("Answer", plan.answer, plan.answer)
            return
        self.pending = (plan, frame, bounds, title)
        self.report = [str(i + 1) + ".  " + s.describe() for i, s in enumerate(plan.steps)]
        self.view.marks = []
        change(self.numbers, "flat")
        if (
            plan.review
            or self.review_all
            or self.input_mode.currentIndex()
            or not self.confident
            or any(
                s.kind == "click" and s.node and s.node.role in ("link", "menu", "item", "combo")
                for s in plan.steps
            )
        ):
            self.phase = "review"
            self.expire = time.monotonic() + 45
            self.view.load(frame)
            self.view.steps = plan.steps
            self.view.update()
            self.set_state(
                "Review plan",
                "\n".join(self.report)
                + "\n\n"
                + (
                    "Click Allow plan to use the real mouse."
                    if self.input_mode.currentIndex()
                    else "Say “allow plan” or “cancel”."
                ),
            )
            if not self.isVisible() or not self.isActiveWindow():
                self.restore()
            self.update_controls()
            if self.input_mode.currentIndex():
                self.say("This would use your mouse. Check the target before allowing it.")
            elif self.review_all:
                self.say("Review is on. Say allow plan or cancel.")
            else:
                self.say("Please confirm the highlighted action, or say cancel.")
        else:
            self.approve()

    def approve(self):
        if self.pending_window:
            if self.phase == "review" and time.monotonic() <= self.expire:
                self.run_window_action()
            else:
                self.cancel_action()
            return
        if not self.pending or not self.target or self.stop.is_set():
            return
        if self.phase == "review" and time.monotonic() > self.expire:
            self.cancel_action()
            return
        plan, frame, bounds, title = self.pending
        if gui.GetWindowText(self.target.hwnd) != title:
            self.cancel_action(False)
            self.set_state("Window changed", "Please check the target before trying again.")
            return
        self.voice.silence()
        self.view.steps = []
        self.phase = "acting"
        self.update_controls()
        self.timestamps = []
        self.set_state("Working…", "\n".join(self.report))
        driver = self.driver
        stop = self.stop
        cancel = self.cancel
        note = self.notify()
        pace = self.speed.currentText()
        physical = bool(self.input_mode.currentIndex())
        handles = [int(self.winId()), int(self.mini.winId())]
        if physical:
            try:
                gui.SetForegroundWindow(self.target.hwnd)
            except Exception:
                pass

        def do():
            if physical:
                until = time.monotonic() + 1
                while gui.GetForegroundWindow() != driver.target.hwnd:
                    if time.monotonic() > until:
                        raise Halt("Activate the selected app before using System mouse.")
                    if cancel.wait(0.01):
                        raise InterruptedError
            result = driver.execute(plan, frame, bounds, stop, cancel, note, pace, physical, handles)
            if plan.source == "Calculator":
                display = next(
                    (n.label for n in access.controls(driver.target) if n.uid == "CalculatorResults"), ""
                )
                if display:
                    result.feedback = display
                    result.observed = True
            return result

        self.job("acted", do)

    def complete(self, heading, text, reply=""):
        self.phase = "idle"
        self.pending = None
        self.pending_window = None
        self.view.steps = []
        self.update_controls()
        self.set_state(heading, text)
        if reply:
            self.say(reply)
        if self.light and not self.brain.active:
            self.brain.release()

    def on_event(self, epoch, turn, kind, value):
        if self.closed:
            return
        if kind == "stop":
            if self.stop is value:
                self.stop_all()
            return
        if self.epoch != epoch or self.stop.is_set():
            return
        if kind == "lost":
            if self.phase == "window":
                return
            if time.monotonic() < self.window_feedback_until and self.target:
                self.epoch += 1
                self.feed.stop.set()
                self.target = self.frame = self.feed = self.driver = None
                self.view.clear()
                self.last_foreground = None
                self.update_controls()
                return
            self.change_target()
            if self.follow:
                self.set_state(
                    "Following screen", "The last window is no longer visible. Switch apps to continue."
                )
            else:
                self.set_state("Disconnected", value)
            return
        if self.turn != turn or self.cancel.is_set():
            return
        if kind == "window_bound":
            self.pending_window = value
            if self.review_all:
                self.phase = "review"
                self.expire = time.monotonic() + 45
                self.set_state(
                    "Confirm window action", value[0].label + "?\n\nSay “allow plan” or “cancel”."
                )
                self.update_controls()
                if self.active_voice:
                    self.say("Review is on. Confirm or cancel this window action.")
            else:
                self.run_window_action()
            return
        if kind == "window_done":
            self.last_action = f"Window action  ·  {time.perf_counter() - self.started:.2f} s"
            self.metrics()
            self.finish_window_action(value.text, value.changed)
            return
        if kind == "launch":
            title, t, rest = value
            try:
                if not apps.is_app(self.launch_key, t):
                    raise Halt("The selected app changed.")
                apps.activate(t)
            except (Halt, OSError):
                self.complete("App unavailable", "That window changed while opening. Please try again.")
                return
            # Windows posts the foreground transition to the other UI thread.
            # Poll without freezing Qt or attempting to take focus a second time.
            until = time.monotonic() + 1.2

            def settle():
                if (
                    self.closed
                    or self.stop.is_set()
                    or self.cancel.is_set()
                    or (epoch, turn) != (self.epoch, self.turn)
                ):
                    return
                if gui.GetForegroundWindow() != t.hwnd and time.monotonic() < until:
                    QTimer.singleShot(32, settle)
                else:
                    self.on_event(epoch, turn, "activated", value)

            QTimer.singleShot(20, settle)
            return
        if kind == "activated":
            title, t, rest = value
            key = self.launch_key
            try:
                if not apps.is_app(key, t):
                    raise Halt("The selected app changed. No input was sent.")
                foreground = gui.GetForegroundWindow() == t.hwnd and native.valid(t, False)
                self.connect_app(title, t)
            except (Halt, OSError):
                self.complete("App unavailable", "That window changed while opening. Please try again.")
                return
            if self.target != t:
                return
            if not foreground:
                self.set_state(
                    "App found", f"{apps.LABELS[key]} is open. Windows kept the current window in front."
                )
                self.speech_queue.clear()
                return
            self.set_state("Connected", f"{apps.LABELS[key]} is open and in front.")
            if rest:
                epoch = self.epoch
                turn = self.turn

                def resume():
                    if (
                        self.epoch == epoch
                        and self.turn == turn
                        and self.target == t
                        and gui.GetForegroundWindow() == t.hwnd
                    ):
                        self.command(rest, self.active_voice)

                QTimer.singleShot(360, resume)
            elif self.active_voice and not self.speech_queue:
                self.say(f"{apps.LABELS[key]} is open.")
        if kind == "screen":
            self.complete("Screen answer", value, value)
            return
        if kind == "status":
            self.set_state(value, self.request)
        if kind == "numbers":
            self.view.marks = value
            self.view.update()
            self.phase = "idle"
            self.update_controls()
            if value:
                change(self.numbers, "live")
            self.set_state(
                "Numbered controls",
                f"{len(value)} controls. Say “click number three” or click a spot in the preview."
                if value
                else "No accessible controls. Try the preview with System mouse.",
            )
        if kind == "plan":
            self.propose(*value)
        if kind == "moving":
            i, step, delay = value
            self.stage.setText(f"Step {i + 1} of {len(self.report)}")
            if step.pos and not self.input_mode.currentIndex():
                self.view.aim = step.pos
                self.mark_until = time.monotonic() + 0.58
                try:
                    self.pointer.mark(self.target, step.pos, delay)
                except Exception:
                    self.pointer.clear()
        if kind == "sent":
            i, s, when = value
            self.timestamps.append(when)
            if s.kind == "click":
                self.counter.append(when)
            self.report[i] = "✓  " + s.describe()
            self.details.setPlainText("\n".join(self.report))
        if kind == "acted":
            elapsed = max(0.001, time.perf_counter() - self.started)
            self.last_action = f"{value.count} actions  ·  {elapsed:.2f} s"
            self.metrics()
            answer = (
                value.feedback
                if value.feedback.startswith("Display")
                else ("Done." if value.observed else "Please check the result.")
            )
            self.complete(
                "Complete" if value.observed else "Check result",
                value.feedback + "\n\n" + "\n".join(self.report),
                answer if self.active_voice or answer != "Done." else "",
            )
        if kind == "error":
            self.speech_queue.clear()
            if self.phase == "window":
                self.finish_window_action(value, False)
                return
            self.complete("Paused", value, value if self.active_voice else "")

    def tick(self):
        if self.speech_queue and self.phase == "idle" and not self.closed:
            deadline, epoch, text = self.speech_queue.popleft()
            if (
                self.target
                and self.epoch == epoch
                and time.monotonic() < deadline
                and self.mic_ready
                and not self.stop.is_set()
            ):
                self.command(text, True)
            else:
                self.speech_queue.clear()
                self.heard.setText("Please repeat the last command. Its window or timing changed.")
        if self.closed:
            return
        if self.phase == "review" and time.monotonic() > self.expire:
            self.cancel_action()
        self.track_now()
        if not self.feed:
            return
        latest = self.feed.latest
        if latest and latest[0] != self.frame_no and self.phase != "review":
            self.frame_no, self.frame, _ = latest
            if self.isVisible() and not self.isMinimized():
                self.view.load(self.frame)
        if self.view.aim and time.monotonic() > self.mark_until:
            self.view.aim = None
            self.view.update()

    def metrics(self):
        now = time.monotonic()
        while self.counter and now - self.counter[0] > 60:
            self.counter.popleft()
        if (
            self.voice.proc
            and not self.voice.listening
            and not self.talking
            and now - self.voice.last_use > 45
        ):
            self.voice.stop()
        if (
            self.brain.pid
            and not self.brain.active
            and (now - self.brain.last > 90 or self.light or self.brain.controls_only)
        ):
            self.brain.release()
        ram, private = memory_mb(
            os.getpid(), self.brain.pid, self.voice.proc.pid if self.voice.proc else None
        )
        self.memory.setText(
            "On device    ·    "
            + (f"{ram / 1024:.1f} GiB" if ram >= 1024 else f"{round(ram)} MiB")
            + " RAM"
        )
        self.memory.setToolTip(
            f"App and model processes • {ram:g} MiB resident • {private:g} MiB private commit. Excludes GPU memory."
        )
        self.speedinfo.setText(self.last_action)
        self.fps.setText(
            (f"{self.feed.fps:.0f} fps   ·   " if self.feed else "")
            + f"{len(self.counter)} clicks in last 60s"
        )

    def listen(self):
        if self.voice.listening:
            self.mute()
            return
        self.arm()
        self.utterance = 0
        if self.follow:
            self.enable_follow()
        self.voice.listen(self.dev, self.pause_ms, not self.headphones, self.replies)
        self.heard.setText("Warming up English speech…")
        self.update_controls()

    def mute(self):
        self.speech_queue.clear()
        self.voice.stop()
        self.talking = False
        self.mic_ready = False
        self.fragment = ""
        self.f9_available = False
        self.last_heard = self.alternate = ""
        self.edit_last.hide()
        self.heard.setToolTip("")
        self.level.setValue(0)
        self.buddy.level = 0
        self.mini.buddy.level = 0
        self.heard.setText("Mic off. Click Listen once to start continuous English commands.")
        self.update_controls()

    def on_audio(self, serial, kind, value):
        if self.closed or self.voice.serial != serial:
            return
        if self.correction_active and kind in ("partial", "final", "start", "decoding", "noise"):
            return
        if kind == "voice_error":
            self.heard.setText(value)
        if kind == "speaking":
            self.talking = value
            self.update_mood()
            if self.mic_ready and not self.headphones and not self.heard.text().startswith("Heard"):
                if value:
                    self.heard.setText("Speaking · Mic still on")
                elif self.heard.text() == "Speaking · Mic still on":
                    self.heard.setText("Listening…")
        if kind == "loading":
            self.heard.setText(value)
        if kind == "open":
            self.mic_ready = True
            self.heard.setText("Listening in English. The first command may take a moment.")
            channels = f" · {value[2]} ch" if len(value) > 2 else ""
            self.mic.setToolTip(f"{value[0]} · {value[1]} Hz{channels}. Click to pause.")
            self.update_mood()
        if kind == "shortcut":
            self.f9_available = bool(value)
            if self.f9_available:
                self.heard.setText(
                    "Hold F9 while speaking, then release."
                    if self.voice.hold_only
                    else "Listening hands-free · Hold F9 for a longer command."
                )
                self.mic.setToolTip(self.mic.toolTip() + " F9 holds a phrase together.")
        if kind == "primed" and self.mic_ready and self.utterance == 0:
            self.heard.setText(
                "Hold F9 while speaking, then release."
                if self.voice.hold_only
                else "Listening hands-free · Say “Open Google Chrome”"
            )
        if kind == "start":
            self.utterance = value
            self.heard.setText("Hearing you…")
            self.voice.silence()
        if kind == "level":
            self.level.setValue(round(value * 100))
            self.buddy.level = value
            self.mini.buddy.level = value
        if kind == "noise":
            self.heard.setText("Listening…")
        if kind == "overlong":
            self.heard.setText("Please break that into shorter commands. Nothing was run.")
        if kind == "drop":
            self.heard.setText(value)
        if kind == "decoding":
            self.heard.setText("Checking the full sentence…")
        if kind == "fault":
            self.mute()
            self.heard.setText(value)
        if kind in ("partial", "final"):
            token, text, certain, duration = value[:4]
            if kind == "partial":
                if text and token == self.utterance:
                    self.heard.setText(text + " …")
                return
            if not text:
                self.heard.setText("Listening…")
                return
            if norm(strip_request(text)) in (
                "stop",
                "stop listening",
                "cancel",
                "stop kite",
                "stop all",
                "wait",
                "disconnect",
            ):
                self.fragment = ""
                self.speech_queue.clear()
                self.command(text, True, certain)
                return
            if self.fragment and time.monotonic() < self.fragment_time + 5:
                text = self.fragment + " " + text
                certain = certain and self.fragment_certain
            self.fragment = ""
            from .utterance import can_join

            if continuation(text) or can_join(text):
                self.fragment = text.rstrip(" ,.?!")
                self.fragment_time = time.monotonic()
                self.fragment_certain = certain
                self.heard.setText(self.fragment + " …")
                return
            self.heard.setText("Heard  ·  " + text)
            self.heard.setToolTip(f"English · {duration * 1000:.0f} ms decode")
            self.last_heard = text
            self.alternate = value[4] if len(value) > 4 else ""
            self.edit_last.show()
            if norm(text) in (
                "thanks",
                "thank you",
                "okay",
                "hi",
                "hello",
                "hello kite",
                "hey kite",
                "kite",
            ):
                self.say("I’m here.")
                return
            safe_open = open_request(text)
            if self.alternate and not safe_open:
                self.cancel_action(False)
                self.speech_queue.clear()
                self.complete(
                    "Two possible readings",
                    f"I heard “{text}”.\n\nDid you mean “{self.alternate}”? Open Edit words to choose. Nothing ran.",
                )
                return
            if safe_open and not safe_open[1]:
                certain = True
            if not certain and norm(text) not in ("stop", "stop listening", "cancel"):
                self.cancel_action(False)
                self.speech_queue.clear()
                self.set_state(
                    "Please repeat",
                    f"I heard “{text}”. No action taken. Use Edit words to correct the command.",
                )

                return
            # Multiple complete sentences can be decoded together on cold starts.
            # Keep their order and bind them to the target. Don't queue confirmations.
            if self.phase in ("launching", "acting", "planning", "window") or (
                self.speech_queue and self.phase == "idle"
            ):
                if len(self.speech_queue) >= 3 or norm(text) in (
                    "confirm",
                    "approve",
                    "allow plan",
                    "go ahead",
                    "do it",
                    "allow once",
                ):
                    self.heard.setText("Please wait for this task to finish and repeat that.")
                    return
                epoch = self.epoch + int(self.phase == "launching")
                self.speech_queue.append((time.monotonic() + 9, epoch, text))
                self.heard.setText("Queued  ·  " + text)
                return
            if self.phase == "review":
                self.speech_queue.clear()
            self.command(text, True, certain)

    def shutdown(self):
        if self.closed:
            return
        self.closed = True
        self.stop.set()
        self.cancel.set()
        if self.feed:
            self.feed.stop.set()
        self.voice.stop()
        self.brain.release(True)
        self.pointer.clear()
        self.mini.hide()
        self.cfg.sync()

    def closeEvent(self, e):
        self.shutdown()
        e.accept()
        QApplication.quit()

"""Desktop mode tests use a local in-memory frame. They never read the test user's desktop."""

import time
from types import SimpleNamespace

import pytest
from PIL import Image

from kite import screen, windows
from kite.app import Live, QApplication, Qt


@pytest.fixture
def panel(monkeypatch):
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(windows, "windows", lambda: [])
    monkeypatch.setattr(windows, "watch_stop", lambda *a: None)
    monkeypatch.setattr(screen, "foreground", lambda t: None)
    monkeypatch.setattr(screen, "display_bounds", lambda t: (0, 0, 300, 200))
    w = Live()
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.replies = False
    w.brain.controls_only = False
    w.show()
    qt.processEvents()
    yield w
    w.shutdown()
    w.hide()


@pytest.mark.parametrize(
    "q",
    [
        "Can you see my screen?",
        "What is on my desktop?",
        "What do you see?",
        "Tell me what is on my screen",
        "Describe my screen",
        "what am I looking at?",
    ],
)
def test_question_scope(q):
    assert screen.wants_display(q)


@pytest.mark.parametrize(
    "q", ["Type the word screen", "Click Show desktop", "Press tab", "Open Calculator"]
)
def test_input_is_not_a_monitor_question(q):
    assert not screen.wants_display(q)


def test_monitor_question_without_target(panel, monkeypatch):
    w = panel
    assert w.follow and not w.shared and not w.target and w.pages.currentWidget() == w.welcome
    calls = []

    def image(bounds):
        calls.append(bounds)
        return Image.new("RGB", (300, 200), "green")

    monkeypatch.setattr(screen, "snapshot", image)
    monkeypatch.setattr(
        w.brain,
        "ask",
        lambda notify, cancel, instruction, request, image, *args: (
            "green" if image.getpixel((20, 20)) == (0, 128, 0) else "other"
        ),
    )
    w.command("What do you see?")
    until = time.monotonic() + 1
    while time.monotonic() < until and w.phase != "idle":
        QApplication.processEvents()
    assert w.details.toPlainText() == "green"
    assert calls == [(0, 0, 300, 200)]
    w.stop_all()
    assert not w.shared and w.stop.is_set() and not w.voice.listening


def test_listen_auto_follows_and_pin_is_optional(panel, monkeypatch):
    w = panel
    seen = []
    monkeypatch.setattr(w.voice, "listen", lambda *a: seen.append("listen"))

    def connect(name, t, automatic=False):
        seen.append((name, t.hwnd, automatic))
        w.target = t

    monkeypatch.setattr(w, "connect_app", connect)
    monkeypatch.setattr(screen, "foreground", lambda t: ("First", SimpleNamespace(hwnd=123)))
    w.listen()
    assert w.shared and seen == [("First", 123, True), "listen"]
    monkeypatch.setattr(screen, "foreground", lambda t: ("Second", SimpleNamespace(hwnd=126)))
    monkeypatch.setattr(screen.gui, "GetForegroundWindow", lambda: 126)
    w.track_now(force=True)
    assert seen[-1] == ("Second", 126, True)
    w.toggle_pin()
    assert not w.shared and not w.follow and w.listing_apps
    w.track_now(force=True)
    assert len(seen) == 3


def test_open_command_before_selection_and_low_confidence(panel, monkeypatch):
    w = panel
    actual = []
    monkeypatch.setattr(w, "launch", lambda *a: actual.append(a))
    w.on_audio(w.voice.serial, "final", (1, "Open calculator.", False, 0.2))
    assert actual == [("calculator", "")]
    w.on_audio(w.voice.serial, "final", (2, "Can you hear me?", True, 0.19))
    assert "hear you" in w.details.toPlainText()


def test_cold_start_queue_and_stop(panel, monkeypatch):
    w = panel
    seen = []
    w.mic_ready = True
    w.phase = "launching"
    for i, text in enumerate(["Calculate seven plus five", "Click clear"]):
        w.on_audio(w.voice.serial, "final", (i, text, True, 0.15))
    assert len(w.speech_queue) == 2
    w.phase = "idle"
    w.epoch += 1
    w.target = SimpleNamespace(hwnd=333)
    monkeypatch.setattr(w, "command", lambda text, *a: seen.append(text))
    w.tick()
    w.tick()
    assert seen == ["Calculate seven plus five", "Click clear"]
    w.speech_queue.append((time.monotonic() + 10, w.epoch, "Click five"))
    w.stop_all()
    assert not w.speech_queue


def test_only_requested_mic_test_no_screen(panel, monkeypatch):
    w = panel
    w.command("Can you hear me?", True)
    assert "hear you" in w.details.toPlainText()
    assert not w.shared and not w.target


@pytest.mark.parametrize(
    "phrase", ["Let's go there.", "It's coded.", "There you go.", "It's a nice video.", "Go there."]
)
def test_unclear_voice_cannot_select_a_link(phrase, panel, monkeypatch):
    w = panel

    def unexpected(*a, **kw):
        pytest.fail("unclear speech should not trigger model or action routing")

    monkeypatch.setattr(w, "job", unexpected)
    monkeypatch.setattr(w, "enable_follow", unexpected)
    w.on_audio(w.voice.serial, "final", (1, phrase, True, 0.12))
    assert w.phase == "idle"
    assert w.pending is None and w.pending_window is None
    assert w.stage.text() == "Check the words"
    assert w.edit_last.isVisible()
    assert not w.yes.isVisible()
    assert "No action taken" in w.details.toPlainText()


@pytest.mark.parametrize(
    "phrase,action,app",
    [
        ("Minimize Codex.", "minimize", "Codex"),
        ("I said minimize codecs.", "minimize", "Codex"),
        ("Exit fullscreen from YouTube.", "fullscreen", "YouTube"),
        ("Minimise Code X", "minimize", "Codex"),
    ],
)
def test_native_voice_bypasses_image_planning(panel, monkeypatch, phrase, action, app):
    from kite import native

    w = panel
    w.review_all = False
    target = SimpleNamespace(hwnd=777)
    called = []
    monkeypatch.setattr(native, "pick", lambda c, t, p: target)

    def handle(cmd, target, *args):
        called.append((cmd.action, cmd.app))
        return native.Result("Verified.", target, True, 0.03)

    monkeypatch.setattr(native, "execute", handle)

    def forbid(*args):
        pytest.fail("visual planner should not be called")

    monkeypatch.setattr(w.brain, "ask", forbid)
    w.on_audio(w.voice.serial, "final", (1, phrase, True, 0.21))
    until = time.monotonic() + 2
    while time.monotonic() < until and w.phase != "idle":
        QApplication.processEvents()
    assert called == [(action, app)]
    assert w.phase == "idle" and w.details.toPlainText() == "Verified."
    assert w.pending is None and w.pending_window is None and not w.yes.isVisible()


def test_review_every_plan_stays_opt_in(panel, monkeypatch):
    from kite import native

    w = panel
    w.review_all = True
    calls = []
    monkeypatch.setattr(native, "pick", lambda *a: SimpleNamespace(hwnd=42))
    monkeypatch.setattr(native, "execute", lambda *a: calls.append(a))
    w.command("Minimize Codex")
    until = time.monotonic() + 1
    while time.monotonic() < until and w.phase != "review":
        QApplication.processEvents()
    assert w.phase == "review" and not calls
    assert "Minimize Codex" in w.details.toPlainText()
    w.cancel_action()
    assert w.pending_window is None and not calls


def test_screenshot_transcript_resolves_before_window_lookup(panel, monkeypatch):
    calls = []
    monkeypatch.setattr(panel, "launch", lambda *a: calls.append(a))
    monkeypatch.setattr(panel, "ask_to_repeat", lambda *a: pytest.fail("Recognized command was rejected"))
    panel.on_audio(panel.voice.serial, "final", (1, "Come on, open Google Chrome.", True, 0.23, ""))
    assert calls == [("chrome", "")]
    assert panel.last_heard == "Come on, open Google Chrome."
    assert panel.edit_last.isVisible()
    panel.mute()
    assert not panel.last_heard and not panel.edit_last.isVisible()


def test_edit_words_never_overwrites_draft(panel, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLineEdit

    panel.entry.setText("My unsent draft")
    calls = []
    monkeypatch.setattr(panel, "launch", lambda *a: calls.append(a))
    panel.on_audio(
        panel.voice.serial, "final", (4, "I set open Google Chrome.", False, 0.41, "Open Google Chrome")
    )
    assert not calls and panel.alternate == "Open Google Chrome"

    def correct():
        panel.editor.findChild(QLineEdit).setText("Open Chrome")
        panel.editor.accept()

    QTimer.singleShot(30, correct)
    panel.correct_words()
    assert calls == [("chrome", "")]
    assert panel.entry.text() == "My unsent draft"


def test_incomplete_launch_joins_next_phrase(panel, monkeypatch):
    calls = []
    monkeypatch.setattr(panel, "launch", lambda *a: calls.append(a))
    panel.on_audio(panel.voice.serial, "final", (3, "Come on, open Google.", True, 0.2, ""))
    assert not calls
    panel.on_audio(panel.voice.serial, "final", (4, "Chrome.", True, 0.23, ""))
    assert calls == [("chrome", "")]


def test_focus_can_settle_on_the_next_windows_message(panel, monkeypatch):
    from PySide6.QtTest import QTest

    from kite import apps

    w = panel
    target = SimpleNamespace(hwnd=7654)
    w.launch_key = "chrome"
    w.phase = "launching"
    w.active_voice = False
    w.arm()
    changes = []
    monkeypatch.setattr(apps, "is_app", lambda name, t: name == "chrome")
    monkeypatch.setattr(apps, "activate", lambda t: changes.append(t))
    monkeypatch.setattr(apps.native, "valid", lambda t, allow: True)
    monkeypatch.setattr(apps.gui, "GetForegroundWindow", lambda: 4321)
    monkeypatch.setattr(w, "connect_app", lambda title, t: setattr(w, "target", t))
    w.on_event(w.epoch, w.turn, "launch", ("Browser", target, ""))
    QTest.qWait(45)
    assert not w.target
    monkeypatch.setattr(apps.gui, "GetForegroundWindow", lambda: 7654)
    QTest.qWait(110)
    assert len(changes) == 1 and w.target == target
    assert w.stage.text() == "Connected"


def test_no_launch_after_cancel_during_focus_switch(panel, monkeypatch):
    from PySide6.QtTest import QTest

    from kite import apps

    w = panel
    w.launch_key = "chrome"
    w.phase = "launching"
    w.arm()
    t = SimpleNamespace(hwnd=51)
    monkeypatch.setattr(apps, "is_app", lambda *args: True)
    monkeypatch.setattr(apps, "activate", lambda t: False)
    monkeypatch.setattr(w, "connect_app", lambda *args: pytest.fail("stale target"))
    w.on_event(w.epoch, w.turn, "launch", ("Browser", t, "click Search"))
    w.stop_all()
    QTest.qWait(100)
    assert not w.target and w.phase == "idle"

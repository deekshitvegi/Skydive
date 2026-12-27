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

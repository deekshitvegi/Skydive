"""Render the actual Qt surface without showing any test panels on the desktop."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from kite_live import settings, win
from kite_live.preferences import Preferences
from kite_live.window import Panel


def test_mini_mode_and_voice_lifecycle(qt, monkeypatch):
    monkeypatch.setattr(win, "front", lambda previous: None)
    panel = Panel(prefs=settings.DEFAULT.copy())
    for window in (panel, panel.mini, panel.mini.bubble, panel.pointer):
        window.setAttribute(Qt.WA_DontShowOnScreen)
    session = panel.session
    calls = []

    def listen(prefs):
        calls.append("listen")
        session.voice.listening = True

    monkeypatch.setattr(session.voice, "listen", listen)
    try:
        panel.start(mini=True)
        QTest.qWait(40)
        assert not panel.isVisible() and panel.mini.isVisible()
        assert not session.voice.listening
        assert panel.mini.width() <= 135 and panel.mini.height() <= 52
        assert not panel.mini.grab().isNull()
        panel.mini.mic.click()
        assert calls == ["listen"] and session.voice.listening
        panel.mini.expand.emit()
        QTest.qWait(50)
        assert panel.isVisible() and not panel.mini.isVisible()
        assert not panel.grab().isNull()
        session.hear(session.voice.serial, "ready", "GPU")
        for i in (1, 2):
            session.hear(session.voice.serial, "speech", i)
            session.hear(session.voice.serial, "partial", (i, "Click", False, "", 0.1))
            assert not session.busy
            session.hear(session.voice.serial, "final", (i, "Cancel", True, "", 0.2))
            assert panel.result.heading == "Cancelled"
            assert session.voice.listening
        assert len(calls) == 1
        panel.view_btn.click()
        assert panel.preview.enabled
        panel.stop.click()
        assert not session.voice.listening and not panel.preview.enabled
        assert not session.busy and not session.pending
        assert not session.engine.brain.pid
        assert not panel.actions.isVisible()
        assert not panel.preview.isVisible()
    finally:
        panel.close()


def test_preferences_roundtrip_hardware_free(qt, monkeypatch):
    from kite_live import audio

    monkeypatch.setattr(audio, "inputs", lambda: [])
    prefs = dict(
        settings.DEFAULT,
        system=True,
        voice="Windows",
        pet="Mochi",
        pause=960,
        review=True,
        vision="once",
    )
    window = Preferences(None, prefs)
    try:
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        for i in range(3):
            window.nav.button(i).click()
            assert not window.grab().isNull()
        assert window.values() == prefs
    finally:
        window.close()

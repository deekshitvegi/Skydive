"""Opt-in only. Exercise the Windows device and worker, never its speech content."""

import threading
import time

import pytest

from kite_live import audio, settings, windows_audio

pytestmark = pytest.mark.microphone


def test_device_delivers_frames_on_capture_thread():
    # Force PortAudio to be loaded by a different thread, as it is when the
    # user turns on the mic after opening the output device.
    import sounddevice as sd

    sd.query_hostapis()
    seen = threading.Event()
    finished = threading.Event()
    counts = []
    errors = []

    def count_only(_block, frames, _timing, _status):
        counts.append(frames)
        if len(counts) >= 5:
            seen.set()

    def capture():
        try:
            with windows_audio.open_stream(None, count_only, finished) as (_, rate, channels):
                assert rate > 0 and channels >= 1
                assert seen.wait(2)
        except Exception as e:
            errors.append(e)

    worker = threading.Thread(target=capture, daemon=True)
    worker.start()
    worker.join(15)
    finished.set()
    assert not worker.is_alive()
    assert not errors, errors
    n = len(counts)
    assert n >= 5 and sum(counts) > 0
    time.sleep(0.08)
    assert len(counts) == n


def _zero_input_worker(options, commands, events):
    """Use the production worker. Replace the data before the mic queue with zeros."""
    import numpy as np

    original = audio.Listener.audio_callback

    def discard(self, block, frames, timing, status):
        original(self, np.zeros_like(block), frames, timing, status)

    audio.Listener.audio_callback = discard
    audio.worker(options, commands, events)


@pytest.mark.models
def test_real_listen_pause_resume_and_stop(qt, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from kite_live.window import Panel

    monkeypatch.setattr(audio, "worker", _zero_input_worker)
    panel = Panel(prefs=settings.DEFAULT.copy())
    for surface in (panel, panel.mini, panel.mini.bubble, panel.pointer):
        surface.setAttribute(Qt.WA_DontShowOnScreen)
    session = panel.session
    session.accepting = False
    events = []
    session.audio_event.connect(
        lambda n, k, v: events.append((n, k, v if k in ("fault", "ready") else None))
    )

    def wait_until(check, seconds):
        deadline = time.monotonic() + seconds
        while not check() and time.monotonic() < deadline:
            QTest.qWait(30)
            assert not any(k == "fault" for _, k, _ in events), events[-4:]
        assert check(), events[-4:]

    try:
        panel.start()
        session.reply("Voice stopped", "A previous attempt failed.")
        for i in (1, 2):
            events.clear()
            panel.listen.click()
            proc = session.voice.proc
            assert proc is not None
            wait_until(lambda: bool(session.mic), 15)
            assert panel.result.heading == "Microphone connected"
            wait_until(lambda: sum(k == "meter" for _, k, _ in events) >= 3, 4)
            if i == 1:
                wait_until(lambda: bool(session.ready), 90)
                assert session.ready in ("CPU", "GPU") and session.voice.listening
            assert not any(k in ("speech", "partial", "final", "drop") for _, k, _ in events)
            print(
                f"Start {i} passed. Audio callbacks active, {session.ready or 'stopped during warmup'}."
            )
            (panel.listen if i == 1 else panel.stop).click()
            assert not session.voice.listening and not session.mic
            wait_until(lambda: not proc.is_alive(), 5)
    finally:
        panel.close()

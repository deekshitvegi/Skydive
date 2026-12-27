"""Opt-in integration tests use only the separate, disposable PySide window."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import win32gui

from kite import access, windows
from kite.actions import Driver
from kite.intent import parse

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(
        os.environ.get("KITE_TEST_DESKTOP") != "1", reason="Opt-in disposable desktop tests"
    ),
]


@pytest.fixture
def target(tmp_path):
    import ctypes

    # This test client does not create a GUI. Use physical pixels like the target.
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    env = os.environ.copy()
    for key in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA"):
        d = tmp_path / key
        d.mkdir()
        env[key] = str(d)
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-u", str(Path(__file__).with_name("desk_target.py"))],
        env=env,
        stdout=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        line = proc.stdout.readline().decode()
        assert line.startswith("hwnd")
        t = windows.Target.make(int(line.split()[-1]))
        assert (
            t.pid == int(line.split()[1])
            and win32gui.GetWindowText(t.hwnd) == "Kite • accessibility test"
        )
        until = time.monotonic() + 5
        while time.monotonic() < until:
            try:
                controls = access.controls(t)
                if any(n.label == "Mint" for n in controls):
                    break
            except windows.Halt:
                pass
            threading.Event().wait(0.02)
        assert any(n.label == "Mint" for n in controls)
        yield proc, t
    finally:
        if proc.poll() is None:
            if "t" in locals() and win32gui.IsWindow(t.hwnd) and windows.Target.make(t.hwnd) == t:
                win32gui.PostMessage(t.hwnd, 16, 0, 0)
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(3)


def test_external_editor(target):
    proc, t = target
    before = windows.capture(t)
    nodes = access.controls(t)
    plan = parse('Click Title, type "Hello from Kite" and click Mint', nodes, before.size)
    assert plan and len(plan.steps) == 3
    sent = []

    def notify(k, v):
        if k == "sent":
            sent.append(v[1].kind)

    bounds = t.verify()
    pos = win32gui.GetCursorPos()
    result = Driver(t).execute(plan, before, bounds, threading.Event(), threading.Event(), notify, "Fast")
    assert sent == ["click", "type", "click"] and result.clicks == 2
    assert result.observed
    after = win32gui.GetCursorPos()
    win32gui.PostMessage(t.hwnd, 16, 0, 0)
    output = proc.communicate(timeout=4)[0].decode()
    assert "field Title Hello from Kite" in output and output.count("clicked Mint") == 1
    print(
        "External edit",
        json.dumps({"elapsed_ms": round(1000 * result.duration, 1), "pointer_unchanged": pos == after}),
    )


def test_cancellation_between_clicks(target):
    proc, t = target
    before = windows.capture(t)
    plan = parse("Click Mint then click Blue", access.controls(t), before.size)
    assert plan
    stop = threading.Event()

    def notify(k, v):
        if k == "sent":
            stop.set()

    with pytest.raises(windows.Halt):
        Driver(t).execute(plan, before, t.verify(), stop, threading.Event(), notify, "Turbo")
    limit = time.monotonic() + 1.5
    while time.monotonic() < limit:
        if any(x.role == "label" and x.label == "Mint" for x in access.controls(t)):
            break
        threading.Event().wait(0.015)
    win32gui.PostMessage(t.hwnd, 16, 0, 0)
    output = proc.communicate(timeout=4)[0].decode()
    assert output.count("clicked Mint") == 1 and "clicked Blue" not in output


def test_paced_clicks(target):
    proc, t = target
    driver = Driver(t)
    seq = ["Blue", "Mint", "Coral"] * 4
    nodes = access.controls(t)
    results = {}
    for speed in ("Steady", "Fast", "Turbo"):
        ref = windows.capture(t)
        started = time.perf_counter()
        plan = parse(" then ".join("click " + label for label in seq), nodes, ref.size)
        outcome = driver.execute(
            plan, ref, t.verify(), threading.Event(), threading.Event(), lambda *_: None, speed
        )
        assert outcome.clicks == len(seq)
        results[speed] = round((time.perf_counter() - started) * 1000, 1)
    win32gui.PostMessage(t.hwnd, 16, 0, 0)
    output = proc.communicate(timeout=4)[0].decode().splitlines()
    assert [line.split(" ")[1] for line in output if line.startswith("clicked ")] == seq * 3
    print("12-click timings (ms)", json.dumps(results))


def test_minimize_and_restore_external_app(target):
    from kite import native
    from kite.window_intent import parse_window

    proc, t = target
    for words, expect in [("Minimize this window", True), ("Restore this window", False)]:
        cmd = parse_window(words)
        if expect:
            result = native.execute(cmd, t, threading.Event(), threading.Event())
            assert result.changed
        else:
            # Named targets can be selected even when minimized.
            text, changed = native.control_window(t, cmd, lambda: None)
            assert changed
        assert bool(win32gui.IsIconic(t.hwnd)) == expect
    assert proc.poll() is None

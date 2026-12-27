"""Test the complete command path on a separate, locally owned Chrome profile."""

import subprocess
import time

import pytest

from kite_live import browser, settings, win
from kite_live.engine import Request
from kite_live.session import Session

pytestmark = pytest.mark.desktop


def wait_for(fn, limit=8):
    from PySide6.QtTest import QTest

    end = time.monotonic() + limit
    while time.monotonic() < end:
        if item := fn():
            return item
        QTest.qWait(38)
    raise AssertionError("Timed out waiting for the disposable Chrome profile")


@pytest.fixture
def chrome(qt, tmp_path):
    try:
        exe = win.program("chrome")
    except win.Blocked:
        pytest.skip("Google Chrome is not installed")
    tabs = []
    for i in (1, 2):
        page = tmp_path / f"fixture{i}.html"
        page.write_text(
            f"<!doctype html><title>Kite test {i}</title>"
            '<input aria-label="Practice field" placeholder="Type here" />'
            "<button onclick=\"this.textContent = 'Checked'\">Test control</button>",
            encoding="utf8",
        )
        tabs.append(page.as_uri())
    profile = tmp_path / "isolated"
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = win.const.SW_SHOWNOACTIVATE
    proc = subprocess.Popen(
        [
            str(exe),
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-extensions",
            "--disable-background-mode",
            "--force-renderer-accessibility",
            "--window-size=850,610",
            "--new-window",
            *tabs,
            "about:blank",
        ],
        startupinfo=info,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def find():
        if proc.poll() is not None:
            raise AssertionError("Chrome did not keep the separate test profile open")
        return next((w for w in win.catalog() if w.pid == proc.pid and w.matches("chrome")), None)

    w = None
    try:
        w = wait_for(find, 18)
        assert w.pid == proc.pid

        def valid():
            try:
                items = browser.snapshot(w)
                return len(items) == 3 and {browser.tab_name(x.element.CachedName) for x in items} == {
                    "Kite test 1",
                    "Kite test 2",
                    "about:blank",
                }
            except Exception:
                return False

        wait_for(valid)
        browser.select(w, "last", lambda: None)
        wait_for(lambda: browser.prepare(w).blank)
        yield w
    finally:
        if w and proc.poll() is None and win.resolve(w.hwnd) == w and proc.pid == w.pid:
            items = browser.snapshot(w)
            names = {browser.tab_name(t.element.CachedName) for t in items}
            if names and names.issubset({"Kite test 1", "Kite test 2", "about:blank", "New Tab"}):
                win.gui.PostMessage(w.hwnd, win.const.WM_CLOSE, 0, 0)
                proc.wait(timeout=8)


def test_chrome_real_tab_flow(chrome):
    s = Session(dict(settings.DEFAULT, vision="off", voice="Off"))
    s.select(chrome)
    replies = []
    s.changed.connect(lambda tag, obj: replies.append(obj) if tag == "reply" else None)

    def command(phrase):
        replies.clear()
        s.submit(Request(phrase, "voice"), chrome)
        return wait_for(lambda: replies[-1] if replies else None)

    def guard():
        pass

    try:
        before = browser.prepare(chrome)
        assert before.blank and len(before.before) == 3
        answer = command("Close this current tab on Google Chrome.")
        assert answer.heading == "Done", answer.message
        assert {x.key for x in browser.snapshot(chrome)} == before.before - {before.selected}
        with pytest.raises(win.Blocked):
            browser.close(before, guard)
        # Ambiguous speech needs a confirmation, bound to one specific selected tab.
        answer = command("Close this current bar.")
        assert answer.confirm and len(browser.snapshot(chrome)) == 2, answer.message
        browser.select(chrome, "previous", guard)
        assert command("yes").heading == "Paused"
        assert len(browser.snapshot(chrome)) == 2
        assert command("close the current chrome tab").confirm
        assert command("cancel").heading == "Cancelled"
        assert len(browser.snapshot(chrome)) == 2
        assert command("close this current bar").confirm
        assert command("yes").heading == "Done"
        assert len(browser.snapshot(chrome)) == 1
        assert command("close tab").heading == "Paused"
        assert len(browser.snapshot(chrome)) == 1
        from kite_live import automation as ui

        pointer = win.gui.GetCursorPos()
        assert command("Click the Test control button").heading == "Control activated"
        wait_for(lambda: any(n.name == "Checked" for n in ui.controls(chrome, 50000)))
        assert command("Click the Practice field and type warm sunshine").heading == "Draft verified"
        fields = [n for n in ui.controls(chrome, 50004) if n.name == "Practice field"]
        assert len(fields) == 1 and ui.interface(fields[0].el, "Value").CurrentValue == "warm sunshine"
        assert win.gui.GetCursorPos() == pointer
    finally:
        s.close()

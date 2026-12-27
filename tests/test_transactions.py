import time

import pytest

from kite_live import browser, settings, win
from kite_live import input as native_input
from kite_live.engine import Engine, Intent, Options, Plan, Reply, Request
from kite_live.session import Session


class Window:
    title = "Postcard"
    name = "Practice"
    app = "python"
    minimized = False
    foreground = True

    def check(self, *args):
        pass

    def box(self):
        return (1, 1, 600, 400)

    def matches(self, app):
        return app == self.app


def nothing(*args):
    pass


def run(engine, request, app=None, **options):
    return engine.run(
        Request(request) if isinstance(request, str) else request,
        app,
        Options(**options),
        nothing,
        nothing,
    )


def test_weak_second_reading_is_an_offer(monkeypatch):
    w = Window()
    w.app = "youtube"
    e = Engine()
    monkeypatch.setattr(win, "named", lambda *a, **kw: w)
    results = []
    monkeypatch.setattr(browser, "exit_full", lambda *a: results.append(a) or "Exited full screen.")
    result = run(
        e,
        Request("Base it full screen from YouTube.", "voice", False, "Exit full screen from YouTube."),
        w,
    )
    assert result.confirm and not results
    assert run(e, Request("yes", "voice", False), w).heading == "Cancelled"
    assert not results
    assert run(e, "yes", w).heading == "Expired"
    run(
        e,
        Request("Base it full screen from YouTube.", "voice", False, "Exit full screen from YouTube."),
        w,
    )
    assert run(e, "yes", w).heading == "Done"
    assert len(results) == 1 and results[0][0] == w
    assert run(e, "yes", w).heading == "Expired"


def test_negation_cannot_be_replaced_by_second_decode():
    e = Engine()
    r = run(e, Request("Don't open Google Chrome", "voice", False, "Open Google Chrome"))
    assert not r.confirm
    assert e.pending is None


@pytest.mark.parametrize(
    "variant", ["click the first button", "Type secret", "Confirm", "yes", "Press tab"]
)
def test_recovered_words_cannot_approve_or_type(variant):
    e = Engine()
    r = run(e, Request("Could be something", "voice", False, variant))
    assert r.heading == "Check the words"
    assert not e.pending and not e.draft


def test_switched_window_invalidates_confirmation():
    app = Window()
    e = Engine()
    asked = run(e, "Minimize this window", app, review=True)
    assert asked.confirm
    app.title = "A different page"
    with pytest.raises(win.Blocked, match="changed"):
        run(e, "yes", app)
    assert not e.pending


def test_review_ticket_has_expiration_and_cancel():
    e = Engine()
    e.pending = Plan((Intent("minimize"),), None, time.monotonic() - 1, "")
    assert run(e, "yes").heading == "Expired"
    assert run(e, "open calculator", review=True).confirm
    assert run(e, "cancel").heading == "Cancelled"
    assert run(e, "yes").heading == "Expired"


@pytest.mark.parametrize(
    "text",
    [
        "press enter",
        "press return",
        "alt f4",
        "click send and delete the note",
        "type please send it",
        "do not close the tab",
    ],
)
def test_no_keyboard_shortcut_for_submit_or_close(text):
    from kite_live.language import parse

    assert all(c.verb != "key" for c in parse(text))


@pytest.mark.parametrize("bad", ["", "a" * 1501, "\n", "x\r\ny", "hello\x00", "hello\x7f", "x\u2028y"])
def test_block_control_characters_before_looking_for_editor(bad):
    with pytest.raises(win.Blocked):
        native_input.write(None, None, bad, nothing)


def test_incomplete_instructions_are_joined_but_partial_text_never_runs(qt, monkeypatch):
    s = Session(settings.DEFAULT.copy())
    received = []
    monkeypatch.setattr(s, "submit", lambda request, *args: received.append(request))
    try:
        s.hear(0, "partial", (1, "open", True, "", 0.1))
        assert not received
        s.hear(0, "final", (1, "open", True, "", 0.15))
        assert not received
        s.hear(0, "final", (2, "Calculator.", True, "", 0.15))
        assert len(received) == 1
        from kite_live.language import parse

        assert parse(received[0].text) == [Intent("open", "calculator")]
        s.hear(0, "final", (2, "Open Google Chrome.", True, "", 0.13))
        assert len(received) == 1
    finally:
        s.close()


def test_f8_disarms_actions_and_discards_stale_messages(qt, monkeypatch):
    s = Session(settings.DEFAULT.copy())
    notes = []
    s.changed.connect(lambda *args: notes.append(args))
    try:
        old = s.epoch
        prior = s.voice.serial
        s.busy = Request("close the current tab")
        s.pending = Plan((), None, time.monotonic() + 10, "prompt")
        s.queue.append((s.busy, None, time.monotonic()))
        cancelled = s.stop_event
        monkeypatch.setattr(win, "held", lambda vk: vk == 119)
        s.poll()
        assert cancelled.is_set() and not s.queue and not s.pending and not s.busy
        assert any(k == "stop" for k, _ in notes)
        notes.clear()
        s.hear(prior, "final", (1, "Click here", True, "", 0.1))
        s.receive(old, "reply", Reply("Should not arrive", ""))
        assert not notes
    finally:
        s.close()


def test_shortcut_aliases_and_role_detection():
    assert browser.tab_name("about:blank - Memory usage - 14.8 MB") == "about:blank"
    assert browser.tab_name("Memory usage - About us") == "Memory usage - About us"
    assert settings.checked({"voice": "Q", "system": "yes", "words": "x" * 300}) == dict(
        settings.DEFAULT, words="x" * 240
    )


def test_bare_tab_never_moves_keyboard_focus(monkeypatch):
    calls = []
    monkeypatch.setattr(native_input, "navigate", lambda *a: calls.append(a[1]))
    e = Engine()
    assert run(e, Request("Tab.", "voice"), Window()).heading == "No key pressed"
    assert not calls
    assert run(e, Request("Press tab.", "voice"), Window()).heading == "Key sent"
    assert calls == ["tab"]


def test_a_brief_mouse_press_delays_input_but_never_bypasses_checks(monkeypatch):
    keys = iter([True, True, False])
    monkeypatch.setattr(win, "held", lambda k: next(keys) if k == 1 else False)
    calls = []
    native_input.ready(Window(), lambda: calls.append(1), grace=0.3)
    assert len(calls) == 3
    monkeypatch.setattr(win, "held", lambda k: k == 16)
    with pytest.raises(win.Blocked, match="Release"):
        native_input.ready(Window(), nothing, grace=0.03)
    monkeypatch.setattr(win, "held", lambda k: k == 119)
    with pytest.raises(win.Cancelled):
        native_input.ready(Window(), nothing, grace=0.3)


def test_focus_change_during_brief_press_blocks_input(monkeypatch):
    app = Window()

    def press(k):
        if k == 1:
            app.foreground = False
            return True
        return False

    monkeypatch.setattr(win, "held", press)
    with pytest.raises(win.Blocked, match="foreground"):
        native_input.ready(app, nothing, grace=0.3)

"""Exercise real third-party-process accessibility, focus, UI changes and timing."""

import multiprocessing as mp
import time

import pytest

from kite_live import automation as ui
from kite_live import perception, win
from kite_live.engine import Engine, Options, Request

pytestmark = pytest.mark.desktop


def run_form(pipe):
    from PySide6.QtWidgets import QApplication

    from tools.practice import Practice

    app = QApplication([])
    w = Practice()
    w.show()
    pipe.send(int(w.winId()))
    app.exec()


@pytest.fixture
def board(qt):
    ctx = mp.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=run_form, args=(writer,), daemon=True)
    process.start()
    w = None
    try:
        assert reader.poll(12)
        hwnd = reader.recv()
        w = win.resolve(hwnd)
        assert w and w.pid == process.pid and w.title == "Postcard"
        yield w
    finally:
        if process.is_alive() and w and win.resolve(w.hwnd) == w and w.pid == process.pid:
            win.gui.PostMessage(w.hwnd, win.const.WM_CLOSE, 0, 0)
            process.join(4)
        reader.close()
        writer.close()
        if process.is_alive():
            process.terminate()
            process.join(2)


def test_click_type_verify_and_protect_draft(board):
    def guard():
        if win.held(119):
            raise win.Cancelled()

    engine = Engine()
    opts = Options(pinned=board)
    calls = []

    def submit(text):
        return engine.run(Request(text), board, opts, guard, lambda k, v: calls.append(k))

    before = perception.capture(board)
    origin = win.gui.GetCursorPos()
    assert submit("Click Dusk").heading == "Selection changed"
    deadline = time.monotonic() + 0.7
    while time.monotonic() < deadline and not perception.change(before, perception.capture(board)):
        time.sleep(0.04)
    # Check the rendered application as well as ToggleState. A raw toggle on Qt
    # can change the check mark while leaving the rest of the app untouched.
    dusk = perception.capture(board)
    centre = (int(0.14 * dusk.width), int(0.185 * dusk.height))
    assert dusk.getpixel(centre) != before.getpixel(centre)
    assert submit("Click Note and type See you at sunset!").heading == "Draft verified"
    field = ui.field(board)
    actual = ui.interface(field.el, "Value")
    assert actual.CurrentValue == "See you at sunset!"
    assert submit("Click Sunset").heading == "Selection changed"
    assert calls.count("click") == 2
    assert win.gui.GetCursorPos() == origin
    assert submit("Type in the text box").draft
    actual.SetValue("New draft")
    with pytest.raises(win.Blocked, match="changed"):
        submit("this belongs elsewhere")
    assert actual.CurrentValue == "New draft"

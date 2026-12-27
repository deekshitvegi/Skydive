"""Native input primitives. No clipboard, shell, submit shortcut, or synthesized Enter."""

from __future__ import annotations

import ctypes as c
import math
import time
import unicodedata
from ctypes import wintypes as wt

from . import automation as ui
from . import win
from .win import Blocked


class Mouse(c.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("data", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class Keys(c.Structure):
    _fields_ = [
        ("virtual", wt.WORD),
        ("scan", wt.WORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class Payload(c.Union):
    _fields_ = [("mouse", Mouse), ("keyboard", Keys)]


class Input(c.Structure):
    _fields_ = [("kind", wt.DWORD), ("action", Payload)]


inject = win.bind(win.user, "SendInput", wt.UINT, wt.UINT, c.POINTER(Input), c.c_int)


def key(vk, up=False, scan=0):
    flags = (2 if up else 0) | (4 if scan else 0) | (1 if 33 <= vk <= 40 else 0)
    return Input(1, Payload(keyboard=Keys(vk, scan, flags, 0, 0)))


def mouse(flag, data=0):
    return Input(0, Payload(mouse=Mouse(0, 0, data, flag, 0, 0)))


def emit(*events):
    arr = (Input * len(events))(*events)
    done = inject(len(events), arr, c.sizeof(Input))
    if done != len(events):
        if done % 2 and len(events) == 2:
            inject(1, c.byref(arr[1]), c.sizeof(Input))
        raise Blocked("Windows blocked input. Verify the target and retry.")


def ready(w, guard, grace=0.0):
    deadline = time.monotonic() + grace
    while True:
        guard()
        w.check()
        if not w.foreground:
            raise Blocked("The foreground application changed. Stopped.")
        if win.held(119):
            raise win.Cancelled()
        if not any(win.held(k) for k in (1, 2, 4, 16, 17, 18, 91, 92)):
            return
        if time.monotonic() >= deadline:
            raise Blocked("Release the mouse and modifier keys first.")
        time.sleep(0.018)


def escape(w, guard):
    ready(w, guard)
    if not w.fullscreen():
        raise Blocked("The browser is not full screen.")
    emit(key(27), key(27, True))


NAV = {
    "tab": 9,
    "left": 37,
    "right": 39,
    "up": 38,
    "down": 40,
    "page up": 33,
    "page down": 34,
    "home": 36,
    "end": 35,
}


def navigate(w, name, guard):
    if name not in NAV:
        raise Blocked("Unsupported navigation key.")
    w.focus(guard)
    ready(w, guard)
    vk = NAV[name]
    emit(key(vk), key(vk, True))


def system_click(w, point, bounds, guard, travel=0.05):
    w.focus(guard)
    x, y, width, height = bounds
    if not (1 <= point[0] < width - 1 and 1 <= point[1] < height - 1):
        raise Blocked("Outside the chosen app.")
    destination = x + point[0], y + point[1]

    def check():
        ready(w, guard)
        if w.box() != bounds or win.ancestor(win.gui.WindowFromPoint(destination), 2) != w.hwnd:
            raise Blocked("The target moved or something is in front of it.")

    check()
    origin = last = win.gui.GetCursorPos()
    steps = max(1, round(travel / 0.01))
    for i in range(1, steps + 1):
        check()
        if math.dist(win.gui.GetCursorPos(), last) > 5:
            raise Blocked("You moved the mouse.")
        u = 1 - (1 - i / steps) ** 2
        last = tuple(round(a + (b - a) * u) for a, b in zip(origin, destination, strict=True))
        win.api.SetCursorPos(last)
        time.sleep(travel / steps)
    check()
    if win.gui.GetCursorPos() != destination:
        raise Blocked("The pointer moved. Nothing clicked.")
    emit(mouse(2), mouse(4))


def clean(text):
    # The empty ProseMirror paragraph exposes a line break via UI Automation.
    return unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").rstrip("\n\r")


def readable(node):
    node.validate()
    vp = ui.interface(node.el, "Value")
    if vp and not vp.CurrentIsReadOnly:
        return vp, clean(vp.CurrentValue)
    tp = ui.interface(node.el, "Text")
    if tp:
        return None, clean(tp.DocumentRange.GetText(16385))
    raise Blocked("I cannot verify the text in this field.")


def focus(w, node, guard):
    w.check()
    guard()
    if node.kind not in ("field", "document") or node.el.CurrentIsPassword:
        raise Blocked("Not an editable public field.")
    uid = ui.ident(node.el)
    if not w.foreground:
        try:
            win.gui.SetForegroundWindow(w.hwnd)
        except Exception:
            pass

    # Electron may activate the frame first and the editor on the next update.
    # Start the observation interval after each provider call, which can itself block.
    def confirmed():
        guard()
        w.check()
        node.validate()
        if not w.foreground or not node.el.CurrentHasKeyboardFocus:
            return False
        actual = ui.client().api.GetFocusedElement()
        return bool(actual) and ui.ident(actual) == uid

    if confirmed():
        return uid
    started = win.gui.GetForegroundWindow()
    for attempt in range(2):
        if win.gui.GetForegroundWindow() not in (started, w.hwnd):
            raise Blocked("The active app changed.")
        guard()
        node.el.SetFocus()
        until = time.monotonic() + 0.55
        while time.monotonic() < until:
            if confirmed():
                return uid
            time.sleep(0.024)
        if not w.foreground:
            break
    raise Blocked("I couldn’t confirm focus in the requested text box.")


def write(w, node, text, guard):
    if (
        not text
        or len(text) > 1500
        or any(ord(k) < 32 or ord(k) == 127 or k in "\u2028\u2029" for k in text)
    ):
        raise Blocked("Use a single line of draft text. Kite does not send messages.")
    uid = focus(w, node, guard)
    vp, prev = readable(node)
    if len(prev) > 12000:
        raise Blocked("That document is too long to verify.")

    def checked(grace=0.0):
        ready(w, guard, grace)
        if (
            node.el.CurrentIsPassword
            or not node.el.CurrentHasKeyboardFocus
            or ui.ident(ui.client().api.GetFocusedElement()) != uid
        ):
            raise Blocked("The input field changed. I stopped typing.")

    # Do not race the trailing edge of a normal click. The focus, identity and
    # original contents are rechecked after waiting and before the first write.
    checked(0.48)
    text = unicodedata.normalize("NFC", text)
    sep = (
        " "
        if prev and not prev[-1].isspace() and not text[0].isspace() and text[0] not in ",.!?;:"
        else ""
    )
    part = sep + text
    expected = prev + part
    if readable(node)[1] != prev:
        raise Blocked("You started typing. Your changes were left in place.")
    if vp is not None and not prev:
        # A single, scoped write. Never re-send a slow asynchronous update.
        checked()
        vp.SetValue(part)
    else:
        # Preserve existing rich text rather than replacing the entire document.
        editable = ui.interface(node.el, "Text")
        if not editable:
            raise Blocked("I can’t append safely in this field. Your existing text is intact.")
        caret = editable.DocumentRange
        u = ui.client().types
        caret.MoveEndpointByRange(
            u.TextPatternRangeEndpoint_Start, caret, u.TextPatternRangeEndpoint_End
        )
        checked()
        caret.Select()
        if readable(node)[1] != prev:
            raise Blocked("Draft changed. No text added.")
        for i in range(0, len(part), 8):
            checked()
            events = []
            raw = part[i : i + 8].encode("utf-16-le")
            for j in range(0, len(raw), 2):
                unit = int.from_bytes(raw[j : j + 2], "little")
                events.extend((key(0, False, unit), key(0, True, unit)))
            emit(*events)
            time.sleep(0.014)
    deadline = time.monotonic() + 2.45
    confirmed = None
    while time.monotonic() < deadline:
        guard()
        w.check()
        actual = readable(node)[1]
        if actual == expected:
            confirmed = confirmed or time.monotonic()
            if time.monotonic() - confirmed >= 0.12:
                return len(text)
        else:
            confirmed = None
        time.sleep(0.032)
    raise Blocked("The editor did not confirm the exact draft. I did not send or retry it.")

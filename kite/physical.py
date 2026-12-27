"""Optional, explicitly selected system pointer. Never a fallback for independent control."""

import ctypes as c
import math
from ctypes import wintypes as w

import win32api
import win32con as wc
import win32gui as g

from .windows import INT, KEYS, D, U, abort, bind, capture, check_frame, down, escape, root, safe_point


class Mouse(c.Structure):
    _fields_ = [
        ("x", w.LONG),
        ("y", w.LONG),
        ("data", D),
        ("flags", D),
        ("time", D),
        ("extra", c.c_size_t),
    ]


class Key(c.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", D), ("time", D), ("extra", c.c_size_t)]


class Part(c.Union):
    _fields_ = [("mouse", Mouse), ("key", Key)]


class Input(c.Structure):
    _fields_ = [("kind", D), ("payload", Part)]


send = bind(U, "SendInput", w.UINT, w.UINT, c.POINTER(Input), INT)
assert c.sizeof(Input) == (40 if c.sizeof(c.c_void_p) == 8 else 28)


def emit(*items):
    cnt = len(items)
    data = (Input * cnt)(*items)
    actual = send(cnt, data, c.sizeof(Input))
    if actual != cnt:
        if actual % 2 and cnt % 2 == 0:
            send(1, c.byref(data[actual]), c.sizeof(Input))
        abort("Windows blocked input. Use a normal, non-elevated app.")


def mouse(flag, data=0):
    return Input(0, Part(mouse=Mouse(0, 0, data, flag, 0, 0)))


def keyboard(vk=0, scan=0, flags=0):
    return Input(1, Part(key=Key(vk, scan, flags, 0, 0)))


def operate(t, step, reference, stop, check, pace):
    a = dict(kind=step.kind, text=step.value, key=step.value, direction=step.value)

    if a["kind"] not in ("move", "click", "scroll", "key", "type"):
        abort()
    h = t.hwnd

    def guard():
        check()
        if stop.is_set() or escape():
            abort()
        if any(down(v) for v in (1, 2, 4, 16, 17, 18, 91, 92)):
            abort("Mouse button or modifier held. Input stopped.")
        if t.verify() != rect:
            abort("The target moved. Input stopped.")
        if t.active() != focus:
            abort("The focused field changed. Input stopped.")

    rect = t.verify()
    focus = t.active()
    guard()
    pos = step.pos or ((reference.width // 2, reference.height // 2) if step.kind == "scroll" else None)
    check_frame(reference, capture(t), pos)
    guard()
    k = a["kind"]
    if pos:
        dest = safe_point(t, pos, rect)
        if root(g.WindowFromPoint(dest), 2) != h:
            abort("Another window covers that spot. Input stopped.")
        origin = g.GetCursorPos()
        last = origin
        count = max(1, round(pace / 0.009))
        for i in range(1, count + 1):
            guard()
            if math.dist(g.GetCursorPos(), last) > 6:
                abort("You moved the mouse. Input stopped.")
            progress = 0.5 - 0.5 * math.cos(i * math.pi / count)
            last = tuple(round(p + (q - p) * progress) for p, q in zip(origin, dest, strict=False))
            win32api.SetCursorPos(last)
            if stop.wait(pace / count):
                abort()
        guard()
        if g.GetCursorPos() != dest or root(g.WindowFromPoint(dest), 2) != h:
            abort("Pointer target changed. Input stopped.")
        if k == "click":
            emit(mouse(wc.MOUSEEVENTF_LEFTDOWN), mouse(wc.MOUSEEVENTF_LEFTUP))
        if k == "scroll":
            emit(mouse(wc.MOUSEEVENTF_WHEEL, 360 if a["direction"] == "up" else -360))
    elif k == "type":
        if (
            "edit" in g.GetClassName(focus).lower()
            and g.GetWindowLong(focus, wc.GWL_STYLE) & wc.ES_PASSWORD
        ):
            abort("Typing into password fields is disabled.")
        for char in a["text"]:
            guard()
            raw = char.encode("utf-16-le")
            items = []
            for i in range(0, len(raw), 2):
                unit = int.from_bytes(raw[i : i + 2], "little")
                items.extend((keyboard(scan=unit, flags=4), keyboard(scan=unit, flags=6)))
            emit(*items)
            if stop.wait(min(0.008, pace / 22)):
                abort()
    elif k == "key":
        guard()
        vk = KEYS[a["key"]]
        flag = 1 if vk >= 33 else 0
        emit(keyboard(vk, flags=flag), keyboard(vk, flags=flag | 2))

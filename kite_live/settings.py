"""Small local preferences file. Never store a transcript, window or recording."""

import ctypes as c
import json
import os
from ctypes import wintypes as wt

from .paths import DATA

PETS = ("Kite", "Mochi", "Maple", "Bean", "Pip", "Biscuit")
DEFAULT = dict(
    pet="Kite",
    voice="Kite",
    mic=None,
    words="",
    speed="Fast",
    echo=True,
    hold=False,
    pause=670,
    system=False,
    review=False,
    vision="auto",
)
PREFS = DATA / "preferences.json"


def checked(obj):
    result = DEFAULT.copy()
    if not isinstance(obj, dict):
        return result
    for key, allowed in (
        ("pet", PETS),
        ("voice", ("Kite", "Windows", "Off")),
        ("speed", ("Steady", "Fast", "Turbo")),
        ("vision", ("auto", "once", "off")),
        ("pause", (480, 670, 960, 1350)),
    ):
        if obj.get(key) in allowed:
            result[key] = obj[key]
    for key in ("echo", "hold", "system", "review"):
        if type(obj.get(key)) is bool:
            result[key] = obj[key]
    for key in ("words", "mic"):
        val = obj.get(key)
        if isinstance(val, str) and val:
            result[key] = val[:240]
    return result


def read():
    try:
        return checked(json.loads(PREFS.read_text(encoding="utf8")))
    except (OSError, ValueError):
        return DEFAULT.copy()


def save(prefs):
    tmp = PREFS.with_suffix(".tmp")
    tmp.write_text(json.dumps(checked(prefs), ensure_ascii=False), encoding="utf8")
    os.replace(tmp, PREFS)


class Counters(c.Structure):
    _fields_ = [
        ("size", wt.DWORD),
        ("faults", wt.DWORD),
        ("peak_rss", c.c_size_t),
        ("rss", c.c_size_t),
        ("other", c.c_size_t * 6),
    ]


def working_set(pid):
    if not pid:
        return 0
    kernel = c.windll.kernel32
    op = kernel.OpenProcess
    op.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    op.restype = wt.HANDLE
    h = op(0x1000, False, int(pid))
    if not h:
        return 0
    try:
        m = Counters()
        m.size = c.sizeof(m)
        ok = c.windll.psapi.GetProcessMemoryInfo(wt.HANDLE(h), c.byref(m), m.size)
        return m.rss if ok else 0
    finally:
        kernel.CloseHandle(wt.HANDLE(h))


def human(n):
    return f"{n / (1024**3):.1f} GiB" if n >= 1024**3 else f"{n / (1024**2):.0f} MiB"

"""Window-scoped Windows input and preview. No shell commands, clipboard or global key hooks."""

import ctypes as c
import os
import re
import threading
import time
from ctypes import wintypes as w
from dataclasses import dataclass

import win32api
import win32con as wc
import win32gui as g
import win32process as wp
from PIL import Image, ImageChops, ImageStat

U = c.WinDLL("user32", use_last_error=True)
G = c.WinDLL("gdi32", use_last_error=True)


def bind(d, name, ret, *args):
    fn = getattr(d, name)
    fn.argtypes = list(args)
    fn.restype = ret
    return fn


H = w.HANDLE
INT = c.c_int
D = w.DWORD
P = c.c_void_p
dcNew = bind(G, "CreateCompatibleDC", H, H)
dcDelete = bind(G, "DeleteDC", w.BOOL, H)
select = bind(G, "SelectObject", H, H, H)
dispose = bind(G, "DeleteObject", w.BOOL, H)
dib = bind(G, "CreateDIBSection", H, H, P, D, c.POINTER(P), H, D)
printWindow = bind(U, "PrintWindow", w.BOOL, H, H, w.UINT)
asyncDown = bind(U, "GetAsyncKeyState", c.c_short, INT)
isHung = bind(U, "IsHungAppWindow", w.BOOL, H)
root = bind(U, "GetAncestor", H, H, w.UINT)
getFocusInfo = bind(U, "GetGUIThreadInfo", w.BOOL, D, P)


class Info(c.Structure):
    _fields_ = [
        ("cbSize", D),
        ("flags", D),
        ("active", H),
        ("focus", H),
        ("capture", H),
        ("menu", H),
        ("move", H),
        ("caret", H),
        ("rect", w.RECT),
    ]


class Halt(Exception):
    pass


def abort(msg="Stopped. No more input will be sent."):
    raise Halt(msg)


def down(vk):
    return bool(asyncDown(vk) & 0x8000)


def escape():
    return down(wc.VK_F8) or down(wc.VK_ESCAPE)


def bounds(h):
    _, _, width, height = g.GetClientRect(h)
    return (*g.ClientToScreen(h, (0, 0)), width, height)


@dataclass(frozen=True)
class Target:
    hwnd: int
    pid: int
    tid: int
    name: str

    @classmethod
    def make(cls, h):
        t, p = wp.GetWindowThreadProcessId(h)
        return cls(h, p, t, g.GetClassName(h))

    def verify(self):
        h = self.hwnd
        if (
            not g.IsWindow(h)
            or not g.IsWindowVisible(h)
            or g.IsIconic(h)
            or not g.IsWindowEnabled(h)
            or Target.make(h) != self
            or isHung(h)
        ):
            abort("Window closed, minimized or unavailable. Choose a visible window again.")
        b = bounds(h)
        if b[2] < 80 or b[3] < 55 or b[2] * b[3] > 18000000:
            abort("Resize the window before trying again.")
        return b

    def active(self):
        if g.GetForegroundWindow() != self.hwnd:
            abort("Focus moved to another window. Input stopped.")
        f = Info()
        f.cbSize = c.sizeof(f)
        if not getFocusInfo(self.tid, c.byref(f)) or f.menu or f.move or f.capture:
            abort("An active menu or drag blocked input.")
        if not f.focus or root(f.focus, 2) != self.hwnd:
            abort("Keyboard focus is outside the selected window.")
        return f.focus


def windows():
    rows = []

    def visit(h, arg):
        try:
            if not g.IsWindowVisible(h) or g.IsIconic(h) or not g.IsWindowEnabled(h):
                return
            title = g.GetWindowText(h).strip()
            if (
                not title
                or g.GetWindow(h, wc.GW_OWNER)
                or g.GetClassName(h)
                in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow")
            ):
                return
            t = Target.make(h)
            if t.pid == os.getpid():
                return
            cloaked = D()
            if (
                c.windll.dwmapi.DwmGetWindowAttribute(w.HWND(h), 14, c.byref(cloaked), 4) == 0
                and cloaked.value
            ):
                return
            t.verify()
            rows.append((title[:110], t))
        except Exception:
            pass

    g.EnumWindows(visit, None)
    return rows


def capture(t):
    import struct

    _, _, width, height = t.verify()
    # PW_CLIENTONLY | PW_RENDERFULLCONTENT. Never fall back to a desktop crop.
    header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = P()
    mem = dcNew(None)
    bitmap = old = None
    try:
        bitmap = dib(mem, header, 0, c.byref(bits), None, 0)
        if not bitmap or not bits:
            abort("Could not create a private window preview.")
        old = select(mem, bitmap)
        if not printWindow(t.hwnd, mem, 3):
            abort("This app does not allow a window preview.")
        G.GdiFlush()
        frame = Image.frombytes(
            "RGB", (width, height), c.string_at(bits, width * height * 4), "raw", "BGRX"
        )
    finally:
        if old:
            select(mem, old)
        if bitmap:
            dispose(bitmap)
        if mem:
            dcDelete(mem)
    if t.verify()[2:] != frame.size:
        abort("Window resized. Start the preview again.")
    return frame


def blank(frame):
    return (
        max(high - low for low, high in frame.resize((110, 76), Image.Resampling.NEAREST).getextrema())
        < 5
    )


def check_frame(before, after, point=None):
    if before.size != after.size or blank(after):
        abort("The window changed or was hidden. Check the preview and retry.")

    def delta(a, b):
        return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3

    if (
        delta(
            before.resize((180, 112), Image.Resampling.BILINEAR),
            after.resize((180, 112), Image.Resampling.BILINEAR),
        )
        > 3.8
    ):
        abort("The window changed since the proposal. Please try again.")
    if point:
        x, y = point
        rect = (x - 30, y - 18, x + 30, y + 18)
        if delta(before.crop(rect), after.crop(rect)) > 10:
            abort("The click target changed. Please try again.")


KEYS = {
    "tab": 9,
    "left": 37,
    "up": 38,
    "right": 39,
    "down": 40,
    "home": 36,
    "end": 35,
    "page up": 33,
    "page down": 34,
}
RISK = re.compile(
    r"\b(?:password|passcode|sign in|2fa|log in|one.time code|credit card|pay now|buy now|place order|send money|delete|uninstall|transfer funds|submit payment|publish|post now|confirm purchase)\b",
    re.IGNORECASE,
)

# No command text is ever interpreted as a path or executable name.
SAFE_APPS = {"notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe"}


def launch_known(key):
    import subprocess

    system = c.create_unicode_buffer(512)
    if not c.windll.kernel32.GetSystemDirectoryW(system, len(system)):
        abort("Can't find the Windows system directory.")
    exe = os.path.join(system.value, SAFE_APPS[key])
    subprocess.Popen([exe], cwd=system.value)


def process_name(t):
    import win32con

    try:
        if t.name == "ApplicationFrameWindow":
            core = g.FindWindowEx(t.hwnd, 0, "Windows.UI.Core.CoreWindow", None)
            if core:
                t = Target.make(core)
        proc = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, t.pid)
        try:
            buf = c.create_unicode_buffer(4096)
            size = D(len(buf))
            if c.windll.kernel32.QueryFullProcessImageNameW(H(int(proc)), 0, buf, c.byref(size)):
                return os.path.splitext(os.path.basename(buf.value))[0]
        finally:
            proc.Close()
    except Exception:
        pass
    return ""


def allowed(t):
    name = process_name(t).casefold()
    if not name or name in {
        "cmd",
        "pwsh",
        "powershell",
        "windowsterminal",
        "regedit",
        "consent",
        "credentialuibroker",
        "keepass",
        "bitwarden",
        "1password",
        "conhost",
        "taskmgr",
        "mintty",
    }:
        abort("Use a normal document or app window. Terminals and security tools are excluded.")
    if t.name in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        abort("Terminal control is disabled.")
    return t.verify()


def safe_point(t, point, rect=None):
    left, top, width, height = rect or t.verify()
    x, y = point
    if not (1 <= x < width - 1 and 1 <= y < height - 1):
        abort("The proposed target is outside the app.")
    return (left + int(x), top + int(y))


def run_thread(fn, *args):
    th = threading.Thread(target=fn, args=args, daemon=True)
    th.start()
    return th


def watch_stop(stop, notify):
    # F8 is only registered during an active user-started session.
    reg = U.RegisterHotKey(None, 57, 0x4000, wc.VK_F8)
    try:
        msg = w.MSG()
        while not stop.wait(0.012):
            if down(wc.VK_F8) or (reg and U.PeekMessageW(c.byref(msg), None, 0x312, 0x312, 1)):
                stop.set()
                notify()
                break
    finally:
        if reg:
            U.UnregisterHotKey(None, 57)


class Feed:
    """One latest frame, even if inference and rendering are busy. No video is written."""

    def __init__(self, target, stop, fault):
        self.target = target
        self.stop = stop
        self.fault = fault
        self.seq = 0
        self.latest = None
        self.fps = 0.0
        self.busy = False
        self.compact = False

    def run(self):
        count = 0
        then = time.monotonic()
        try:
            while not self.stop.is_set():
                start = time.monotonic()
                im = capture(self.target)
                if blank(im):
                    abort("This window is blank or does not allow capture. Try a different app.")
                if self.stop.is_set():
                    return
                self.seq += 1
                self.latest = (self.seq, im, time.monotonic())
                count += 1
                elapsed = time.monotonic() - then
                if elapsed >= 1:
                    self.fps = count / elapsed
                    count = 0
                    then = time.monotonic()
                hz = 24 if self.busy else (6 if self.compact else 15)
                if im.width * im.height > 4500000:
                    hz = min(hz, 12)
                self.stop.wait(max(0.003, 1 / hz - (time.monotonic() - start)))
        except Exception as e:
            if not self.stop.is_set():
                self.stop.set()
                self.fault(str(e) if isinstance(e, Halt) else "This window is unavailable.")
        finally:
            self.latest = None

    def frame(self, max_age=0.14):
        if self.stop.is_set():
            abort()
        latest = self.latest
        if latest and time.monotonic() - latest[2] < max_age:
            return latest[1]
        return capture(self.target)

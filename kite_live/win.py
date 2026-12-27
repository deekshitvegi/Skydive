"""Windows identity, display coordinates and verified application activation."""

from __future__ import annotations

import ctypes as c
import os
import re
import subprocess
import time
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

import win32api as api
import win32con as const
import win32gui as gui
import win32process as proc


class Blocked(Exception):
    """A request could not be verified and must stop."""


class Cancelled(Exception):
    pass


user = c.WinDLL("user32", use_last_error=True)


def bind(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype = result
    f.argtypes = args
    return f


get_key = bind(user, "GetAsyncKeyState", c.c_short, c.c_int)
ancestor = bind(user, "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
hung = bind(user, "IsHungAppWindow", wt.BOOL, wt.HWND)


def held(key):
    return bool(get_key(key) & 0x8000)


def limited_process(pid):
    handle = api.OpenProcess(const.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    try:
        text = c.create_unicode_buffer(4096)
        length = wt.DWORD(len(text))
        if not c.windll.kernel32.QueryFullProcessImageNameW(
            wt.HANDLE(int(handle)), 0, text, c.byref(length)
        ):
            return "", ""
        path = Path(text.value)
        pack = c.create_unicode_buffer(300)
        n = wt.DWORD(len(pack))
        code = c.windll.kernel32.GetPackageFamilyName(wt.HANDLE(int(handle)), c.byref(n), pack)
        return path.stem.lower(), (pack.value if code == 0 else "").lower()
    finally:
        handle.Close()


LAUNCHERS = {
    "chrome": r"Google\Chrome\Application\chrome.exe",
    "edge": r"Microsoft\Edge\Application\msedge.exe",
    "firefox": r"Mozilla Firefox\firefox.exe",
}
BROWSERS = {"chrome", "edge", "firefox", "brave", "vivaldi", "opera"}
APP = {
    "msedge": "edge",
    "mspaint": "paint",
    "calculatorapp": "calculator",
    "explorer": "explorer",
    "code": "vscode",
}
CAPTIONS = {
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
    "codex": "Codex",
    "chatgpt": "ChatGPT",
    "vscode": "Visual Studio Code",
    "youtube": "YouTube",
    "explorer": "File Explorer",
}


def pretty(name):
    return CAPTIONS.get(name, name.title())


def app_id(exe, package, title, cls):
    if exe == "chatgpt" and package.startswith("openai.codex_"):
        return "codex"
    app = APP.get(exe, exe)
    if app == "explorer" and cls not in ("CabinetWClass", "ExploreWClass"):
        return ""
    if exe in (
        "pwsh",
        "powershell",
        "cmd",
        "windowsterminal",
        "consent",
        "taskmgr",
        "credentialuibroker",
        "bitwarden",
        "regedit",
        "keepass",
        "keepassxc",
        "1password",
        "conhost",
        "logonui",
        "mstsc",
    ):
        return ""
    if cls in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        return ""
    return app


def regular_chrome(title):
    return bool(re.search(r"(?:^| [–—-] )Google Chrome(?:\s+[–—-]\s+[^–—]+)?$", title.strip(), re.I))


def youtube_title(title):
    return bool(re.search(r"(?:^|[-–—|]\s*)(?:\(\d+\)\s*)?youtube(?:\s*[-–—|]|$)", title, re.I))


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    thread: int
    cls: str
    app: str

    @property
    def title(self):
        return gui.GetWindowText(self.hwnd).strip()

    @property
    def name(self):
        if self.app == "chrome" and not regular_chrome(self.title) and youtube_title(self.title):
            return "YouTube"
        if self.app in ("python", "pythonw", "javaw") and re.fullmatch(r"[\w .-]{1,38}", self.title):
            return self.title
        return pretty(self.app)

    @property
    def minimized(self):
        return bool(gui.IsIconic(self.hwnd))

    @property
    def foreground(self):
        return gui.GetForegroundWindow() == self.hwnd

    def matches(self, requested):
        if not requested:
            return True
        if requested == "youtube":
            return self.app in BROWSERS and youtube_title(self.title)
        if requested == "chrome":
            return self.app == "chrome" and regular_chrome(self.title)
        if requested == "edge":
            return self.app == "edge" and "microsoft edge" in self.title.lower()
        return requested == self.app

    def check(self, visible=True):
        h = self.hwnd
        if (
            not gui.IsWindow(h)
            or not gui.IsWindowVisible(h)
            or not gui.IsWindowEnabled(h)
            or tuple(proc.GetWindowThreadProcessId(h)) != (self.thread, self.pid)
            or gui.GetClassName(h) != self.cls
            or hung(h)
        ):
            raise Blocked("The target window is no longer available.")
        if visible and self.minimized:
            raise Blocked(f"{self.name} is minimized.")

    def box(self):
        self.check()
        x, y = gui.ClientToScreen(self.hwnd, (0, 0))
        _, _, w, h = gui.GetClientRect(self.hwnd)
        if w < 36 or h < 36 or w * h > 24000000:
            raise Blocked("The window does not have a usable view.")
        return x, y, w, h

    def fullscreen(self):
        x, y, w, h = self.box()
        monitor = api.GetMonitorInfo(api.MonitorFromWindow(self.hwnd, 2))["Monitor"]
        style = gui.GetWindowLong(self.hwnd, const.GWL_STYLE)
        return style & const.WS_CAPTION != const.WS_CAPTION and all(
            abs(a - b) <= 4 for a, b in zip(monitor, (x, y, x + w, y + h), strict=True)
        )

    def focus(self, guard):
        self.check(False)
        guard()
        if self.minimized:
            gui.ShowWindow(self.hwnd, const.SW_RESTORE)
        if not self.foreground:
            try:
                gui.SetForegroundWindow(self.hwnd)
            except Exception:
                pass
        until = time.monotonic() + 1.1
        while not self.foreground or self.minimized:
            guard()
            if time.monotonic() > until:
                raise Blocked(f"{self.name} is open. Bring it to the front to continue.")
            time.sleep(0.018)
        self.check()

    def state(self, verb, guard):
        self.check(False)

        def read():
            if self.minimized:
                return "minimize"
            return (
                "maximize"
                if gui.GetWindowPlacement(self.hwnd)[1] == const.SW_SHOWMAXIMIZED
                else "restore"
            )

        command = {
            "minimize": const.SC_MINIMIZE,
            "restore": const.SC_RESTORE,
            "maximize": const.SC_MAXIMIZE,
        }[verb]
        initial = read()
        if initial != verb:
            guard()
            gui.PostMessage(self.hwnd, const.WM_SYSCOMMAND, command, 0)
        deadline = time.monotonic() + 1.9
        while time.monotonic() < deadline:
            guard()
            self.check(False)
            state = read()
            if state == verb or (verb == "restore" and initial == "minimize" and state != "minimize"):
                return f"{self.name} {verb}d."
            time.sleep(0.02)
        raise Blocked(f"Could not confirm that {self.name} changed state.")


def resolve(h, include_min=False):
    try:
        if not h or not gui.IsWindowVisible(h) or (not include_min and gui.IsIconic(h)):
            return
        if not gui.GetWindowText(h) or gui.GetWindow(h, const.GW_OWNER):
            return
        cls = gui.GetClassName(h)
        if cls in ("Progman", "WorkerW", "Windows.UI.Core.CoreWindow", "Shell_TrayWnd"):
            return
        cloaked = wt.DWORD()
        if (
            c.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(h), 14, c.byref(cloaked), 4) == 0
            and cloaked.value
        ):
            return
        thread, pid = proc.GetWindowThreadProcessId(h)
        if pid == os.getpid():
            return
        child = (
            gui.FindWindowEx(h, 0, "Windows.UI.Core.CoreWindow", None)
            if cls == "ApplicationFrameWindow"
            else 0
        )
        actual_pid = proc.GetWindowThreadProcessId(child)[1] if child else pid
        exe, package = limited_process(actual_pid)
        if not exe or (exe in ("python", "pythonw") and gui.GetWindowText(h) in ("Kite Live", "Kite")):
            return
        app = app_id(exe, package, gui.GetWindowText(h), cls)
        if not app:
            return
        w = Window(h, pid, thread, cls, app)
        w.check(not include_min)
        return w
    except Exception:
        return None


def catalog(include_min=False):
    windows = []

    def visit(h, _):
        if item := resolve(h, include_min):
            windows.append(item)

    gui.EnumWindows(visit, None)
    return windows


def front(previous=None):
    h = gui.GetForegroundWindow()
    if h and proc.GetWindowThreadProcessId(h)[1] != os.getpid():
        return resolve(h)
    if previous and (w := resolve(previous.hwnd)) == previous:
        return w
    return next(iter(catalog()), None)


def named(app, previous=None, include_min=False, pin=None):
    if pin:
        if not pin.matches(app):
            raise Blocked(f"Kite is pinned to {pin.name}. Turn on Follow to switch apps.")
        pin.check(not include_min)
        return pin
    if not app:
        found = front(previous)
        if not found:
            raise Blocked("Bring the app you want to use to the front.")
        return found
    candidates = [w for w in catalog(include_min) if w.matches(app)]
    if not candidates:
        return None
    for w in candidates:
        if w.foreground:
            return w
    if previous in candidates:
        return previous
    visible = [w for w in candidates if not w.minimized]
    if len(visible) == 1:
        return visible[0]
    if len(candidates) == 1:
        return candidates[0]
    raise Blocked(f"More than one {pretty(app)} window is open. Bring the right one forward.")


def program(key):
    if key in LAUNCHERS:
        for env in (
            "ProgramW6432",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "LOCALAPPDATA",
        ):
            if root := os.environ.get(env):
                p = Path(root) / LAUNCHERS[key]
                if p.is_absolute() and p.is_file():
                    return p
    system = Path(os.environ["SystemRoot"])
    fixed = {
        "calculator": system / "System32/calc.exe",
        "notepad": system / "System32/notepad.exe",
        "paint": system / "System32/mspaint.exe",
        "explorer": system / "explorer.exe",
    }
    if key in fixed and fixed[key].is_file():
        return fixed[key]
    raise Blocked(f"Open {pretty(key)} once, then try again.")


def open_app(key, previous, guard):
    guard()
    window = named(key, previous, include_min=True)
    if not window:
        exe = program(key)
        args = (
            ["--new-window", "about:blank"]
            if key in ("chrome", "edge")
            else ["-new-window", "about:blank"]
            if key == "firefox"
            else []
        )
        guard()
        subprocess.Popen([str(exe), *args], cwd=exe.parent)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            guard()
            if window := named(key):
                break
            time.sleep(0.075)
    if not window or not window.matches(key):
        raise Blocked(f"Could not verify {pretty(key)}.")
    window.focus(guard)
    if not window.matches(key):
        raise Blocked("The selected app changed.")
    return window

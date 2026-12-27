"""Resolve a spoken app request to a real top-level window, then verify the handoff."""

import os
import re
import subprocess
import time
from pathlib import Path

import win32con as wc
import win32gui as gui

from . import native, windows
from .windows import Halt

LABELS = {
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
    "explorer": "File Explorer",
    "calculator": "Calculator",
    "notepad": "Notepad",
    "paint": "Paint",
}
BROWSERS = {
    "chrome": ("chrome", r"Google\Chrome\Application\chrome.exe"),
    "edge": ("msedge", r"Microsoft\Edge\Application\msedge.exe"),
    "firefox": ("firefox", r"Mozilla Firefox\firefox.exe"),
}
BROWSER_TITLES = {
    "chrome": re.compile(r"(?:^| [-–—] )Google Chrome(?:\s*[-–—]\s*.+)?$", re.I),
    "edge": re.compile(r"(?:^| [-–—] )Microsoft(?:\u200b| )*Edge(?:\s*[-–—]\s*.+)?$", re.I),
    "firefox": re.compile(r"(?:^| [-–—] )(?:Mozilla )?Firefox(?: Private Browsing)?$", re.I),
}


def is_normal_browser(key, process, title):
    # A Chrome PWA, for example a standalone YouTube window, also runs chrome.exe.
    return (
        key in BROWSERS
        and process == BROWSERS[key][0]
        and bool(BROWSER_TITLES[key].search(title.strip()))
    )


def is_app(key, t):
    proc = windows.process_name(t).casefold()
    if key in BROWSERS:
        return is_normal_browser(key, proc, gui.GetWindowText(t.hwnd))
    if key == "explorer":
        return proc == "explorer" and t.name in ("CabinetWClass", "ExploreWClass")
    return proc in ({"mspaint", "paint"} if key == "paint" else {key, key + "app"})


def browser_executable(key):
    _, rel = BROWSERS[key]
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        folder = os.environ.get(var)
        if folder:
            candidate = Path(folder) / rel
            if candidate.is_absolute() and candidate.is_file():
                return candidate
    raise Halt(f"I couldn’t find {LABELS[key]} in its usual installation folders.")


def launch(key):
    # Neither the transcript nor the language model supplies a command, URL or file path.
    if key in BROWSERS:
        exe = browser_executable(key)
        args = ["-new-window", "about:blank"] if key == "firefox" else ["--new-window", "about:blank"]
        subprocess.Popen([str(exe), *args], cwd=exe.parent)
    elif key == "explorer":
        exe = Path(os.environ["SystemRoot"]) / "explorer.exe"
        subprocess.Popen([str(exe)], cwd=exe.parent)
    else:
        windows.launch_known(key)


def find(key, cancel, stop, rest=""):
    if key not in LABELS:
        raise Halt("Unknown application.")

    def check():
        if cancel.is_set() or stop.is_set():
            raise InterruptedError

    def candidates():
        check()
        return [t for t in native.listed() if is_app(key, t)]

    items = candidates()
    if not items:
        check()
        launch(key)
        end = time.monotonic() + 12
        while time.monotonic() < end:
            if cancel.wait(0.09):
                raise InterruptedError
            items = candidates()
            if items:
                break
        if not items:
            raise Halt(f"I couldn’t verify a {LABELS[key]} window. Check whether it opened.")
    check()
    current = gui.GetForegroundWindow()
    # Opening a browser with multiple profiles is safe to resolve by recency.
    # A follow-up edit needs a unique visible target.
    if len(items) > 1 and (rest or key not in BROWSERS):
        active = [t for t in items if t.hwnd == current]
        if not active:
            raise Halt(f"Several {LABELS[key]} windows match. Bring the one you want to the front.")
        items = active
    items.sort(key=lambda t: (t.hwnd != current, bool(gui.IsIconic(t.hwnd))))
    t = items[0]
    if not native.valid(t) or not is_app(key, t):
        raise Halt("The chosen app changed. Try opening it again.")
    return gui.GetWindowText(t.hwnd), t, rest


def activate(t):
    if not native.valid(t):
        raise Halt("The requested window closed.")
    if gui.IsIconic(t.hwnd):
        gui.ShowWindow(t.hwnd, wc.SW_RESTORE)
    if gui.GetForegroundWindow() != t.hwnd:
        try:
            gui.SetForegroundWindow(t.hwnd)
        except Exception:
            pass
    return gui.GetForegroundWindow() == t.hwnd and native.valid(t, False)

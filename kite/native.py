"""Verified Windows window-state and media full-screen commands.

These operations never use image coordinates or the general-purpose planner.
"""

import ctypes
import os
import re
import time
from ctypes import wintypes
from dataclasses import dataclass

import win32api
import win32con as wc
import win32gui as gui

from . import access, windows
from .intent import norm
from .window_intent import WindowCommand
from .windows import Target, abort

BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "youtube", "arc"}
PROCESS_NAMES = {
    "chrome": "Chrome",
    "msedge": "Edge",
    "firefox": "Firefox",
    "notepad": "Notepad",
    "calculatorapp": "Calculator",
    "calculator": "Calculator",
    "mspaint": "Paint",
    "paint": "Paint",
    "explorer": "File Explorer",
    "youtube": "YouTube",
}
CAPTION = wc.WS_CAPTION


def family(pid):
    handle = None
    try:
        handle = win32api.OpenProcess(wc.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        size = wintypes.UINT(256)
        out = ctypes.create_unicode_buffer(256)
        result = ctypes.windll.kernel32.GetPackageFamilyName(
            wintypes.HANDLE(int(handle)), ctypes.byref(size), out
        )
        if result == 0:
            return out.value
    except OSError:
        pass
    finally:
        if handle:
            handle.Close()
    return ""


def app_name(t):
    proc = windows.process_name(t).casefold()
    if proc == "chatgpt":
        # This desktop edition of Codex has both an executable and a title of ChatGPT.
        return "Codex" if family(t.pid).casefold().startswith("openai.codex_") else "ChatGPT"
    if proc == "codex" and t.name.startswith("Chrome_WidgetWin"):
        return "Codex"
    return PROCESS_NAMES.get(proc, "")


def youtube(t):
    if windows.process_name(t).casefold() not in BROWSERS:
        return False
    return bool(
        re.search(
            r"(?:^|[-–—|]\s*)(?:\(\d+\)\s*)?youtube(?:\s*[-–—|]|$)",
            gui.GetWindowText(t.hwnd).strip(),
            re.I,
        )
    )


def matches(t, name):
    if not name:
        return True
    if name == "YouTube":
        return youtube(t)
    return app_name(t) == name


def valid(t, allow_minimized=True):
    try:
        h = t.hwnd
        return bool(
            gui.IsWindow(h)
            and gui.IsWindowVisible(h)
            and not gui.GetWindow(h, wc.GW_OWNER)
            and gui.IsWindowEnabled(h)
            and Target.make(h) == t
            and (allow_minimized or not gui.IsIconic(h))
            and not windows.isHung(h)
        )
    except Exception:
        return False


def listed():
    targets = []

    def visit(h, arg):
        try:
            if not gui.IsWindowVisible(h) or not gui.GetWindowText(h):
                return
            if gui.GetClassName(h) in (
                "Shell_TrayWnd",
                "WorkerW",
                "Progman",
                "Windows.UI.Core.CoreWindow",
            ):
                return
            if (
                ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    wintypes.HWND(h), 14, ctypes.byref(flag := wintypes.DWORD()), 4
                )
                == 0
                and flag.value
            ):
                return
            t = Target.make(h)
            if valid(t) and t.pid != os.getpid():
                targets.append(t)
        except Exception:
            pass

    gui.EnumWindows(visit, None)
    return targets


def pick(cmd, tracked, pinned=False):
    if pinned:
        if tracked and valid(tracked) and matches(tracked, cmd.app):
            return tracked
        abort("That is outside the pinned app. Use Follow screen to control another window.")
    rows = listed()
    foreground = gui.GetForegroundWindow()
    matches_now = [t for t in rows if matches(t, cmd.app)]
    if not cmd.app:
        matches_now = [t for t in matches_now if not gui.IsIconic(t.hwnd)]
        if cmd.action == "fullscreen":
            matches_now = [t for t in matches_now if windows.process_name(t).lower() in BROWSERS]
    front = next((t for t in matches_now if t.hwnd == foreground), None)
    if front:
        return front
    if tracked in matches_now:
        return tracked
    if not cmd.app:
        abort("Bring the app to the front or name it in your command.")
    visible = [t for t in matches_now if not gui.IsIconic(t.hwnd)]
    if len(visible) == 1 and cmd.action != "restore":
        return visible[0]
    if len(matches_now) == 1:
        return matches_now[0]
    if not matches_now:
        abort(f"I could not find {cmd.app}. Make sure it is open in its own window or active tab.")
    abort(f"More than one {cmd.app} window matches. Bring the one you want to the front.")


@dataclass(frozen=True)
class Result:
    text: str
    target: Target
    changed: bool
    elapsed: float


def window_state(t):
    if gui.IsIconic(t.hwnd):
        return "minimize"
    return "maximize" if gui.GetWindowPlacement(t.hwnd)[1] == wc.SW_SHOWMAXIMIZED else "restore"


def control_window(t, cmd, guard):
    verb = cmd.action
    state = {"minimize": "minimized", "maximize": "maximized", "restore": "restored"}[verb]
    name = cmd.app or app_name(t) or "The window"
    guard()
    before = window_state(t)
    if before == verb:
        return f"{name} is already {state}.", False
    op = {"minimize": wc.SC_MINIMIZE, "maximize": wc.SC_MAXIMIZE, "restore": wc.SC_RESTORE}[verb]
    guard()
    gui.PostMessage(t.hwnd, wc.WM_SYSCOMMAND, op, 0)
    deadline = time.perf_counter() + 2.0
    while time.perf_counter() < deadline:
        guard()
        if window_state(t) == verb or (
            verb == "restore" and before == "minimize" and not gui.IsIconic(t.hwnd)
        ):
            return f"{name} {state}.", True
        time.sleep(0.018)
    abort(f"Windows did not confirm that {name} was {state}.")


def borderless(t):
    """A maximized Chromium window can be just two pixels smaller than full screen."""
    left, top, width, height = t.verify()
    area = win32api.GetMonitorInfo(win32api.MonitorFromWindow(t.hwnd, 2))["Monitor"]
    rect = (left, top, left + width, top + height)
    style = gui.GetWindowLong(t.hwnd, wc.GWL_STYLE)
    return (style & CAPTION) != CAPTION and max(abs(x - y) for x, y in zip(area, rect, strict=True)) <= 4


EXIT_LABELS = {
    "exit full screen f",
    "exit fullscreen f",
    "exit full screen",
    "exit fullscreen",
    "leave full screen",
    "leave fullscreen",
}
ENTER_LABELS = {
    "full screen f",
    "fullscreen f",
    "full screen",
    "fullscreen",
    "enter full screen",
    "enter fullscreen",
}


def player(t):
    """Inspect native accessible buttons, including controls that auto-hide during playback."""
    try:
        c = access.session()
        root = c.a.ElementFromHandle(t.hwnd)
        buttons = c.a.CreatePropertyCondition(c.u.UIA_ControlTypePropertyId, c.u.UIA_ButtonControlTypeId)
        elements = root.FindAllBuildCache(4, buttons, c.request)
        exits = []
        normal = False
        for i in range(min(elements.Length, 800)):
            el = elements.GetElement(i)
            label = norm(el.CachedName)
            if label in EXIT_LABELS and el.CachedIsEnabled:
                exits.append(el)
            if label in ENTER_LABELS:
                normal = True
        if len(exits) == 1:
            return "exit", exits[0]
        if len(exits) > 1:
            return "ambiguous", None
        if normal:
            return "normal", None
    except Exception:
        pass
    return "unknown", None


def exit_player(t, cmd, guard, controller_ids):
    if windows.process_name(t).casefold() not in BROWSERS:
        abort("Bring the full-screen video to the front, then try again.")
    if gui.IsIconic(t.hwnd):
        abort("Restore the video window first.")
    original_title = gui.GetWindowText(t.hwnd)
    is_tube = youtube(t)
    label = "YouTube" if is_tube else (cmd.app or "The video")

    def confirm():
        guard()
        if gui.IsIconic(t.hwnd) or gui.GetWindowText(t.hwnd) != original_title:
            abort("The video window or tab changed. I stopped.")

    confirm()
    start_full = borderless(t)
    mode, el = player(t)
    confirm()
    if mode == "ambiguous":
        abort("Several full-screen controls are visible. Keep one video active and retry.")
    # Never toggle with F or F11. They can enter fullscreen if the player changed state.
    if mode == "normal" or (mode == "unknown" and not start_full):
        if mode == "normal":
            return f"{label} is already out of full screen.", False
        abort("I could not confirm a full-screen video. No input was sent.")
    invoked = False
    if mode == "exit":
        p = access.pattern(el, "invoke")
        if p:
            if not el.CurrentIsEnabled or norm(el.CurrentName) not in EXIT_LABELS:
                abort("The player control changed. No input was sent.")
            confirm()
            p.Invoke()
            invoked = True
    if not invoked:
        if not start_full or not borderless(t):
            abort("The player has no accessible exit control and the window is not full screen.")
        # One synchronous Escape is only sent to the verified foreground browser.
        if gui.GetForegroundWindow() in controller_ids:
            try:
                gui.SetForegroundWindow(t.hwnd)
            except Exception:
                pass
        confirm()
        if gui.GetForegroundWindow() != t.hwnd:
            abort("Bring the full-screen video to the front and repeat the command.")
        if any(windows.down(k) for k in (1, 2, 16, 17, 18, 91, 92)):
            abort("Release the mouse buttons and modifier keys first.")
        focus = t.active()
        from .physical import emit, keyboard

        confirm()
        if not borderless(t) or t.active() != focus:
            abort("Focus changed. No input was sent.")
        emit(keyboard(wc.VK_ESCAPE), keyboard(wc.VK_ESCAPE, flags=2))
    # Different video frames do not indicate a successful exit. Wait for the
    # player's action label or a stable change back to a framed browser.
    deadline = time.perf_counter() + 3.0
    normal_since = None
    while time.perf_counter() < deadline:
        time.sleep(0.09)
        confirm()
        now, _ = player(t)
        confirm()
        if now == "normal":
            return f"{label} exited full screen.", True
        if now == "unknown" and start_full and not borderless(t):
            if normal_since is None:
                normal_since = time.perf_counter()
            elif time.perf_counter() - normal_since >= 0.45:
                return f"{label} left the borderless window.", True
        else:
            normal_since = None
    abort("I could not verify a full-screen exit. No toggle or unrelated click was sent.")


def execute(cmd: WindowCommand, t: Target, cancel, stop, controller_ids=()):
    start = time.perf_counter()

    def guard():
        if cancel.is_set() or stop.is_set() or windows.escape():
            raise InterruptedError
        if not valid(t) or not matches(t, cmd.app):
            abort("The requested window changed. No further input was sent.")

    guard()
    if not gui.IsIconic(t.hwnd):
        windows.allowed(t)
    elif not cmd.app:
        abort("Name a specific minimized app to restore it.")
    if cmd.action == "fullscreen":
        text, changed = exit_player(t, cmd, guard, controller_ids)
    else:
        text, changed = control_window(t, cmd, guard)
    return Result(text, t, changed, time.perf_counter() - start)

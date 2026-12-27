"""Chrome operations scoped to the actual tab strip, not text on a web page."""

import re
import time
from dataclasses import dataclass, field

from . import automation as ui
from . import win
from .win import Blocked, Window


@dataclass(frozen=True)
class Tab:
    key: tuple
    selected: bool
    blank: bool
    element: object = field(repr=False, compare=False)


@dataclass(frozen=True)
class TargetTab:
    window: Window
    selected: tuple
    before: frozenset
    blank: bool
    title: str = field(repr=False)


def tab_name(label):
    """Chrome can append volatile resource statistics to its accessible name."""
    return re.sub(
        r"\s+[-–—]\s+memory usage\s+[-–—]\s+[\d.,]+\s+[kmgt]?i?b$",
        "",
        (label or "").strip(),
        flags=re.I,
    )


def snapshot(w):
    w.check()
    if not w.matches("chrome"):
        raise Blocked("Switch to a normal Chrome browser window first.")
    # Browser-owned tabs are direct children of Chrome's TabContainer.
    # Web content can expose a tab role too, so role or label alone is insufficient.
    strips = [
        el
        for el in ui.client().find(w, 50018)
        if el.CachedClassName in ("TabContainer", "TabStrip", "TabStripRegionView")
    ]
    tabs = []
    for strip in strips:
        for el in ui.client().find(w, 50019, True, strip):
            if el.CachedClassName != "Tab":
                continue
            p = ui.interface(el, "SelectionItem")
            if not p:
                continue
            name = tab_name(el.CachedName).lower()
            key = ui.ident(el)
            if key and not any(t.key == key for t in tabs):
                tabs.append(
                    Tab(
                        key,
                        bool(p.CurrentIsSelected),
                        name in {"about:blank", "new tab"},
                        el,
                    )
                )
    if not tabs:
        raise Blocked("Chrome's tab strip is unavailable. I did not use a keyboard shortcut.")
    return tabs


def current(tabs):
    matches = [t for t in tabs if t.selected]
    if len(matches) != 1:
        raise Blocked("Chrome did not report a single selected tab.")
    return matches[0]


def address_is_blank(w):
    for el in ui.client().find(w, 50004):
        if el.CachedClassName not in ("OmniboxViewViews", "OmniboxView", "Omnibox"):
            continue
        value = ui.interface(el, "Value")
        if value:
            return value.CurrentValue.strip().lower() in (
                "about:blank",
                "chrome://newtab/",
                "chrome://new-tab-page/",
                "",
            )
    return False


def prepare(w):
    tabs = snapshot(w)
    if len(tabs) < 2:
        raise Blocked("This is the last tab. I left the browser open.")
    target = current(tabs)
    return TargetTab(
        w,
        target.key,
        frozenset(t.key for t in tabs),
        target.blank and address_is_blank(w),
        w.title,
    )


def close(ticket, guard):
    w = ticket.window
    guard()
    tabs = snapshot(w)
    target = current(tabs)
    if (
        len(tabs) < 2
        or frozenset(t.key for t in tabs) != ticket.before
        or target.key != ticket.selected
        or w.title != ticket.title
    ):
        raise Blocked("The tab or page changed. Nothing was closed.")
    if ticket.blank and not (target.blank and address_is_blank(w)):
        raise Blocked("That tab is no longer empty.")
    buttons = [
        button
        for button in ui.client().find(w, 50000, True, target.element, True)
        if button.CachedClassName == "TabCloseButton"
    ]
    if len(buttons) != 1:
        raise Blocked("I could not verify the Close button on the selected tab.")
    action = ui.interface(buttons[0], "Invoke")
    selected = ui.interface(target.element, "SelectionItem")
    if not action or not selected:
        raise Blocked("This tab cannot be closed through Windows accessibility.")
    guard()
    w.check()
    if (
        not w.matches("chrome")
        or not buttons[0].CurrentIsEnabled
        or buttons[0].CurrentClassName != "TabCloseButton"
        or not selected.CurrentIsSelected
        or ui.ident(target.element) != ticket.selected
        or w.title != ticket.title
    ):
        raise Blocked("The selected tab changed. No input sent.")
    guard()
    action.Invoke()
    goal = ticket.before - {ticket.selected}
    until = time.monotonic() + 2.5
    while time.monotonic() < until:
        guard()
        try:
            remaining = snapshot(w)
            ids = {t.key for t in remaining}
            if ids == goal and sum(t.selected for t in remaining) == 1:
                return f"Closed one Chrome tab. {len(ids)} " + (
                    "tab remains." if len(ids) == 1 else "tabs remain."
                )
        except Exception:
            pass
        time.sleep(0.035)
    raise Blocked(
        "Chrome did not confirm a single tab closed. Check for an unsaved work prompt. I did not retry."
    )


def select(w, index, guard):
    tabs = snapshot(w)
    old = current(tabs)
    i = tabs.index(old)
    if isinstance(index, str):
        new = {
            "next": (i + 1) % len(tabs),
            "previous": (i - 1) % len(tabs),
            "last": len(tabs) - 1,
        }[index]
    else:
        new = index - 1
    if new < 0 or new >= len(tabs):
        raise Blocked("There is no tab at that position.")
    dest = tabs[new]
    if dest == old:
        return "That tab is already selected."
    p = ui.interface(dest.element, "SelectionItem")
    if not p:
        raise Blocked("Chrome does not expose that tab.")
    guard()
    w.check()
    p.Select()
    until = time.monotonic() + 1.7
    while time.monotonic() < until:
        guard()
        if p.CurrentIsSelected:
            return f"Selected tab {new + 1}."
        time.sleep(0.035)
    raise Blocked("I could not confirm the tab selection.")


def new_tab(w, guard):
    tabs = snapshot(w)
    prior = {t.key for t in tabs}
    buttons = [
        el
        for el in ui.client().find(w, 50000)
        if el.CachedClassName == "TabStripControlButton" and ui.norm(el.CachedName) == "new tab"
    ]
    if len(buttons) != 1:
        raise Blocked("Chrome did not expose the new tab button.")
    p = ui.interface(buttons[0], "Invoke")
    if not p:
        raise Blocked("A new tab could not be opened.")
    guard()
    w.check()
    p.Invoke()
    end = time.monotonic() + 2
    while time.monotonic() < end:
        guard()
        now = snapshot(w)
        if len(now) == len(prior) + 1 and current(now).key not in prior:
            return "Opened a new Chrome tab."
        time.sleep(0.03)
    raise Blocked("I could not verify the new tab.")


EXIT = {
    "exit full screen",
    "exit full screen f",
    "exit fullscreen",
    "exit fullscreen f",
    "leave fullscreen",
    "leave full screen",
}
ENTER = {
    "full screen",
    "full screen f",
    "fullscreen",
    "fullscreen f",
    "enter full screen",
    "enter fullscreen",
}


def player(w):
    exit_buttons = []
    ready = False
    for el in ui.client().find(w, 50000, True):
        name = ui.norm(el.CachedName)
        if name in EXIT:
            exit_buttons.append(el)
        if name in ENTER:
            ready = True
    if len(exit_buttons) > 1:
        raise Blocked("There are multiple full-screen players.")
    if exit_buttons:
        return "fullscreen", exit_buttons[0]
    return ("normal" if ready else "unknown"), None


def exit_full(w, guard):
    if w.app not in win.BROWSERS:
        raise Blocked("Bring the full-screen browser to the front.")
    name = w.title
    before = w.fullscreen()
    mode, button = player(w)
    if mode == "normal":
        return "The player is already out of full screen."
    if mode == "unknown" and not before:
        raise Blocked("I could not verify a full-screen player.")
    action = ui.interface(button, "Invoke") if button else None
    guard()
    w.check()
    if w.title != name:
        raise Blocked("The video changed.")
    if action:
        if ui.norm(button.CurrentName) not in EXIT:
            raise Blocked("Player state changed before the command.")
        guard()
        action.Invoke()
    elif before:
        from .input import escape

        w.focus(guard)
        if not w.fullscreen() or w.title != name:
            raise Blocked("The video changed.")
        escape(w, guard)
    else:
        raise Blocked("The player does not expose a usable exit button.")
    end = time.monotonic() + 3
    stable = None
    while time.monotonic() < end:
        time.sleep(0.085)
        guard()
        w.check()
        if w.title != name:
            raise Blocked("The video changed before I could check the result.")
        mode, _ = player(w)
        if mode == "normal":
            return "Exited full screen."
        if before and not w.fullscreen() and mode == "unknown":
            stable = stable or time.monotonic()
            if time.monotonic() - stable > 0.45:
                return "The browser left full screen."
        else:
            stable = None
    raise Blocked("I could not verify the change. I did not toggle the player again.")

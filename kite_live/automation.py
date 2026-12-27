"""Scoped UI Automation snapshots. Controls never survive a window rebind."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field

from .win import Blocked, Window

_tls = threading.local()


def norm(text):
    return " ".join(re.findall(r"\w+", str(text).casefold()))


def ident(e):
    return tuple(e.GetRuntimeId())


def interface(e, kind):
    u = client().types
    try:
        ptr = e.GetCurrentPattern(getattr(u, "UIA_" + kind + "PatternId"))
        if ptr:
            return ptr.QueryInterface(getattr(u, "IUIAutomation" + kind + "Pattern"))
    except Exception:
        return None


class Client:
    def __init__(self):
        import comtypes
        from comtypes.client import CreateObject, GetModule

        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        self.types = u = GetModule("UIAutomationCore.dll")
        self.api = a = CreateObject(u.CUIAutomation8, interface=u.IUIAutomation6)
        a.ConnectionTimeout = 1300
        a.TransactionTimeout = 1300
        r = a.CreateCacheRequest()
        for name in (
            "ControlType",
            "ClassName",
            "AutomationId",
            "Name",
            "IsOffscreen",
            "IsEnabled",
            "IsPassword",
            "BoundingRectangle",
            "HasKeyboardFocus",
            "AriaRole",
        ):
            r.AddProperty(getattr(u, "UIA_" + name + "PropertyId"))
        self.cache = r
        self.visible = a.CreateAndCondition(
            a.CreatePropertyCondition(u.UIA_IsEnabledPropertyId, True),
            a.CreatePropertyCondition(u.UIA_IsOffscreenPropertyId, False),
        )

    def find(self, w, role=0, invisible=False, root=None, children=False):
        w.check()
        a = self.api
        cond = a.CreateTrueCondition() if invisible else self.visible
        if role:
            cond = a.CreateAndCondition(
                cond,
                a.CreatePropertyCondition(self.types.UIA_ControlTypePropertyId, role),
            )
        if root is None:
            root = a.ElementFromHandle(w.hwnd)
        array = root.FindAllBuildCache(2 if children else 4, cond, self.cache)
        for i in range(min(array.Length, 1200)):
            el = array.GetElement(i)
            if not el.CachedIsPassword and el.CachedIsEnabled:
                yield el


def client():
    if not hasattr(_tls, "client"):
        _tls.client = Client()
    return _tls.client


TYPES = {
    50000: "button",
    50002: "checkbox",
    50003: "combo",
    50004: "field",
    50005: "link",
    50007: "item",
    50011: "menu",
    50013: "radio",
    50019: "tab",
    50020: "label",
    50024: "tree item",
    50029: "item",
    50030: "document",
    50031: "button",
    50035: "item",
}


@dataclass
class Control:
    name: str
    kind: str
    uid: str
    cls: str
    box: tuple[int, int, int, int]
    focused: bool
    el: object = field(repr=False)

    @property
    def center(self):
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2

    @property
    def area(self):
        lft, top, right, bottom = self.box
        return (right - lft) * (bottom - top)

    def contains(self, point):
        x, y = point
        a, b, c, d = self.box
        return a <= x < c and b <= y < d

    def validate(self):
        if self.el.CurrentIsPassword or not self.el.CurrentIsEnabled or self.el.CurrentIsOffscreen:
            raise Blocked("That control is no longer available.")

    @property
    def fingerprint(self):
        return self.kind, self.uid, self.cls, self.name, self.box


def controls(w: Window, role=0):
    left, top, width, height = w.box()
    entries = []
    for el in client().find(w, role):
        kind = TYPES.get(el.CachedControlType)
        if not kind:
            continue
        rect = el.CachedBoundingRectangle
        a, b, c, d = (
            rect.left - left,
            rect.top - top,
            rect.right - left,
            rect.bottom - top,
        )
        if c - a < 5 or d - b < 5 or not (0 < (a + c) / 2 < width and 0 < (b + d) / 2 < height):
            continue
        cls = el.CachedClassName or ""
        uid = el.CachedAutomationId or ""
        if cls in ("WindowsCaptionButton", "TabCloseButton") or uid in (
            "Minimize-Restore",
            "Maximize-Restore",
            "Close",
        ):
            continue
        if kind == "document" and (
            uid == "RootWebArea"
            or c - a > 0.98 * width
            and d - b > 0.92 * height
            and w.app != "notepad"
        ):
            continue
        title = " ".join((el.CachedName or "").split())
        if kind in ("field", "document"):
            if w.app == "codex" and "prosemirror" in cls.lower():
                title = "Codex message box"
            elif w.app == "notepad" and kind == "document":
                title = "Editor"
            elif not title or len(title) > 68:
                title = "Text field"
        elif not title or len(title) > 135:
            continue
        entries.append(
            Control(title, kind, uid, cls, (a, b, c, d), bool(el.CachedHasKeyboardFocus), el)
        )
    entries.sort(key=lambda item: (item.box[1] // 8, item.box[0]))
    return entries


def composer(w):
    if w.app != "codex":
        raise Blocked("Codex is not the selected app.")
    rows = [
        n
        for n in controls(w, 50004)
        if "prosemirror" in n.cls.lower() and n.el.CachedAriaRole == "textbox"
    ]
    if len(rows) > 1:
        rows = [n for n in rows if n.focused]
    if len(rows) != 1:
        raise Blocked("Open one Codex conversation with a visible message box.")
    return rows[0]


def field(w, name=""):
    if w.app == "codex" and norm(name) in (
        "",
        "text box",
        "textbox",
        "codex",
        "codex text box",
        "input",
        "chat",
        "prompt",
        "message",
        "message box",
        "codex message box",
    ):
        return composer(w)
    fields = [n for n in controls(w) if n.kind in ("field", "document")]
    if name:
        return lookup(fields, name)
    selected = [n for n in fields if n.focused]
    if not selected and len(fields) == 1:
        selected = fields
    if len(selected) != 1:
        raise Blocked("Click the field or tell me its name.")
    return selected[0]


def lookup(items, text):
    phrase = norm(text)
    key = re.sub(r"^(?:the |on |a )+", "", phrase)
    simple = re.sub(
        r" (?:text box|textbox|field|box|button|control|link|tab|input|option|icon)$",
        "",
        key,
    )
    scored = []
    for item in items:
        if item.kind == "label":
            continue
        n = norm(item.name)
        score = 5 if n == phrase else 4 if n == key else 3 if n == simple else 0
        if (
            not score
            and simple == "search"
            and item.kind == "field"
            and ("search" in n.split() or "address" in n.split())
        ):
            score = 2
        if not score and simple == "address bar" and item.kind == "field" and "address" in n.split():
            score = 2
        if not score and simple in ("text box", "textbox", "input", "field") and item.kind == "field":
            score = 2
        if score:
            if item.kind == "field" and re.search(r"\b(?:field|input|box|textbox)\b", phrase):
                score += 2
            scored.append((score, item))
    if not scored:
        raise Blocked("No matching control. Try Show numbers or point in the preview.")
    best = max(row[0] for row in scored)
    hits = [item for score, item in scored if score == best]
    if len(hits) != 1:
        raise Blocked("Several controls match. Say “Show numbers” and choose one.")
    return hits[0]


def numbered(w):
    return [n for n in controls(w) if n.kind not in ("label", "document")][:50]


def focus_field(w, node, guard):
    guard()
    w.check()
    node.validate()
    node.el.SetFocus()
    import time

    until = time.monotonic() + 0.48
    while time.monotonic() < until:
        guard()
        if node.el.CurrentHasKeyboardFocus and w.foreground:
            return
        time.sleep(0.012)
    raise Blocked(f"Could not verify keyboard focus in {w.name}.")


def invoke(node, guard):
    node.validate()
    for kind, method in {
        # Some toolkits expose checkable push buttons as checkboxes. Toggling
        # only sets the checked flag. Invoke dispatches the button's handler.
        "checkbox": [("Invoke", "Invoke"), ("Toggle", "Toggle")],
        "combo": [("ExpandCollapse", "Expand")],
        "tab": [("SelectionItem", "Select")],
        "item": [("Invoke", "Invoke"), ("SelectionItem", "Select")],
        "radio": [("Invoke", "Invoke"), ("SelectionItem", "Select")],
    }.get(
        node.kind,
        [
            ("Invoke", "Invoke"),
            ("SelectionItem", "Select"),
            ("Toggle", "Toggle"),
            ("ExpandCollapse", "Expand"),
        ],
    ):
        control = interface(node.el, kind)
        if control:
            guard()
            node.validate()
            getattr(control, method)()
            return kind
    raise Blocked("This app has no independent control for that item. Use the reviewed system pointer.")


def scroll(w, direction, guard):
    cl = client()
    u = cl.types
    root = cl.api.ElementFromHandle(w.hwnd)
    found = root.FindAll(
        7,
        cl.api.CreatePropertyCondition(u.UIA_IsScrollPatternAvailablePropertyId, True),
    )
    areas = []
    for i in range(min(found.Length, 50)):
        item = found.GetElement(i)
        p = interface(item, "Scroll")
        if not p or item.CurrentIsOffscreen or not p.CurrentVerticallyScrollable:
            continue
        r = item.CurrentBoundingRectangle
        areas.append(((r.right - r.left) * (r.bottom - r.top), p))
    if not areas:
        raise Blocked("No scrolling control is available. Try the system pointer.")
    control = max(areas, key=lambda row: row[0])[1]
    old = control.CurrentVerticalScrollPercent
    guard()
    control.Scroll(
        u.ScrollAmount_NoAmount,
        u.ScrollAmount_LargeIncrement if direction == "down" else u.ScrollAmount_LargeDecrement,
    )
    return old, control

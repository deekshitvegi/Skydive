"""Read and activate controls exposed by the selected window's accessibility provider."""

import math
import threading
import time
from dataclasses import replace

from .intent import Node, norm, sensitive
from .windows import Halt, abort

ROLES = {
    50000: "button",
    50002: "checkbox",
    50003: "combo",
    50004: "field",
    50005: "link",
    50007: "item",
    50011: "menu",
    50013: "radio",
    50014: "scrollbar",
    50015: "slider",
    50019: "tab",
    50020: "label",
    50024: "tree item",
    50029: "item",
    50030: "document",
    50031: "button",
    50035: "item",
}
INTERACTIVE = set(ROLES.values()) - {"label", "scrollbar", "slider"}
PATTERNS = {
    "toggle": ("Toggle", "Toggle"),
    "invoke": ("Invoke", "Invoke"),
    "select": ("SelectionItem", "Select"),
    "expand": ("ExpandCollapse", "Expand"),
    "value": ("Value", "SetValue"),
    "scroll": ("Scroll", "Scroll"),
}
_ctx = threading.local()


def session():
    if not hasattr(_ctx, "a"):
        import comtypes
        from comtypes.client import CreateObject, GetModule

        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        u = GetModule("UIAutomationCore.dll")
        a = CreateObject(u.CUIAutomation8, interface=u.IUIAutomation6)
        a.ConnectionTimeout = 1500
        a.TransactionTimeout = 1200
        request = a.CreateCacheRequest()
        for prop in (
            "ControlType",
            "Name",
            "BoundingRectangle",
            "IsEnabled",
            "IsPassword",
            "IsOffscreen",
            "AutomationId",
            "HasKeyboardFocus",
        ):
            request.AddProperty(getattr(u, "UIA_" + prop + "PropertyId"))
        flt = a.CreateAndCondition(
            a.CreatePropertyCondition(u.UIA_IsOffscreenPropertyId, False),
            a.CreatePropertyCondition(u.UIA_IsEnabledPropertyId, True),
        )
        _ctx.a = a
        _ctx.u = u
        _ctx.request = request
        _ctx.flt = flt
    return _ctx


def pattern(element, name):
    u = session().u
    which, method = PATTERNS[name]
    try:
        p = element.GetCurrentPattern(getattr(u, "UIA_" + which + "PatternId"))
        if p:
            return p.QueryInterface(getattr(u, "IUIAutomation" + which + "Pattern"))
    except Exception:
        pass
    return None


def _label_fields(items):
    labels = [n for n, e in items if n.role == "label" and n.label]
    for ix, (node, el) in enumerate(items):
        if node.role not in ("field", "document") or node.label:
            continue
        x0, t, r, b = node.box
        nearby = []
        for lab in labels:
            x, y, xx, yy = lab.box
            if 0 <= t - yy <= 50 and abs(x - x0) < 70:
                nearby.append((abs(x - x0) + t - yy, lab.label))
            elif 0 <= x0 - xx <= 72 and abs((y + yy) - (t + b)) < 42:
                nearby.append((x0 - xx + abs(y + yy - t - b) / 2, lab.label))
        first = min(nearby)[1] if nearby else "Editor" if node.role == "document" else "Text field"
        items[ix] = (replace(node, label=first), el)


def read(t):
    ctx = session()
    left, top, width, height = t.verify()
    root = ctx.a.ElementFromHandle(t.hwnd)
    arr = root.FindAllBuildCache(4, ctx.flt, ctx.request)
    entries = []
    for i in range(min(850, arr.Length)):
        try:
            el = arr.GetElement(i)
            role = ROLES.get(el.CachedControlType)
            if not role or el.CachedIsPassword or not el.CachedIsEnabled or el.CachedIsOffscreen:
                continue
            rect = el.CachedBoundingRectangle
            box = rect.left - left, rect.top - top, rect.right - left, rect.bottom - top
            x0, y, r, b = box
            if r - x0 < 5 or b - y < 5 or not (0 < (x0 + r) // 2 < width and 0 < (b + y) // 2 < height):
                continue
            uid = el.CachedAutomationId or ""
            if uid in ("Close", "SystemMenuBar", "Minimize-Restore", "Maximize-Restore"):
                continue
            label = " ".join((el.CachedName or "").split())
            if not label and role not in ("field", "document"):
                continue
            if len(label) > 128 and role != "document":
                continue
            # Avoid receiving the text contents of documents or arbitrary field values.
            if role == "document" and len(label) > 65:
                label = "Editor"
            entries.append((Node(label[:95], role, box, uid, "ui", bool(el.CachedHasKeyboardFocus)), el))
        except Exception:
            continue
    _label_fields(entries)
    entries.sort(key=lambda entry: (entry[0].box[1] // 8, entry[0].box[0]))
    return entries


def controls(t):
    try:
        return [n for n, el in read(t)]
    except Halt:
        raise
    except Exception:
        return []


def numbered(nodes):
    seen = set()
    result = []
    for n in nodes:
        if n.role in INTERACTIVE and not sensitive(n.label) and n.box not in seen:
            seen.add(n.box)
            result.append(n)
    return result[:45]


def target_at(entries, point, interactive=True):
    candidates = [
        (n, e) for n, e in entries if n.contains(point) and (not interactive or n.role in INTERACTIVE)
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda v: v[0].area)


def resolve(entries, node, pt):
    if node and node.source == "ui":
        candidates = [
            (n, e)
            for n, e in entries
            if node.role == n.role
            and norm(n.label) == norm(node.label)
            and (not node.uid or n.uid == node.uid)
            and math.dist(n.point, pt) <= 6
        ]
        if len(candidates) != 1:
            abort("That control moved or changed. Please try again.")
        n, e = candidates[0]
    else:
        pair = target_at(entries, pt)
        if not pair:
            abort(
                "No accessible control there. Try a labeled control or switch to System mouse for this window."
            )
        n, e = pair
    if e.CurrentIsPassword or not e.CurrentIsEnabled or e.CurrentIsOffscreen:
        abort("Control unavailable or protected.")
    if sensitive(n.label):
        abort("Please handle that sensitive action yourself.")
    return n, e


def invoke(node, element, check):
    """Perform at most one mutating call. Never retry uncertain operations."""
    if node.role in ("field", "document"):
        check()
        try:
            element.SetFocus()
        except Exception:
            pass
        return "field"
    choices = {
        "checkbox": ["toggle", "invoke"],
        "radio": ["select", "invoke"],
        "tab": ["select", "invoke"],
        "tree item": ["select", "invoke"],
        "item": ["select", "invoke"],
        "combo": ["expand", "invoke"],
    }.get(node.role, ["invoke", "select", "toggle", "expand"])
    for choice in choices:
        p = pattern(element, choice)
        if not p:
            continue
        check()
        getattr(p, PATTERNS[choice][1])()
        return choice
    abort("This control needs System mouse. Kite did not move your pointer.")


def insert(node, element, text, check):
    if node.role not in ("field", "document") or element.CurrentIsPassword:
        abort("Choose a normal text field first.")
    p = pattern(element, "value")
    if not p or p.CurrentIsReadOnly:
        abort("This editor does not expose editable text. Switch to System mouse to type at the caret.")
    original = p.CurrentValue or ""
    if len(original) > 8192:
        abort("Use System mouse to type in a long document.")
    if original and not original.isprintable() and node.role != "document":
        abort("The field is not suitable for typing.")
    check()
    if p.CurrentValue != original:
        abort("The field changed. Please check the text.")
    p.SetValue(original + text)
    deadline = time.monotonic() + 0.32
    while True:
        if (p.CurrentValue or "").rstrip("\r") == (original + text).rstrip("\r"):
            return
        if time.monotonic() > deadline:
            abort("I could not verify that text. Check the field before trying again.")
        check()
        time.sleep(0.012)


def scroll(t, direction, check):
    ctx = session()
    root = ctx.a.ElementFromHandle(t.hwnd)
    cond = ctx.a.CreatePropertyCondition(ctx.u.UIA_IsScrollPatternAvailablePropertyId, True)
    items = root.FindAll(7, cond)
    candidates = []
    for i in range(min(items.Length, 60)):
        el = items.GetElement(i)
        p = pattern(el, "scroll")
        if p and not el.CurrentIsOffscreen and p.CurrentVerticallyScrollable:
            r = el.CurrentBoundingRectangle
            candidates.append(((r.right - r.left) * (r.bottom - r.top), p))
    if not candidates:
        abort("No scrollable area found. Try System mouse in this app.")
    p = max(candidates, key=lambda v: v[0])[1]
    orig = p.CurrentVerticalScrollPercent
    if (orig == 0 and direction == "up") or (orig == 100 and direction == "down"):
        abort("Already at the edge.")
    check()
    p.Scroll(
        ctx.u.ScrollAmount_NoAmount,
        ctx.u.ScrollAmount_LargeIncrement if direction == "down" else ctx.u.ScrollAmount_LargeDecrement,
    )

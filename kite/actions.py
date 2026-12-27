"""Execute a finite user-reviewed plan. Independent mode never sends system mouse/keyboard input."""

import time
from dataclasses import dataclass

import win32gui

from . import access, windows
from .intent import sensitive
from .windows import abort

SPEED = {"Steady": 0.145, "Fast": 0.047, "Turbo": 0.016}


@dataclass
class Outcome:
    count: int
    clicks: int
    duration: float
    feedback: str
    observed: bool


def choose_edit(entries, preferred):
    if preferred is not None:
        return access.resolve(entries, preferred, preferred.point)
    focused = [entry for entry in entries if entry[0].focused and entry[0].role in ("field", "document")]
    if not focused:
        focused = [entry for entry in entries if entry[0].role in ("field", "document")]
    if len(focused) != 1:
        abort("Please name one text field before typing.")
    return focused[0]


def changed(first, last):
    if first.size != last.size:
        return True
    from PIL import Image, ImageChops

    a = first.resize((320, 200), Image.Resampling.BILINEAR)
    b = last.resize((320, 200), Image.Resampling.BILINEAR)
    delta = ImageChops.difference(a, b).convert("L")
    return sum(delta.histogram()[14:]) > 6


class Driver:
    def __init__(self, target):
        self.target = target
        self.field = None
        self.last_invocation = {}

    def execute(
        self, plan, ref, bounds, stop, cancel, notify, pace="Fast", physical=False, controller=()
    ):
        started = time.monotonic()
        t = self.target
        delay = SPEED[pace]
        plan.check()
        count = clicks = 0
        last_deferred = 0.0
        verified = False

        def check():
            if stop.is_set() or cancel.is_set() or windows.escape():
                abort("Stopped. No further steps will run.")
            if t.verify() != bounds:
                abort("The target window changed. Check the window and retry.")
            # Accessibility calls are bound to a verified element in the selected
            # window. Only system input is delivered through the foreground app.
            if physical and win32gui.GetForegroundWindow() != t.hwnd:
                abort("You switched apps. No further actions ran.")

        def pause(d):
            if cancel.wait(d):
                abort()
            check()

        check()
        before = ref
        for index, step in enumerate(plan.steps):
            check()
            if index and (physical or step.point or (step.node and step.node.source != "ui")):
                before = windows.capture(t)
            destination = step.pos
            if destination:
                windows.safe_point(t, destination, bounds)
            notify("moving", (index, step, delay))
            if physical:
                from .physical import operate

                if step.kind == "type":
                    for node in access.controls(t):
                        if node.focused and sensitive(node.label):
                            abort("Protected field.")
                operate(t, step, before, cancel, check, delay)
            else:
                if step.kind == "key":
                    abort(
                        "Navigation keys require System mouse. You can also click a named control instead."
                    )
                if step.kind == "scroll":
                    access.scroll(t, step.value, check)
                elif step.kind == "move":
                    pause(delay)
                    verified = True
                else:
                    first = time.monotonic()
                    entries = access.read(t)
                    if step.kind == "type":
                        n, el = choose_edit(entries, self.field)
                        if sensitive(n.label):
                            abort("Protected field.")
                        access.insert(n, el, step.value, check)
                        self.field = n
                        verified = True
                    elif step.kind == "click":
                        if not step.node or step.node.source != "ui":
                            windows.check_frame(before, windows.capture(t), destination)
                        if not step.node and not access.target_at(entries, destination):
                            abort("No independent control here. Use System mouse to click this position.")
                        n, el = access.resolve(entries, step.node, destination)
                        waited = delay - (time.monotonic() - first)
                        # Qt widgets use animateClick. Invoking the same button before
                        # its animation ends resets the timer and loses an activation.
                        deferred = t.name.startswith("Qt") and n.role == "button"
                        key = (n.uid, n.label, n.box)
                        if deferred:
                            waited = max(
                                waited, self.last_invocation.get(key, 0) + 0.135 - time.monotonic()
                            )
                        if waited > 0:
                            pause(waited)
                        outcome = access.invoke(n, el, check)
                        if deferred:
                            last_deferred = time.monotonic()
                            self.last_invocation = {
                                k: v for k, v in self.last_invocation.items() if last_deferred - v < 0.2
                            }
                            self.last_invocation[key] = last_deferred
                        self.field = n if outcome == "field" else None
                        if outcome == "field":
                            verified = True
                        elif outcome in ("toggle", "select"):
                            verified = True
            count += 1
            clicks += int(step.kind == "click")
            notify("sent", (index, step, time.monotonic()))
            if index + 1 < len(plan.steps):
                pause(0.015 if physical else 0.005)
        if stop.is_set() or cancel.is_set():
            abort()
        if last_deferred:
            pause(max(0, last_deferred + 0.125 - time.monotonic()))
        # Observe visible changes without resending any operation.
        if not verified or clicks:
            until = time.monotonic() + 0.30
            while not stop.is_set() and not cancel.is_set():
                try:
                    if changed(ref, windows.capture(t)):
                        verified = True
                        break
                except Exception:
                    break
                if time.monotonic() > until:
                    break
                if cancel.wait(0.028):
                    break
        msg = "Window updated." if verified else "Action sent. I could not confirm a visible change."
        if len(plan.steps) == 1 and plan.steps[0].kind == "move":
            msg = "Marked the location."
        return Outcome(count, clicks, time.monotonic() - started, msg, verified)

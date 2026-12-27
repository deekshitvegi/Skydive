"""Recognition hints and recovery for spoken requests. No action is taken in this module."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .intent import continuation, is_question, norm, open_request, strip_request
from .window_intent import parse_window

APP_TERMS = {
    "chrome": ("Google Chrome", "Chrome", "New tab", "address bar", "bookmark"),
    "youtube": ("YouTube", "full screen", "video", "captions", "play", "pause"),
    "codex": ("Codex", "ChatGPT", "new chat", "project"),
    "calculator": ("Calculator", "clear", "equals", "plus", "minus", "times"),
    "notepad": ("Notepad", "select", "type", "text"),
    "msedge": ("Microsoft Edge", "address bar", "tab"),
    "firefox": ("Firefox", "address bar", "tab"),
    "explorer": ("File Explorer", "Downloads", "Documents"),
    "chatgpt": ("ChatGPT", "new chat"),
}
VOCABULARY = ("Google Chrome", "Codex", "YouTube", "Notepad", "Calculator", "Kite")
BASE_PROMPT = (
    "Windows voice controls. Apps include Codex, YouTube, Chrome, Notepad and Calculator. "
    "Minimize, maximize, restore, exit full screen, click, type, clear, scroll."
)


def vocabulary(context="", custom=""):
    """Deduplicate local terms. Exclude arbitrary captions, page titles, and screen text."""
    result = []
    seen = set()
    for name in (*APP_TERMS.get(context.casefold(), ()), *re.split(r"[,;\n]", custom), *VOCABULARY):
        item = " ".join(name.split()).strip()
        if not 2 <= len(item) <= 32 or len(item.split()) > 4:
            continue
        if not re.fullmatch(r"[\w .#+'-]+", item):
            continue
        if item.casefold() in seen:
            continue
        if len(", ".join(result + [item])) > 195:
            continue
        seen.add(item.casefold())
        result.append(item)
    return ", ".join(result)


def decision(text):
    """Only a direct, bounded window operation can be suggested from a second decode."""
    cmd = open_request(text)
    if cmd and not cmd[1]:
        return ("launch", cmd[0])
    w = parse_window(text)
    if w and w.app:
        return (w.action, w.app)
    return None


def negative(text):
    return bool(
        re.search(
            r"\b(?:not|never|don t|didn t|donot|instead|cancel|stop|won t|without|except)\b", norm(text)
        )
    )


def needs_retry(text, certain):
    q = norm(strip_request(text))
    if negative(text):
        return False
    if not q:
        return True
    if q in {"go there", "let s go there", "it s coded", "it s codex", "its coded"}:
        return True
    if decision(text) and certain:
        return False
    if is_question(text) or continuation(text):
        return False
    if re.match(r"^(?:type|write|enter|input|fill|put)\b", q):
        return False
    if not certain:
        return len(q.split()) <= 14
    # No arbitrary second chances for ambient conversation. Only likely commands.
    return bool(
        re.search(
            r"\b(?:chrome|chrom|krome|google|calculator|codex|codecs|you ?tube|full ?screen|notepad|minimi[zs]e|maximi[zs]e|open|launch|switch to|bring up|firefox)\b",
            q,
        )
        and len(q.split()) <= 12
    )


def suggestion(first, second):
    """A different interpretation requires a deliberate user choice, never a silent action."""
    if not second or negative(first) or negative(second):
        return ""
    if not decision(second) or decision(first) == decision(second):
        return ""
    # Require overlap between the hypotheses. A vocabulary hint by itself is not evidence.
    one, two = norm(first), norm(second)
    if not one or SequenceMatcher(None, one, two).ratio() < 0.43:
        return ""
    if is_question(first):
        return ""
    return strip_request(second)


def can_join(prefix):
    # Commands such as "Open ... Google Chrome" can cross a normal pause.
    q = norm(strip_request(prefix))
    return q in (
        "open",
        "start",
        "open up",
        "launch",
        "open google",
        "go to",
        "switch to",
        "please open",
        "open the",
        "bring up",
        "click on",
        "point to",
        "move to",
        "exit full",
        "exit full screen from",
        "exit fullscreen from",
    )

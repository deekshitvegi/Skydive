"""Exact spoken window commands. In particular, never repair a vague phrase into a click."""

import re
from dataclasses import dataclass

from .intent import norm, strip_request

# Limit spelling repairs to an explicit app slot, never the entire utterance.
ALIASES = {
    "codex": "Codex",
    "code x": "Codex",
    "code ex": "Codex",
    "codecs": "Codex",
    "codexes": "Codex",
    "kodeks": "Codex",
    "kodex": "Codex",
    "codecks": "Codex",
    "codics": "Codex",
    "openai codex": "Codex",
    "chatgpt": "ChatGPT",
    "chat gpt": "ChatGPT",
    "chat g p t": "ChatGPT",
    "chrome": "Chrome",
    "google chrome": "Chrome",
    "microsoft edge": "Edge",
    "edge": "Edge",
    "firefox": "Firefox",
    "youtube": "YouTube",
    "you tube": "YouTube",
    "calculator": "Calculator",
    "notepad": "Notepad",
    "note pad": "Notepad",
    "paint": "Paint",
    "file explorer": "File Explorer",
    "explorer": "File Explorer",
}
CURRENT = {
    "",
    "this",
    "it",
    "this app",
    "this application",
    "current app",
    "active app",
    "this window",
    "current window",
    "active window",
    "window",
    "app",
    "front window",
    "current",
    "active",
    "that window",
    "that app",
}


@dataclass(frozen=True)
class WindowCommand:
    action: str
    app: str = ""

    @property
    def label(self):
        if self.action == "fullscreen":
            return "Exit full screen" + (" on " + self.app if self.app else "")
        return self.action.capitalize() + " " + (self.app or "the active window")


def _words(text):
    q = norm(strip_request(text))
    q = re.sub(r"^(?:(?:hey|okay|ok|hi) )?(?:kite|kyte|kyle|kai) ", "", q)
    q = norm(strip_request(q))
    # Only strip conversational repairs in front of a narrow window verb.
    # The entire remainder still has to match a supported command.
    q = re.sub(
        r"^(?:(?:no |sorry )?i (?:said|meant|asked you to) |no (?:i mean )?)(?=(?:please )?(?:minimi[sz]e|maximi[sz]e|restore|exit|leave|get out of)\b)",
        "",
        q,
    )
    q = norm(strip_request(q))
    q = re.sub(
        r"^(?:will you|would you mind|i need you to|go ahead and|let s|kindly|could you please|please) ",
        "",
        q,
    )
    q = re.sub(r"(?: (?:for me|right now|please|now|thanks|thank you))+$", "", q)
    q = re.sub(r"\b(?:full screen|fulls creen|full screening|fullscreen)(?: mode)?\b", "fullscreen", q)
    q = re.sub(r"\byour tube\b", "youtube", q)
    q = re.sub(r"\b(?:mini mi[sz]e|mini mi[sz]|mini mice|minimise|minimized|minimised)\b", "minimize", q)
    return q


def parse_window(text):
    q = _words(text)
    if not q or re.search(
        r"\b(?:never|don t|do not|cancel|instead|without|not|stop listening|and then)\b", q
    ):
        return None
    m = re.fullmatch(r"(minimize|maximize|restore)(?: (.*))?", q)
    if m:
        name = (m[2] or "").removeprefix("the ").strip()
        if name in CURRENT:
            return WindowCommand(m[1])
        name = re.sub(r"^(?:my |the |window for |window of )", "", name)
        name = re.sub(r"(?: (?:app|application|window|program))+$", "", name)
        app = ALIASES.get(name)
        return WindowCommand(m[1], app) if app else None
    # Accept app names on either side of "full screen", with or without "the".
    exit_verb = r"(?:exit|leave|quit|get out of|go out of|come out of|take me out of|turn off|escape|end|close|stop|disable)"
    app_name = r"(?:youtube|you tube|chrome|google chrome|edge|microsoft edge|firefox)"
    app_ref = rf"(?:the )?(?P<target>{app_name})(?: s)?(?: app| window| player| video| videos)?"
    subject = r"(?:the |this )?(?:video |player )?fullscreen"
    for pattern in (
        rf"{exit_verb} {subject}(?:(?: from| in| for| on| of| at)? {app_ref})?",
        rf"{exit_verb} {app_ref}(?: from| out of)? (?:the )?fullscreen",
        rf"{app_ref} {exit_verb} {subject}",
        rf"(?:take|bring|get) {app_ref} out of (?:the )?fullscreen",
        rf"(?:get|take) (?:this|the) video out of {subject}(?: on {app_ref})?",
    ):
        m = re.fullmatch(pattern, q)
        if m:
            return WindowCommand("fullscreen", ALIASES.get(m.groupdict().get("target"), ""))
    return None


def needs_window_clarification(text):
    q = _words(text)
    if q in {"minimize kite", "minimize kite live", "maximize kite", "restore kite"}:
        return False
    if q in (
        "it s coded",
        "its coded",
        "let s go there",
        "go there",
        "it s code",
        "it s codex",
        "it s codecs",
        "lets go there",
        "coded",
        "codex",
        "code x",
        "codecs",
        "minimise code",
    ):
        return True
    return bool(
        re.match(
            r"^(?:minimi|mini m|maximi|restore\b|exit\b|leave\b|quit\b|escape\b|get out of\b|close\b|turn off fullscreen|stop fullscreen)",
            q,
        )
    )


def explicit_action(text):
    """Raw conversation or a soundtrack cannot become a model-selected click."""
    q = norm(strip_request(text))
    return bool(
        re.match(
            r"^(?:click|tap|point|move|press|type|write|select|choose|activate|scroll|set|fill|put|enter|input|open|navigate|go to|hover|calculate|compute|switch to|change|check|uncheck|toggle|find|look for|search for|mark|highlight|play|pause|resume)\b",
            q,
        )
    )


def hint(text):
    if "fullscreen" in _words(text):
        return "Try “Exit full screen on YouTube”."
    if needs_window_clarification(text):
        return "Try “Minimize Codex” or “Minimize this window”."
    return "Please repeat the command and name the action and the target."

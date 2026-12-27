"""Window commands must not fall through to the model's generic click planner."""

import threading
from types import SimpleNamespace

import pytest

from kite import native, windows
from kite import window_intent as intent
from kite.window_intent import WindowCommand as Command


@pytest.mark.parametrize(
    "words",
    [
        "Exit fullscreen from YouTube.",
        "Exit full screen on YouTube",
        "Leave the full screen mode on You Tube.",
        "Kite, take YouTube out of full screen",
        "Please exit YouTube full-screen mode",
        "YouTube, exit full screen.",
        "Can you get out of fullscreen from YouTube?",
        "Exit fullscreen for YouTube.",
        "Go out of full-screen mode on YouTube",
        "Exit full screen from the YouTube video.",
    ],
)
def test_youtube(words):
    assert intent.parse_window(words) == Command("fullscreen", "YouTube")


@pytest.mark.parametrize(
    "words",
    [
        "Minimize Codex.",
        "Minimise Codex",
        "Kite, minimize Code X",
        "Minimize the Codex window.",
        "Please minimize Code Ex for me.",
        "Minimize codecs",
        "I said minimize codecs.",
        "No, I said minimize Codex.",
        "Minimize the OpenAI Codex app.",
    ],
)
def test_codex(words):
    assert intent.parse_window(words) == Command("minimize", "Codex")


@pytest.mark.parametrize(
    "words",
    [
        "Let's go there.",
        "It’s coded.",
        "It is Codex.",
        "This is a preview.",
        "Don't minimize Codex.",
        "Don't exit full screen.",
        "What does minimize Codex do?",
        "I said minimize Codex yesterday",
        "Close Codex",
        "Minimize every window",
        "Show me YouTube",
        "Exit YouTube",
        "Type minimize Codex",
        "Exit full screen and click something",
        "I want a window minimized",
        "Minimize VS Code",
        "Minimize the projector",
        "Exit full screen and open a file",
    ],
)
def test_no_guess(words):
    assert intent.parse_window(words) is None


def test_other_window_names():
    assert intent.parse_window("Minimize this window") == Command("minimize")
    assert intent.parse_window("Maximize the calculator") == Command("maximize", "Calculator")
    assert intent.parse_window("Restore Codex") == Command("restore", "Codex")
    assert intent.parse_window("Exit full screen") == Command("fullscreen")


def test_codex_identity(monkeypatch):
    t = SimpleNamespace(pid=1)
    monkeypatch.setattr(windows, "process_name", lambda _: "ChatGPT")
    monkeypatch.setattr(native, "family", lambda pid: "OpenAI.Codex_sample")
    assert native.matches(t, "Codex")
    assert not native.matches(t, "ChatGPT")
    monkeypatch.setattr(native, "family", lambda pid: "OpenAI.ChatGPT_sample")
    assert not native.matches(t, "Codex")


def test_choose_target_and_pinning(monkeypatch):
    codex = SimpleNamespace(hwnd=41)
    other = SimpleNamespace(hwnd=42)
    monkeypatch.setattr(native, "listed", lambda: [other, codex])
    monkeypatch.setattr(native, "matches", lambda t, app: t == codex)
    monkeypatch.setattr(native, "valid", lambda t: True)
    monkeypatch.setattr(native.gui, "GetForegroundWindow", lambda: other.hwnd)
    monkeypatch.setattr(native.gui, "IsIconic", lambda h: False)
    assert native.pick(Command("minimize", "Codex"), other) == codex
    with pytest.raises(windows.Halt):
        native.pick(Command("minimize", "Codex"), other, True)
    monkeypatch.setattr(native, "listed", lambda: [])
    with pytest.raises(windows.Halt):
        native.pick(Command("minimize", "Codex"), other)


def test_uncertain_target_is_ambiguous(monkeypatch):
    nodes = [SimpleNamespace(hwnd=1), SimpleNamespace(hwnd=2)]
    monkeypatch.setattr(native, "listed", lambda: nodes)
    monkeypatch.setattr(native, "matches", lambda t, app: True)
    monkeypatch.setattr(native.gui, "GetForegroundWindow", lambda: 3)
    monkeypatch.setattr(native.gui, "IsIconic", lambda h: False)
    with pytest.raises(windows.Halt):
        native.pick(Command("minimize", "Codex"), None)


@pytest.fixture
def player(monkeypatch):
    t = SimpleNamespace(hwnd=1, active=lambda: 99)
    monkeypatch.setattr(windows, "process_name", lambda _: "chrome")
    monkeypatch.setattr(native.gui, "GetWindowText", lambda h: "YouTube")
    monkeypatch.setattr(native.gui, "IsIconic", lambda h: False)
    monkeypatch.setattr(native, "borderless", lambda t: True)
    monkeypatch.setattr(native.gui, "GetForegroundWindow", lambda: 1)
    monkeypatch.setattr(windows, "down", lambda k: False)
    return t


def test_player_invokes_exit_once_then_checks_label(player, monkeypatch):
    calls = []
    el = SimpleNamespace(CurrentIsEnabled=True, CurrentName="Exit full screen (f)")

    def state(t):
        return ("normal", None) if calls else ("exit", el)

    monkeypatch.setattr(native, "player", state)
    monkeypatch.setattr(
        native.access, "pattern", lambda x, k: SimpleNamespace(Invoke=lambda: calls.append(x))
    )
    cmd = Command("fullscreen", "YouTube")
    assert native.exit_player(player, cmd, lambda: None, ())[1]
    assert not native.exit_player(player, cmd, lambda: None, ())[1]
    assert calls == [el]


def test_does_not_toggle_turned_off_control(player, monkeypatch):
    el = SimpleNamespace(CurrentIsEnabled=True, CurrentName="Full screen (f)")
    monkeypatch.setattr(native, "player", lambda t: ("exit", el))
    monkeypatch.setattr(
        native.access,
        "pattern",
        lambda x, k: SimpleNamespace(Invoke=lambda: pytest.fail("clicked the wrong toggle")),
    )
    with pytest.raises(windows.Halt):
        native.exit_player(player, Command("fullscreen"), lambda: None, ())


def test_no_keyboard_fallback_on_other_app(player, monkeypatch):
    monkeypatch.setattr(native, "player", lambda t: ("unknown", None))
    monkeypatch.setattr(native.gui, "GetForegroundWindow", lambda: 2)
    with pytest.raises(windows.Halt):
        native.exit_player(player, Command("fullscreen"), lambda: None, ())


def test_guarded_esc_only_when_known_full_screen(player, monkeypatch):
    from kite import physical

    inputs = []
    monkeypatch.setattr(native, "player", lambda t: ("normal" if inputs else "unknown", None))
    monkeypatch.setattr(physical, "emit", lambda *events: inputs.extend(events))
    assert native.exit_player(player, Command("fullscreen"), lambda: None, ())[1]
    assert [(e.payload.key.vk, e.payload.key.flags) for e in inputs] == [(27, 0), (27, 2)]
    inputs.clear()
    monkeypatch.setattr(native, "borderless", lambda t: False)
    with pytest.raises(windows.Halt):
        native.exit_player(player, Command("fullscreen"), lambda: None, ())
    assert not inputs


def test_stop_prevents_window_command():
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        native.execute(Command("minimize", "Codex"), None, threading.Event(), stop)
